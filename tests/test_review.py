"""اختبارات الخلط والاختبار السريع ومراجعة الأخطاء."""
import asyncio
import datetime
import json
import unittest

from test_batch2 import GROUP, OWNER, MEMBER, PRIVATE, main, _message
from test_batch3 import Session
from test_quiz import _make_exam

from aiogram.types import Chat, Message, Poll, PollAnswer, Update

from database import get_session, Question, Subject
from bot import question_bank
from bot.handlers import quiz, review

DM = Chat(id=MEMBER.id, type="private")


class PollSession(Session):
    count = 0

    async def make_request(self, bot, method, timeout=None):
        result = await super().make_request(bot, method, timeout)
        if type(method).__name__ != "SendPoll":
            return result
        PollSession.count += 1
        poll = Poll(id=f"r{PollSession.count}", question="q", options=[], total_voter_count=0, is_closed=False,
                    is_anonymous=False, type="quiz", allows_multiple_answers=False, allows_revoting=False)
        return Message(message_id=1, date=datetime.datetime.now(), chat=DM, poll=poll)


class ReviewTest(unittest.TestCase):
    def setUp(self):
        main.bot.session = PollSession()

    def calls(self):
        return main.bot.session.calls

    def feed(self, **update):
        self.calls().clear()
        asyncio.run(main.dp.feed_update(main.bot, Update(update_id=1, **update)))

    def test_shuffle_keeps_the_right_answer(self):
        question = Question(options=json.dumps(["أ", "ب", "ج", "د"]), correct_index=2)
        for _ in range(30):
            options, correct = question_bank.shuffled_options(question)
            self.assertEqual(options[correct], "ج")
        fixed = Question(options=json.dumps(["1", "2", "كل ما سبق"]), correct_index=2)
        self.assertEqual(question_bank.shuffled_options(fixed), (["1", "2", "كل ما سبق"], 2))

    def test_review_until_mistake_is_solved(self):
        _make_exam()
        session = get_session()
        question_id = session.query(Question).order_by(Question.id.desc()).first().id
        session.close()
        question_bank.record_answer(MEMBER.id, question_id, correct=False)
        self.feed(message=_message("أخطائي", MEMBER, DM))
        poll = self.calls()[-1][1]
        wrong = 1 - poll.correct_option_id
        self.feed(poll_answer=PollAnswer(poll_id=f"r{PollSession.count}", user=MEMBER, option_ids=[wrong]))
        self.assertIn(question_id, question_bank.mistake_ids(MEMBER.id, 100))
        while True:
            self.feed(message=_message("أخطائي", MEMBER, DM))
            if not any(name == "SendPoll" for name, _ in self.calls()):
                break
            while self.calls() and self.calls()[-1][0] == "SendPoll":
                right = self.calls()[-1][1].correct_option_id
                self.feed(poll_answer=PollAnswer(poll_id=f"r{PollSession.count}", user=MEMBER, option_ids=[right]))
        self.assertEqual(question_bank.mistake_ids(MEMBER.id, 100), [])

    def test_quick_exam_is_admin_only_and_needs_a_real_subject(self):
        self.feed(message=_message("اختبار سريع فيزياء 5", MEMBER, GROUP))
        self.assertFalse(any(name == "SendPoll" for name, _ in self.calls()))
        self.feed(message=_message("اختبار سريع مادةمشموجودة", OWNER, GROUP))
        self.assertIn("المواد", self.calls()[-1][1].text)

    def test_quick_exam_runs(self):
        _, subject_id = _make_exam(3)
        session = get_session()
        name = session.query(Subject).filter_by(id=subject_id).first().name
        session.close()
        quiz.QUICK_EXAM_SECONDS = 0
        self.feed(message=_message(f"اختبار سريع {name} 2", OWNER, GROUP))
        self.assertEqual(sum(n == "SendPoll" for n, _ in self.calls()), 2)
