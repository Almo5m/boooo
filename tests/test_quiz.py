"""اختبارات إصلاحات نظام الاختبارات."""
import asyncio
import datetime
import json
import unittest

from test_batch2 import GROUP, OWNER, MEMBER, BOT_USER, PRIVATE, main, _message
from test_batch3 import Session

from aiogram.types import CallbackQuery, Message, Poll, PollAnswer, Update
from sqlalchemy import event

from database import engine, get_session, Exam, ExamResult, ExamRun, Question, Subject
from bot import exam_runs
from bot.handlers import quiz
from bot.handlers.dm_common import PENDING


@event.listens_for(engine, "connect")
def _enforce_foreign_keys(connection, _):
    connection.execute("PRAGMA foreign_keys=ON")  # زي Postgres


engine.dispose()


def _make_exam(questions: int = 1) -> tuple[int, int]:
    session = get_session()
    try:
        subject = Subject(name=f"مادة {session.query(Subject).count()}")
        session.add(subject)
        session.flush()
        rows = [Question(subject_id=subject.id, text=f"س{i}", options='["a","b"]', correct_index=0)
                for i in range(questions)]
        session.add_all(rows)
        session.flush()
        exam = Exam(title="<فيزياء>", subject_id=subject.id, question_ids=json.dumps([r.id for r in rows]))
        session.add(exam)
        session.commit()
        return exam.id, subject.id
    finally:
        session.close()


class QuizTest(unittest.TestCase):
    def setUp(self):
        main.bot.session = Session()
        PENDING.clear()

    def calls(self):
        return main.bot.session.calls

    def texts(self):
        return " ".join(getattr(m, "text", None) or "" for _, m in self.calls())

    def feed(self, **update):
        self.calls().clear()
        asyncio.run(main.dp.feed_update(main.bot, Update(update_id=1, **update)))

    def press(self, data):
        self.feed(callback_query=CallbackQuery(
            id="1", from_user=OWNER, chat_instance="1", data=data, message=_message("x", BOT_USER, PRIVATE)))

    def test_interrupted_exam_is_published_once_with_escaped_names(self):
        exam_id, _ = _make_exam()
        exam_runs.start_run(GROUP.id, exam_id, "<فيزياء>")
        exam_runs.update_run(GROUP.id, sent=2)
        quiz.LIVE_SCORES[GROUP.id] = {}
        quiz.ACTIVE_POLLS["p1"] = {"chat_id": GROUP.id, "exam_id": exam_id, "correct_index": 0, "difficulty": "easy"}
        self.feed(poll_answer=PollAnswer(poll_id="p1", user=MEMBER, option_ids=[0]))
        self.calls().clear()
        asyncio.run(exam_runs.recover_runs(main.bot))
        self.assertIn("&lt;Ali&gt;: 1/2", self.texts())
        self.assertIn("&lt;فيزياء&gt;", self.texts())
        self.calls().clear()
        asyncio.run(exam_runs.recover_runs(main.bot))
        self.assertEqual(self.calls(), [])

    def test_delete_exam_and_subject_keeps_history(self):
        exam_id, subject_id = _make_exam()
        session = get_session()
        session.add(ExamResult(exam_id=exam_id, chat_id=GROUP.id, user_id=MEMBER.id, score=1, total=1))
        session.commit()
        session.close()
        self.press(f"m:del_subject:{subject_id}")
        self.press(f"m:exam_del:{exam_id}")
        session = get_session()
        try:
            self.assertIsNone(session.query(Exam).filter_by(id=exam_id).first())
            self.assertIsNone(session.query(Subject).filter_by(id=subject_id).first())
            self.assertGreater(session.query(ExamResult).filter_by(user_id=MEMBER.id).count(), 0)
        finally:
            session.close()

    def test_picker_has_pages_and_keeps_selection_order(self):
        _, subject_id = _make_exam(45)
        PENDING[OWNER.id] = {"action": "exam_picker", "mode": "new", "title": "t", "time": 30,
                             "subject_id": subject_id, "selected": []}
        self.press("m:examq_page:2")
        buttons = [b.callback_data for _, m in self.calls() if getattr(m, "reply_markup", None)
                   for row in m.reply_markup.inline_keyboard for b in row]
        oldest = int([b for b in buttons if b.startswith("m:examq_toggle:")][-1].split(":")[-1])
        self.press(f"m:examq_toggle:{oldest + 1}")
        self.press(f"m:examq_toggle:{oldest}")
        self.assertEqual(PENDING[OWNER.id]["selected"], [oldest + 1, oldest])

    def test_full_exam_run(self):
        exam_id, _ = _make_exam(2)
        session_cls = type(main.bot.session)

        class PollSession(session_cls):
            async def make_request(self, bot, method, timeout=None):
                result = await super().make_request(bot, method, timeout)
                if type(method).__name__ != "SendPoll":
                    return result
                poll = Poll(id=f"p{len(self.calls)}", question="q", options=[], total_voter_count=0,
                            is_closed=False, is_anonymous=False, type="quiz", allows_multiple_answers=False,
                            allows_revoting=False)
                return Message(message_id=1, date=datetime.datetime.now(), chat=GROUP, poll=poll)

        main.bot.session = PollSession()

        async def scenario():
            async def answer():
                while not quiz.ACTIVE_POLLS:
                    await asyncio.sleep(0.05)
                poll_id = list(quiz.ACTIVE_POLLS)[-1]
                right = quiz.ACTIVE_POLLS[poll_id]["correct_index"]  # الاختيارات متخلطة
                await quiz.on_poll_answer(PollAnswer(poll_id=poll_id, user=MEMBER, option_ids=[right]))

            quiz.ACTIVE_POLLS.clear()
            session = get_session()
            session.query(Exam).filter_by(id=exam_id).update({"time_per_question": 0})
            session.commit()
            session.close()
            return (await asyncio.gather(quiz.run_exam(main.bot, GROUP.id, exam_id), answer()))[0]

        self.assertIn("خلص الاختبار", asyncio.run(scenario()))
        self.assertIn("&lt;Ali&gt;: 1/2", self.texts())
        session = get_session()
        try:
            self.assertEqual(session.query(ExamRun).count(), 0)
        finally:
            session.close()
