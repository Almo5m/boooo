"""اختبارات قراءة سؤال الاختبار."""
import asyncio
import datetime
import unittest

from test_batch2 import GROUP, MEMBER, BOT_USER, main, _message
from test_batch3 import Session

from aiogram.types import Message, Poll, PollOption, Update

from bot import rate_limit
from bot.handlers import ai_chat, quiz


def _poll_message(closed: bool) -> Message:
    poll = Poll(id="x", question="وحدة القوة؟", options=[PollOption(text="جول", voter_count=0),
                PollOption(text="نيوتن", voter_count=0)], total_voter_count=0, is_closed=closed, is_anonymous=False,
                type="quiz", allows_multiple_answers=False, correct_option_id=1)
    return Message(message_id=9, date=datetime.datetime.now(), chat=GROUP, from_user=BOT_USER, poll=poll)


class PollContextTest(unittest.TestCase):
    def ask(self, closed: bool):
        main.bot.session = Session()
        rate_limit.reset()
        seen = {}

        async def fake_ai(*args, **kwargs):
            seen.update(kwargs)
            return "رد"

        ai_chat.get_ai_reply = fake_ai
        update = Update(update_id=1, message=_message(
            "يا بو ليه دي غلط؟", MEMBER, GROUP, reply_to_message=_poll_message(closed)))
        asyncio.run(main.dp.feed_update(main.bot, update))
        return seen

    def test_bot_sees_the_question_and_answer(self):
        quoted = self.ask(closed=True)["quoted"]
        self.assertIn("وحدة القوة", quoted)
        self.assertIn("الإجابة المسجلة: 2) نيوتن", quoted)

    def test_no_help_while_exam_is_running(self):
        quiz.ACTIVE_EXAMS[GROUP.id] = {}
        try:
            self.assertEqual(self.ask(closed=False), {})
        finally:
            quiz.ACTIVE_EXAMS.clear()
