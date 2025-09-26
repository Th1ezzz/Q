from .. import loader, utils
import requests
import base64
import io
from PIL import Image

@loader.tds
class StylishQuotlyMod(loader.Module):
    strings = {"name": "StylishQuotly"}

    async def quotlycmd(self, message):
        """
        .quotly [-r] [N]
          -r — вложить оригинальное сообщение, на которое был ответ
          N  — количество сообщений (по умолчанию 1)
        """
        args = utils.get_args(message)
        include_reply = False
        count = 1

        # Разбор аргументов: ищем "-r" и номер
        for arg in args:
            if arg == "-r":
                include_reply = True
            elif arg.isdigit():
                count = int(arg)

        reply = await message.get_reply_message()
        if not reply:
            await message.edit("Ответь на сообщение.")
            return

        messages = [reply]
        if count > 1:
            all_msgs = await message.client.get_messages(
                message.chat_id,
                offset_id=reply.id,
                limit=count - 1,
                reverse=True
            )
            messages += all_msgs

        await self._generate_quote(
            message,
            messages,
            reply.id,
            include_reply=include_reply
        )

    async def fsquotlycmd(self, message):
        """
        .fsquotly <текст>
        Фейковая цитата: подменяем текст на своё при ответе на сообщение.
        """
        text = utils.get_args_raw(message)
        reply = await message.get_reply_message()
        if not reply or not text:
            await message.edit("Ответь на сообщение и напиши текст.")
            return

        sender = await reply.get_sender()
        fake_msg = reply
        fake_msg.raw_text = text

        # Для fsquotly не обрабатываем вложенный reply
        await self._generate_quote(
            message,
            [fake_msg],
            reply.id,
            sender_override=sender,
            include_reply=False
        )

    async def _generate_quote(self, message, messages, reply_id, sender_override=None, include_reply=False):
        """
        Внутренний метод: готовит JSON payload, отправляет на API и отсылает результат.
        include_reply = True  ⟶ в каждый объект сообщения добавляем поле replyMessage, 
                           если само сообщение является ответом (msg.reply_to_msg_id).
        """
        msgs_json = []
        for msg in messages:
            sender = sender_override or await msg.get_sender()

            # Собираем аватар в base64
            avatar_b64 = ""
            try:
                avatar_bytes = await message.client.download_profile_photo(sender.id, bytes)
                if avatar_bytes:
                    img = Image.open(io.BytesIO(avatar_bytes)).convert("RGB")
                    buf = io.BytesIO()
                    img.save(buf, format="JPEG")
                    buf.seek(0)
                    avatar_b64 = base64.b64encode(buf.read()).decode("utf-8")
            except Exception:
                pass

            full_name = " ".join(filter(None, [sender.first_name, sender.last_name])) or "User"
            from_obj = {
                "id": sender.id,
                "name": full_name,
                "photo": {"url": f"data:image/jpeg;base64,{avatar_b64}" if avatar_b64 else ""}
            }

            # Добавляем emoji_status (премиум-эмодзи), если есть
            if getattr(sender, "emoji_status", None):
                emoji_status = sender.emoji_status
                if getattr(emoji_status, "document_id", None):
                    from_obj["emoji_status"] = str(emoji_status.document_id)

            # Формируем структуру базового сообщения
            msg_json = {
                "entities": [],
                "avatar": True,
                "from": from_obj,
                "text": msg.raw_text or "",
                "replyMessage": {}
            }

            # Если нужно вложить оригинал (replyMessage) и msg — ответ
            if include_reply and getattr(msg, "reply_to_msg_id", None):
                try:
                    orig = await message.client.get_messages(message.chat_id, ids=msg.reply_to_msg_id)
                    orig_sender = await orig.get_sender()
                    orig_name = " ".join(filter(None, [orig_sender.first_name, orig_sender.last_name])) or "User"

                    # Собираем аватар оригинала
                    orig_avatar_b64 = ""
                    try:
                        ov_bytes = await message.client.download_profile_photo(orig_sender.id, bytes)
                        if ov_bytes:
                            oimg = Image.open(io.BytesIO(ov_bytes)).convert("RGB")
                            obuf = io.BytesIO()
                            oimg.save(obuf, format="JPEG")
                            obuf.seek(0)
                            orig_avatar_b64 = base64.b64encode(obuf.read()).decode("utf-8")
                    except Exception:
                        pass

                    msg_json["replyMessage"] = {
                        "name": orig_name,
                        "text": orig.raw_text or "",
                        "avatar": True,
                        "photo": {
                            "url": f"data:image/jpeg;base64,{orig_avatar_b64}" if orig_avatar_b64 else ""
                        }
                    }
                except Exception:
                    # Если не удалось получить оригинал — оставляем пустой объект
                    msg_json["replyMessage"] = {}

            msgs_json.append(msg_json)

        payload = {
            "type": "quote",
            "format": "webp",
            "theme": "default",
            "width": 512,
            "height": 768,
            "scale": 2,
            "messages": msgs_json
        }

        try:
            r = requests.post("https://bot.lyo.su/quote/generate", json=payload).json()
            image = base64.b64decode(r["result"]["image"])
            file = io.BytesIO(image)
            file.name = "quote.webp"
            await message.client.send_file(message.to_id, file, reply_to=reply_id)
            await message.delete()
        except Exception as e:
            await message.edit(f"Ошибка: {e}")
