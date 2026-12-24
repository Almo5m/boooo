"""اختبارات الدفعة التالتة."""
import asyncio
import datetime
import unittest

from test_batch2 import FakeSession, GROUP, PRIVATE, OWNER, MEMBER, BOT_USER, main, _message

from aiogram.types import (
    CallbackQuery, Chat, ChatMemberLeft, ChatMemberMember, ChatMemberUpdated, Message, Update, Voice,
)

from database import Base, engine, get_session, PendingCaptcha
from bot import captcha, features, transcribe
from bot.backup import export_backup, restore_backup


class Session(FakeSession):
    async def make_request(self, bot, method, timeout=None):
        result = await super().make_request(bot, method, timeout)
        name = type(method).__name__
        if name == "SendMessage":
            return _message("x", BOT_USER, GROUP)
        if name == "GetChat":
            return None
        if name == "GetFile":
            from aiogram.types import File
            return File(file_id="f", file_unique_id="u", file_path="voice.ogg")
        return result


class Batch3Test(unittest.TestCase):
    def setUp(self):
        main.bot.session = Session()
        features.set_enabled(GROUP.id, "captcha", False)
        captcha.claim(GROUP.id, MEMBER.id)

    def feed(self, **update):
        main.bot.session.calls.clear()
        asyncio.run(main.dp.feed_update(main.bot, Update(update_id=1, **update)))
        return [name for name, _ in main.bot.session.calls]

    def send(self, text, user=MEMBER, chat=GROUP, **extra):
        return self.feed(message=_message(text, user, chat, **extra))

    def join(self):
        return self.feed(chat_member=ChatMemberUpdated(
            chat=GROUP, from_user=MEMBER, date=datetime.datetime.now(),
            old_chat_member=ChatMemberLeft(user=MEMBER), new_chat_member=ChatMemberMember(user=MEMBER)))

    def press(self, user):
        return self.feed(callback_query=CallbackQuery(
            id="1", from_user=user, chat_instance="1", data=f"cap:{MEMBER.id}",
            message=_message("x", BOT_USER, GROUP)))

    def pending(self):
        session = get_session()
        try:
            return session.query(PendingCaptcha).count()
        finally:
            session.close()

    def test_captcha_off_by_default(self):
        self.assertNotIn("RestrictChatMember", self.join())

    def test_captcha_only_its_owner_can_pass(self):
        self.send("تفعيل التحقق", user=OWNER)
        self.assertIn("RestrictChatMember", self.join())
        self.assertNotIn("RestrictChatMember", self.press(OWNER))
        self.assertEqual(self.pending(), 1)
        self.assertIn("RestrictChatMember", self.press(MEMBER))
        self.assertEqual(self.pending(), 0)

    def test_captcha_timeout_kicks_once(self):
        features.set_enabled(GROUP.id, "captcha", True)
        self.join()
        main.bot.session.calls.clear()
        asyncio.run(captcha.expire(main.bot, GROUP.id, MEMBER.id))
        asyncio.run(captcha.expire(main.bot, GROUP.id, MEMBER.id))
        names = [n for n, _ in main.bot.session.calls]
        self.assertEqual(names.count("BanChatMember"), 1)
        self.assertEqual(names.count("UnbanChatMember"), 1)

    def test_members_cannot_toggle_features(self):
        self.send("تعطيل الذكاء")
        self.assertTrue(features.is_enabled(GROUP.id, "ai"))
        self.send("تعطيل الذكاء", user=OWNER)
        self.assertFalse(features.is_enabled(GROUP.id, "ai"))
        self.assertNotIn("SendChatAction", self.send("يا بو"))
        features.set_enabled(GROUP.id, "ai", True)

    def test_voice_transcription(self):
        async def fake(audio, filename):
            return "مرحبا"

        async def fake_download(*args, **kwargs):
            import io
            return io.BytesIO(b"x")

        transcribe.transcribe, transcribe.is_configured = fake, lambda: True
        main.bot.download_file = fake_download
        voice = Message(message_id=5, date=datetime.datetime.now(), chat=GROUP, from_user=MEMBER,
                        voice=Voice(file_id="f", file_unique_id="u", duration=3))
        names = self.send("وش يقول؟", reply_to_message=voice)
        self.assertIn("GetFile", names)
        self.assertNotIn("SendChatAction", names)
        self.assertNotIn("GetFile", self.send("وش يقول", reply_to_message=voice))  # مهلة بين الطلبات

    def test_backup_is_owner_only_and_restores(self):
        self.assertNotIn("SendDocument", self.send("نسخة احتياطية", chat=Chat(id=MEMBER.id, type="private")))
        self.assertIn("SendDocument", self.send("نسخة احتياطية", user=OWNER, chat=PRIVATE))
        blob = export_backup()
        with self.assertRaises(RuntimeError):
            restore_backup(blob)
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        self.assertGreater(restore_backup(blob), 0)
