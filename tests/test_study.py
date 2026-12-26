"""اختبارات جلسات المذاكرة وعداد الامتحانات."""
import asyncio
import datetime
import unittest

from test_batch2 import GROUP, OWNER, MEMBER, BOT_USER, main, _message
from test_batch3 import Session

from aiogram.types import CallbackQuery, Update

from database import get_session, StudySession, StudyMember
from bot import countdown, study
from bot.points import get_student_points


def _rewind(minutes: int):
    session = get_session()
    try:
        delta = datetime.timedelta(minutes=minutes)
        for row in session.query(StudySession).all():
            row.ends_at -= delta
        for row in session.query(StudyMember).all():
            row.joined_at -= delta
        session.commit()
    finally:
        session.close()


class StudyTest(unittest.TestCase):
    def setUp(self):
        main.bot.session = Session()
        study._clear(GROUP.id)

    def feed(self, **update):
        main.bot.session.calls.clear()
        asyncio.run(main.dp.feed_update(main.bot, Update(update_id=1, **update)))
        return " ".join(getattr(m, "text", None) or "" for _, m in main.bot.session.calls)

    def send(self, text, user=MEMBER):
        return self.feed(message=_message(text, user, GROUP))

    def tick(self):
        main.bot.session.calls.clear()
        asyncio.run(study.tick(main.bot, GROUP.id))
        return " ".join(getattr(m, "text", None) or "" for _, m in main.bot.session.calls)

    def test_full_session_then_break(self):
        self.assertIn("جلسة مذاكرة", self.send("جلسة 25"))
        self.assertIn("بالفعل", self.send("جلسة", user=OWNER))
        self.feed(callback_query=CallbackQuery(
            id="1", from_user=OWNER, chat_instance="1", data=study.JOIN_CALLBACK,
            message=_message("x", BOT_USER, GROUP)))
        self.assertIn("باقي", self.send("كام باقي؟"))
        _rewind(26)
        self.assertIn("25 دقيقة", self.tick())
        self.assertEqual(study.get_active(GROUP.id).phase, "break")
        self.assertIn("25 دقيقة", self.send("ترتيب المذاكرة"))
        self.assertGreaterEqual(get_student_points(GROUP.id, MEMBER.id).points, 5)
        _rewind(6)
        self.assertIn("الراحة خلصت", self.tick())
        self.assertIsNone(study.get_active(GROUP.id))

    def test_only_starter_or_admin_ends(self):
        self.send("جلسة", user=OWNER)
        self.assertIn("بس يقدر", self.send("إنهاء الجلسة"))
        self.assertIn("خلصت", self.send("إنهاء الجلسة", user=OWNER))

    def test_normal_talk_does_not_start_a_session(self):
        self.send("جلسة امبارح كانت حلوة")
        self.assertIsNone(study.get_active(GROUP.id))

    def test_countdown(self):
        day = countdown.today() + datetime.timedelta(days=10)
        command = f"ميعاد الامتحان {day.day}/{day.month}/{day.year}"
        self.send(command)
        self.assertIn("ماتحددش", self.send("فاضل كام"))
        self.send(command, user=OWNER)
        self.assertIn("<b>10</b>", self.send("فاضل كام؟"))
