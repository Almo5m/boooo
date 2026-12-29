"""اختبارات الحماية الجديدة عبر الراوترات وداتابيز SQLite مؤقتة، بلا Telegram حقيقي."""
import asyncio
import unittest
from unittest.mock import patch

from aiogram.types import CallbackQuery, Chat, Update, PollAnswer
from test_batch2 import OWNER, MEMBER, BOT_USER, PRIVATE, main, _message
from test_batch3 import Session
from database import ActivityLog, GroupLock, FilterWord, get_session
from bot import features, locks, permissions, word_filter, rate_limit, ai_engine, exam_runs
from bot.points import get_student_points
from bot.handlers import ai_chat, quiz

GROUP = Chat(id=-9981, type="supergroup", title="اختبار الحماية")
OTHER = Chat(id=-9982, type="supergroup", title="جروب آخر")


class FailureSession(Session):
    def __init__(self, failure=None):
        super().__init__()
        self.failure = failure

    async def make_request(self, bot, method, timeout=None):
        if type(method).__name__ == self.failure:
            self.calls.append((type(method).__name__, method))
            raise RuntimeError("test network failure")
        return await super().make_request(bot, method, timeout)


class GuardTest(unittest.TestCase):
    def setUp(self):
        main.bot.session = FailureSession()
        self.ai_calls = []
        async def fake_ai(*args, **kwargs):
            self.ai_calls.append(kwargs)
            return "رد"
        self.ai = patch.object(ai_chat, "get_ai_reply", fake_ai)
        self.ai.start()
        self.addCleanup(self.ai.stop)
        rate_limit.reset()
        permissions._tg_admins_cache.clear()
        for chat in (GROUP, OTHER):
            session = get_session()
            try:
                session.query(GroupLock).filter_by(chat_id=chat.id).delete()
                session.query(FilterWord).filter_by(chat_id=chat.id).delete()
                session.query(ActivityLog).filter_by(chat_id=chat.id).delete()
                session.commit()
            finally:
                session.close()
            locks.invalidate(chat.id)
            for key, enabled in (("message_guard", True), ("ai", True), ("ai_auto", False)):
                features.set_enabled(chat.id, key, enabled)

    def feed(self, **update):
        main.bot.session.calls.clear()
        asyncio.run(main.dp.feed_update(main.bot, Update(update_id=30, **update)))
        return [n for n, _ in main.bot.session.calls]

    def send(self, text, user=MEMBER, chat=GROUP, edited=False, **extra):
        return self.feed(**{("edited_message" if edited else "message"): _message(text, user, chat, **extra)})

    def press(self, payload, user=OWNER):
        return self.feed(callback_query=CallbackQuery(
            id="safety", from_user=user, chat_instance="1", data=payload,
            message=_message("لوحة", BOT_USER, PRIVATE)))

    def test_default_group_never_deletes_normal_messages(self):
        self.assertNotIn("DeleteMessage", self.send("عندي سؤال في الكيمياء"))
        self.assertNotIn("DeleteMessage", self.send("السلام عليكم"))

    def test_pre_update_broad_locks_do_not_delete_messages(self):
        session = get_session()
        try:
            session.add_all([GroupLock(chat_id=GROUP.id, lock_type=key) for key in ("all", "chat")])
            session.commit()
        finally:
            session.close()
        locks.invalidate(GROUP.id)
        self.assertEqual(locks.suspended_broad_locks(GROUP.id), {"all", "chat"})
        self.assertNotIn("DeleteMessage", self.send("درس النهاردة"))

    def test_broad_lock_requires_explicit_confirmation_and_recovery(self):
        with self.assertRaises(ValueError):
            locks.set_lock(GROUP.id, "all", True)
        self.send("اقفل الكل", user=OWNER)
        self.assertFalse(locks.is_locked(GROUP.id, "all"))
        self.send("اقفل الكل تأكيد", user=MEMBER)
        self.assertFalse(locks.is_locked(GROUP.id, "all"))
        self.send("اقفل الكل تأكيد", user=OWNER)
        self.assertIn("DeleteMessage", self.send("درس"))
        self.assertNotIn("DeleteMessage", self.send("درس", user=OWNER))
        self.assertNotIn("DeleteMessage", self.send("درس", chat=OTHER))
        self.send("تعطيل الحماية التلقائية", user=OWNER)
        self.assertNotIn("DeleteMessage", self.send("درس"))
        self.assertTrue(locks.is_locked(GROUP.id, "all"))
        self.send("افتح الكل", user=OWNER)
        self.send("تفعيل الحماية التلقائية", user=OWNER)
        self.assertNotIn("DeleteMessage", self.send("درس"))

    def test_panel_confirmation_and_pause(self):
        self.press(f"m:lock_t:chat:{GROUP.id}")
        self.assertFalse(locks.is_locked(GROUP.id, "chat"))
        buttons = [b.callback_data for _, m in main.bot.session.calls if getattr(m, "reply_markup", None)
                   for row in m.reply_markup.inline_keyboard for b in row]
        confirm = next(b for b in buttons if b.startswith("m:lock_confirm:"))
        self.press(confirm, user=MEMBER)
        self.assertFalse(locks.is_locked(GROUP.id, "chat"))
        self.press(confirm)
        self.assertTrue(locks.is_locked(GROUP.id, "chat"))
        self.press(f"m:guard_set:0:{GROUP.id}")
        self.assertNotIn("DeleteMessage", self.send("شرح"))
        self.press(f"m:guard_set:1:{GROUP.id}")
        self.assertIn("DeleteMessage", self.send("شرح"))
        self.press(f"m:guard_log:{GROUP.id}")
        texts = " ".join(getattr(m, "text", None) or "" for _, m in main.bot.session.calls)
        self.assertIn("قفل الدردشه", texts)

    def test_filter_ignores_invalid_and_substring_matches(self):
        session = get_session()
        try:
            session.add_all([FilterWord(chat_id=GROUP.id, trigger=t, reply="") for t in ("", " ", "ا", "بو")])
            session.commit()
        finally:
            session.close()
        self.assertNotIn("DeleteMessage", self.send("الأسبوع"))
        self.assertIn("DeleteMessage", self.send("يا بو"))
        self.assertIsNotNone(word_filter.add_word(GROUP.id, "    "))
        self.assertIsNone(word_filter.add_word(GROUP.id, "إعلان", "ممنوع الإعلان"))
        self.assertIn("DeleteMessage", self.send("ده اعلان؟"))
        self.assertNotIn("DeleteMessage", self.send("إعلانات الكتب مهمة"))
        self.assertEqual(word_filter.remove_word(GROUP.id, "اعلان"), 1)

    def test_edit_is_checked_and_audit_has_no_message_text(self):
        locks.set_lock(GROUP.id, "links", True)
        self.assertIn("DeleteMessage", self.send("https://example.com/secret", edited=True))
        session = get_session()
        try:
            item = session.query(ActivityLog).filter_by(chat_id=GROUP.id, action="auto_delete").one()
            self.assertIn("قفل الروابط", item.details)
            self.assertNotIn("secret", item.details)
            self.assertEqual(item.target_id, MEMBER.id)
        finally:
            session.close()
        features.set_enabled(GROUP.id, "message_guard", False)
        self.assertNotIn("DeleteMessage", self.send("https://example.com", edited=True))

    def test_admin_lookup_failure_is_safe(self):
        locks.set_lock(GROUP.id, "links", True)
        main.bot.session = FailureSession("GetChatAdministrators")
        self.assertNotIn("DeleteMessage", self.send("https://example.com"))

    def test_delete_failure_does_not_swallow_ai_request(self):
        locks.set_lock(GROUP.id, "links", True)
        main.bot.session = FailureSession("DeleteMessage")
        self.assertIn("DeleteMessage", self.send("يا بو اشرح https://example.com"))
        self.assertEqual(len(self.ai_calls), 1)
        session = get_session()
        try:
            self.assertEqual(session.query(ActivityLog).filter_by(chat_id=GROUP.id, action="auto_delete").count(), 0)
        finally:
            session.close()

    def test_ai_reply_mode_opt_in(self):
        self.send("مين حل المسألة؟")
        self.assertEqual(self.ai_calls, [])
        self.send("يا بو وضحها")
        self.assertEqual(self.ai_calls[0]["user_id"], MEMBER.id)
        self.send("تفعيل التفاعل التلقائي", user=OWNER)
        self.send("مين حل المسألة؟")
        self.assertEqual(len(self.ai_calls), 2)

    def test_quiz_replay_does_not_award_points_twice(self):
        chat_id = OTHER.id
        quiz.LIVE_SCORES[chat_id] = {}
        quiz.ACTIVE_POLLS["safety-poll"] = {"chat_id": chat_id, "exam_id": None,
                                            "correct_index": 0, "difficulty": "medium"}
        exam_runs.start_run(chat_id, None, "Test")
        try:
            before = get_student_points(chat_id, MEMBER.id)
            initial = before.points if before else 0
            answer = PollAnswer(poll_id="safety-poll", user=MEMBER, option_ids=[0])
            asyncio.run(quiz.on_poll_answer(answer))
            asyncio.run(quiz.on_poll_answer(answer))
            self.assertEqual(quiz.LIVE_SCORES[chat_id][str(MEMBER.id)]["score"], 1)
            self.assertEqual(get_student_points(chat_id, MEMBER.id).points, initial + 10)
            quiz._clear_polls(chat_id)
            asyncio.run(quiz.on_poll_answer(answer))
            self.assertEqual(get_student_points(chat_id, MEMBER.id).points, initial + 10)
        finally:
            quiz._clear_polls(chat_id)
            quiz.LIVE_SCORES.pop(chat_id, None)
            from database import ExamRun
            session = get_session()
            try:
                session.query(ExamRun).filter_by(chat_id=chat_id).delete()
                session.commit()
            finally:
                session.close()

    def test_ai_history_isolated_and_expires(self):
        ai_engine._history.clear()
        with patch.object(ai_engine.time, "monotonic", return_value=1):
            one = ai_engine._context_for(GROUP.id, MEMBER.id, None)
            one.append(("user", "سر"))
            self.assertEqual(list(ai_engine._context_for(GROUP.id, OWNER.id, None)), [])
            self.assertEqual(list(ai_engine._context_for(OTHER.id, MEMBER.id, None)), [])
            self.assertEqual(list(ai_engine._context_for(GROUP.id, MEMBER.id, 1)), [])
            self.assertEqual(list(ai_engine._context_for(GROUP.id, MEMBER.id, None)), [("user", "سر")])
        with patch.object(ai_engine.time, "monotonic", return_value=ai_engine.HISTORY_TTL + 2):
            self.assertEqual(list(ai_engine._context_for(GROUP.id, MEMBER.id, None)), [])
        ai_engine._history.clear()


if __name__ == "__main__":
    unittest.main()
