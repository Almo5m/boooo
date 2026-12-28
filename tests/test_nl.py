"""اختبارات الأوامر بالكلام العادي."""
import asyncio
import unittest

from test_batch2 import GROUP, OWNER, MEMBER, main, _message
from test_batch3 import Session

from aiogram.types import Update

from bot import nl_commands, rate_limit, study
from bot.handlers import ai_chat


class NaturalCommandsTest(unittest.TestCase):
    def setUp(self):
        main.bot.session = Session()
        rate_limit.reset()
        study._clear(GROUP.id)

    def say(self, text, ai_reply, user=MEMBER):
        seen = {}

        async def fake_ai(*args, **kwargs):
            seen.update(kwargs)
            return ai_reply

        ai_chat.get_ai_reply = fake_ai
        main.bot.session.calls.clear()
        asyncio.run(main.dp.feed_update(main.bot, Update(update_id=1, message=_message(text, user, GROUP))))
        texts = " ".join(getattr(m, "text", None) or "" for _, m in main.bot.session.calls)
        return texts, seen.get("extra_instructions", "")

    def test_request_starts_a_session(self):
        texts, instructions = self.say("يا بو عايز أذاكر نص ساعة", "CMD: جلسة 30")
        self.assertIn("جلسة مذاكرة", texts)
        self.assertNotIn("CMD", texts)
        self.assertNotIn("اختبار سريع", instructions)  # العضو مايشوفش أوامر المشرفين

    def test_member_cannot_talk_the_bot_into_admin_commands(self):
        for command in ("وقف الاختبار", "ابدأ اختبار 1"):
            texts, _ = self.say("يا بو", f"CMD: {command}")
            self.assertIn("للمشرفين", texts)

    def test_unknown_command_is_refused(self):
        texts, _ = self.say("يا بو", "CMD: احظر 50000", user=OWNER)
        self.assertIn("مافهمتش", texts)
        self.assertFalse(any(n == "BanChatMember" for n, _ in main.bot.session.calls))

    def test_unaddressed_question_never_runs_commands(self):
        texts, instructions = self.say("مين هنا بيذاكر؟", "CMD: جلسة 30")
        self.assertIsNone(study.get_active(GROUP.id))
        self.assertEqual(instructions, "")
        self.assertNotIn("CMD", texts)

    def test_parse_needs_a_single_command_line(self):
        self.assertEqual(nl_commands.parse("`CMD: فاضل كام`"), "فاضل كام")
        self.assertIsNone(nl_commands.parse("اكتب CMD: جلسة"))
        self.assertIsNone(nl_commands.parse("CMD: جلسة\nوكمان"))
