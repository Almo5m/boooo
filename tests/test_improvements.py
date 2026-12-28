"""اختبارات التحسينات."""
import asyncio
import datetime
import unittest

from test_batch2 import GROUP, OWNER, MEMBER, BOT_USER, main, _message
from test_batch3 import Session

from aiogram.types import CallbackQuery, Update

from bot import rate_limit
from bot.alerts import notify_owners
from bot.handlers import ai_chat, welcome


class ImprovementsTest(unittest.TestCase):
    def setUp(self):
        main.bot.session = Session()
        rate_limit.reset()

    def calls(self):
        return main.bot.session.calls

    def texts(self):
        return " ".join(getattr(m, "text", None) or "" for _, m in self.calls())

    def feed(self, **update):
        self.calls().clear()
        asyncio.run(main.dp.feed_update(main.bot, Update(update_id=1, **update)))

    def press(self, data, user):
        self.feed(callback_query=CallbackQuery(
            id="1", from_user=user, chat_instance="1", data=data, message=_message("x", BOT_USER, GROUP)))

    def test_admin_help_is_hidden_from_members(self):
        self.feed(message=_message("/help", MEMBER, GROUP))
        markup = self.calls()[-1][1].reply_markup
        self.assertNotIn("help:admin", [b.callback_data for b in markup.inline_keyboard[0]])
        self.press("help:admin", MEMBER)
        self.assertNotIn("أوامر المشرفين", self.texts().replace("للمشرفين", ""))
        self.press("help:admin", OWNER)
        self.assertIn("أوامر المشرفين", self.texts())

    def test_ai_limit_warns_once(self):
        asked = []

        async def fake_ai(*args, **kwargs):
            asked.append(1)
            return "رد"

        ai_chat.get_ai_reply = fake_ai
        for _ in range(rate_limit.MAX_REQUESTS + 2):
            self.feed(message=_message("يا بو", MEMBER, GROUP))
        self.assertEqual(len(asked), rate_limit.MAX_REQUESTS)
        self.assertEqual(rate_limit.check(MEMBER.id), "silent")

    def test_error_alert_hides_details_and_does_not_repeat(self):
        try:
            raise ValueError("secret-token")
        except ValueError as error:
            asyncio.run(notify_owners(main.bot, error))
            asyncio.run(notify_owners(main.bot, error))
        self.assertEqual(len(self.calls()), 1)
        self.assertIn("ValueError", self.texts())
        self.assertNotIn("secret-token", self.texts())

    def test_both_name_placeholders(self):
        session = welcome.get_session()
        try:
            settings = welcome.get_or_create_settings(session, GROUP.id)
            settings.welcome_text = "{name} / {الاسم}"
            settings.welcome_enabled = True
            session.commit()
        finally:
            session.close()
        self.calls().clear()
        asyncio.run(welcome.send_welcome(main.bot, GROUP.id, MEMBER))
        self.assertNotIn("{", self.texts())
