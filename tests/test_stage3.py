"""End-to-end router and durable quota checks (no live Telegram or AI calls)."""
import asyncio
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from test_batch2 import OWNER, BOT_USER, main, _message
from test_batch3 import Session
from aiogram.types import CallbackQuery, Chat, Update, User
from database import Admin, AdminAccess, BotSetting, PrivateUsage, SupportFAQ, Subject, GroupSettings, get_session
from bot import permissions, private_quota, rate_limit, locks, ai_engine
from bot.handlers import ai_chat, student_support
from bot.handlers.dm_common import PENDING

STUDENT = User(id=61001, is_bot=False, first_name="Student")
STAFF = User(id=61002, is_bot=False, first_name="Staff")
GROUP = Chat(id=-9979, type="supergroup", title="Stage3")


class Stage3Test(unittest.TestCase):
    def setUp(self):
        main.bot.session = Session()
        PENDING.clear()
        rate_limit.reset()
        session = get_session()
        try:
            for model in (BotSetting, PrivateUsage, SupportFAQ):
                session.query(model).delete()
            session.query(AdminAccess).filter_by(user_id=STAFF.id).delete()
            session.query(Admin).filter_by(user_id=STAFF.id).delete()
            if not session.query(GroupSettings).filter_by(chat_id=GROUP.id).first():
                session.add(GroupSettings(chat_id=GROUP.id, title=GROUP.title))
            session.commit()
        finally:
            session.close()
        self.ai_calls = []
        async def fake_ai(*args, **kwargs):
            self.ai_calls.append((args, kwargs))
            return "رد مساعد تجريبي"
        for patcher in (patch.object(ai_chat, "get_ai_reply", fake_ai), patch.object(ai_engine, "API_KEY", "test")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(PENDING.clear)

    def feed(self, **update):
        main.bot.session.calls.clear()
        asyncio.run(main.dp.feed_update(main.bot, Update(update_id=1, **update)))
        return list(main.bot.session.calls)

    def send(self, text, actor=STUDENT, chat=None):
        return self.feed(message=_message(text, actor, chat or Chat(id=actor.id, type="private")))

    def press(self, data, actor=STUDENT, chat=None):
        return self.feed(callback_query=CallbackQuery(id="stage", from_user=actor, chat_instance="1",
            data=data, message=_message("x", BOT_USER, chat or Chat(id=actor.id, type="private"))))

    def texts(self, calls):
        return " ".join(getattr(m, "text", "") or "" for _, m in calls)

    def buttons(self, calls):
        return [button.callback_data for _, m in calls if getattr(m, "reply_markup", None)
                for row in m.reply_markup.inline_keyboard for button in row]

    def test_student_menu_and_free_faq(self):
        self.assertEqual(len(student_support.catalog()), 25)
        self.assertIn("s:faq", self.buttons(self.send("/start")))
        self.assertIn("s:quota", self.buttons(self.send("/help")))
        self.assertIn("s:cat:study", self.buttons(self.press("s:faq")))
        self.assertIn("s:q:backlog_lectures", self.buttons(self.press("s:cat:study")))
        self.assertIn("تراكمات", self.texts(self.press("s:q:backlog_lectures")))
        self.assertEqual(self.ai_calls, [])
        self.assertEqual(private_quota.get_usage(STUDENT.id).user_count, 0)

    def test_private_daily_limit_and_disable(self):
        private_quota.set_setting("private_daily_limit", 2)
        for query in ["ممكن شرح التطبيق", "كيف أعمل مهمة", "إزاي أضيف مادة"]:
            calls = self.send(query)
        self.assertEqual(len(self.ai_calls), 2)
        self.assertIn("خلصت حصتك", self.texts(calls))
        self.assertEqual(private_quota.get_usage(STUDENT.id).global_count, 2)
        self.assertEqual(private_quota.get_usage(STUDENT.id).remaining, 0)
        self.assertEqual(self.ai_calls[0][1]["response_tokens"], 500)
        self.assertEqual(self.ai_calls[0][1]["history_limit"], 6)
        self.assertIn("دعم تطبيق طالب علم", self.ai_calls[0][1]["extra_instructions"])
        private_quota.set_setting("private_enabled", 0)
        self.assertIn("متوقفة", self.texts(self.send("سؤال حر")))
        self.assertIn("تراكمات", self.texts(self.press("s:q:backlog_lectures")))
        self.assertEqual(len(self.ai_calls), 2)

    def test_size_cap_and_no_provider(self):
        private_quota.set_setting("private_max_chars", 100)
        self.assertIn("اختصر", self.texts(self.send("س" * 101)))
        self.assertEqual(self.ai_calls, [])
        with patch.object(ai_engine, "API_KEY", ""):
            self.send("سؤال عن التطبيق")
        self.assertEqual(private_quota.get_usage(STUDENT.id).user_count, 0)

    def test_atomic_limits_and_rollover(self):
        private_quota.set_setting("private_daily_limit", 1)
        private_quota.set_setting("private_global_limit", 2)
        with patch.object(private_quota, "today", return_value="2026-12-29"):
            self.assertEqual(private_quota.reserve(STUDENT.id), "ok")
            self.assertEqual(private_quota.reserve(STUDENT.id), "user")
            self.assertEqual(private_quota.get_usage(STUDENT.id).global_count, 1)
            self.assertEqual(private_quota.reserve(OWNER.id, personal_exempt=True), "ok")
            self.assertEqual(private_quota.reserve(STAFF.id), "global")
        with patch.object(private_quota, "today", return_value="2026-12-30"):
            self.assertEqual(private_quota.get_usage(STUDENT.id).remaining, 1)
            self.assertEqual(private_quota.reserve(STUDENT.id), "ok")

    def test_concurrent_global_limit(self):
        private_quota.set_setting("private_global_limit", 4)
        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = list(pool.map(private_quota.reserve, range(62000, 62012)))
        self.assertEqual(outcomes.count("ok"), 4)
        self.assertEqual(outcomes.count("global"), 8)
        self.assertEqual(private_quota.summary(), (4, 4))

    def test_role_admin_only_and_revoke_pending(self):
        self.press("m:add_admin", OWNER)
        self.send(str(STAFF.id), OWNER)
        self.assertEqual(permissions.get_permissions(STAFF.id), frozenset())
        self.press(f"m:role:{STAFF.id}:teacher", OWNER)
        self.assertEqual(permissions.get_permissions(STAFF.id), {"education"})
        self.assertIn("m:section:education", self.buttons(self.send("/start", STAFF)))
        self.assertNotIn("m:private_config", self.buttons(self.send("/start", STAFF)))
        self.assertIn("m:add_subject", self.buttons(self.press("m:subjects", STAFF)))
        for target in ["m:admins", "m:private_config", "m:backup", f"m:role:{STAFF.id}:full",
                       f"m:lock_t:links:{GROUP.id}"]:
            self.assertIn("صلاحياتك", self.texts(self.press(target, STAFF)))
        previous = locks.is_locked(GROUP.id, "links")
        self.send("اقفل الروابط", STAFF, GROUP)
        self.assertEqual(locks.is_locked(GROUP.id, "links"), previous)
        self.press("m:add_subject", STAFF)
        permissions.set_permissions(STAFF.id, {"analytics"})
        self.assertIn("اتلغت", self.texts(self.send("Stage3 revoked subject", STAFF)))
        session = get_session()
        try:
            self.assertIsNone(session.query(Subject).filter_by(name="Stage3 revoked subject").first())
        finally:
            session.close()

    def test_legacy_admin_and_callback_chat(self):
        session = get_session()
        try:
            session.add(Admin(user_id=STAFF.id, name="old"))
            session.commit()
        finally:
            session.close()
        self.assertEqual(permissions.get_permissions(STAFF.id), set(permissions.PERMISSIONS))
        self.assertFalse(permissions.has_permission(STAFF.id, "owner"))
        self.assertIn("صلاحياتك", self.texts(self.press("m:admins", OWNER, GROUP)))
        self.assertIn("صلاحياتك", self.texts(self.press("m:admins", OWNER, Chat(id=STUDENT.id, type="private"))))
        self.assertIn("m:backup", self.buttons(self.send("/start", OWNER)))
        self.assertIn("SendDocument", [n for n, _ in self.press("m:backup", OWNER)])

    def test_owner_changes_limits_and_faq(self):
        self.press("m:priv_edit:private_daily_limit", OWNER)
        self.assertIn("رقم صحيح", self.texts(self.send("0", OWNER)))
        self.send("7", OWNER)
        self.assertEqual(private_quota.get_settings().daily_limit, 7)
        self.press("m:priv_set:private_enabled:0", STUDENT)
        self.assertTrue(private_quota.get_settings().enabled)
        self.press("m:faq_new:support", OWNER)
        self.send("سؤال خاص | إجابة واضحة", OWNER)
        item = next(item for item in student_support.catalog("support") if item.title == "سؤال خاص")
        self.assertIn("إجابة واضحة", self.texts(self.press(f"s:q:{item.key}")))
        self.assertIn("صلاحياتك", self.texts(self.press(f"m:faq_delete:{item.key}", STUDENT)))
        self.press(f"m:faq_toggle:{item.key}:0", OWNER)
        self.assertIn("مش متاح", self.texts(self.press(f"s:q:{item.key}")))
        self.assertEqual(self.ai_calls, [])

    def test_broadcast_confirm_and_replay(self):
        self.press(f"m:broadcast_group:{GROUP.id}", OWNER)
        calls = self.send("مرحبا بالطلاب", OWNER)
        self.assertFalse(any(n == "SendMessage" and m.chat_id == GROUP.id for n, m in calls))
        confirm = next(b for b in self.buttons(calls) if b.startswith("m:broadcast_send:"))
        calls = self.press(confirm, OWNER)
        self.assertTrue(any(n == "SendMessage" and m.chat_id == GROUP.id for n, m in calls))
        calls = self.press(confirm, OWNER)
        self.assertFalse(any(n == "SendMessage" and m.chat_id == GROUP.id for n, m in calls))

    def test_broadcast_only_registered_groups(self):
        for data in [f"m:broadcast_group:{STUDENT.id}", "m:sched_group:-987654321"]:
            self.assertIn("مش مسجل", self.texts(self.press(data, OWNER)))
            self.assertNotIn(OWNER.id, PENDING)
