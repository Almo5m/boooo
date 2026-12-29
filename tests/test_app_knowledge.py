"""اختبار معرفة طالب علم: استرجاع محلي ومحاكاة المزود، بلا شبكة حقيقية."""
import asyncio
import json
import unittest
from unittest.mock import patch

import httpx
from aiogram.types import Chat, Update
from test_batch2 import MEMBER, main, _message
from test_batch3 import Session
from bot import ai_engine, app_knowledge as kb, study, rate_limit, features
from bot.handlers import ai_chat

CHAT = Chat(id=-9971, type="supergroup", title="اختبار المعرفة")


class RetrievalTest(unittest.TestCase):
    def test_reference_is_curated_and_sections_load(self):
        sections = kb._sections()
        self.assertEqual(set(sections), set(kb.TOPICS))
        raw = kb.SOURCE.read_text(encoding="utf-8")
        self.assertNotIn("ملحق لكلود", raw)
        self.assertNotIn("الوضع المبلغ عنه أثناء الاختبار", raw)
        self.assertNotIn("supabase/functions", raw)

    def test_representative_student_queries_find_right_topic(self):
        cases = [
            ("أنا مراكم 12 محاضرة أعمل إيه؟", "9.1"),
            ("أنا مش قادر أخلص التراكمات قبل الجمعة؟", "9"),
            ("أنا مراكم واجبات", "9.2"),
            ("حليت واجب بس مش ظاهر إنه متسلم؟", "10"),
            ("أضيف ميعاد ثابت للواجب فين؟", "10"),
            ("مش عايز المنهج القديم يضيع عند إضافة الجديد؟", "5"),
            ("فين فيديوهات المدرسين؟", "6"),
            ("الوقت اللي قضيته على الجدول بيتحسب؟", "7"),
            ("أنا قفلت الموبايل والعداد في الروم وقف؟", "15"),
            ("كل واحد يحل 150 سؤال في التحدي في الروم؟", "17"),
            ("معايا كود صاحبي مش بيشتغل؟", "14"),
            ("أكواد دعوة مش بتطلعلي؟", "14"),
            ("دخلت بالكود بس مش شايف الروم؟", "14"),
            ("إزاي أعدل مهامي في الروم؟", "16"),
            ("عايز أخلي الجدول على التابلت والموبايل؟", "21"),
            ("برنامج التشغيل بيقول لازم أحدث؟", "21"),
            ("ليه مفيش ملخصات في مادة؟", "11"),
            ("إزاي أرسم ملخص؟", "11"),
            ("إزاي أحافظ على الستريك؟", "12"),
            ("عندي مشكلة إشعارات على سامسونج؟", "20"),
            ("شات بو قال خلصت الرسائل؟", "22"),
            ("إزاي أغيّر من علمي لأدبي في الحساب؟", "3"),
            ("ممكن تمسحلي المهام في التطبيق؟", "4"),
            ("دفعت وعايز اشتري روم؟", "14"),
        ]
        for question, key in cases:
            with self.subTest(question=question):
                result = kb.select_knowledge(question)
                self.assertIn(key, result.topic_ids)
                self.assertLessEqual(len(result.context), kb.MAX_CONTEXT_CHARS)

    def test_academic_and_telegram_commands_not_mistaken_for_app_intent(self):
        for question in ("اشرح الفرق بين الجلوكوز والفركتوز", "تطبيق قانون نيوتن", "يا بو عايز جلسة 30"):
            self.assertFalse(kb.explicit_app_question(question))
            self.assertFalse(kb.select_knowledge(question).context)
        self.assertIsNone(kb.offline_answer("اشعارات تليجرام مش بتوصل"))

    def test_general_homework_does_not_get_backlog_topic_as_primary(self):
        result = kb.select_knowledge("يا بو إيه طريقة تسجيل الواجب في التطبيق؟")
        self.assertEqual(result.topic_ids[0], "10")
        self.assertNotIn("9.2", result.topic_ids)

    def test_context_budget(self):
        question = "طالب علم تراكماتي محاضرات واجبات الستريك نسخ احتياطي روم صالة المذاكرة الإشعارات بومودورو"
        result = kb.select_knowledge(question)
        self.assertLessEqual(len(result.context), kb.MAX_CONTEXT_CHARS)
        self.assertLessEqual(len(result.topic_ids), kb.MAX_TOPICS)
        self.assertTrue(result.context)

    def test_followup_can_retrieve_previous_topic_but_not_inject_user_text(self):
        result = kb.select_knowledge("طب إزاي؟", previous="يا بو في التطبيق النسخة الاحتياطية فين؟ سر خاص")
        self.assertIn("21", result.topic_ids)
        self.assertNotIn("سر خاص", result.context)

    def test_faq_safety_and_no_current_pricing_claim(self):
        restore = kb.offline_answer("ازاي استعادة نسخة احتياطية في التطبيق")
        self.assertIn("بتستبدل", restore)
        self.assertIn("منفصل", restore)
        payment = kb.offline_answer("الروم بكام")
        self.assertIn("ماقدرش أؤكد سعر", payment)
        self.assertIn("تواصل معنا", payment)
        self.assertIsNone(kb.offline_answer("اشرح قانون أوم"))
        self.assertIsNone(kb.offline_answer("اريد سعر حاجة غير معروفة"))

    def test_distinct_app_workflows(self):
        timer = kb.offline_answer("يا بو العداد في الروم بيقف لما أقفل الموبايل")
        self.assertIn("مختلف عن المؤقت الشخصي", timer)
        grade = kb.offline_answer("في التطبيق حليت واجب ومش عارف الدرجة")
        self.assertIn("ماتسجلش درجة تخمينية", grade)
        homework = kb.offline_answer("في التطبيق أضيف ميعاد ثابت للواجب فين")
        self.assertIn("ميعاد التسليم الثابت", homework)


class ProviderTest(unittest.TestCase):
    def setUp(self):
        ai_engine._history.clear()

    def tearDown(self):
        ai_engine._history.clear()

    def mock_request(self, question, *, status=200, response="رد", quoted="", user_id=333):
        captured = []
        real_client = httpx.AsyncClient

        def handle(request):
            captured.append(json.loads(request.content))
            return httpx.Response(status, json={"choices": [{"message": {"content": response}}]})

        def client(*args, **kwargs):
            return real_client(*args, **kwargs, transport=httpx.MockTransport(handle))

        with patch.object(ai_engine, "API_KEY", "fake"), patch.object(ai_engine.httpx, "AsyncClient", client), patch.object(ai_engine, "AI_PROVIDER", "groq"):
            answer = asyncio.run(ai_engine.get_ai_reply(CHAT.id, "طالب", question, quoted=quoted, user_id=user_id))
        return answer, captured

    def test_provider_gets_only_relevant_app_knowledge(self):
        result, calls = self.mock_request("يا بو في التطبيق إزاي أنقل البيانات للجهاز الجديد؟")
        self.assertEqual(result, "رد")
        system = calls[0]["messages"][0]["content"]
        self.assertIn(kb.VERSION, system)
        self.assertIn("تستبدل بيانات الجهاز المستهدف", system)
        self.assertNotIn("غرف المذاكرة — الجلسة", system)
        self.assertNotIn("ملحق لكلود", system)

    def test_provider_gets_no_app_reference_for_academic_question(self):
        _, calls = self.mock_request("اشرح قانون أوم")
        self.assertNotIn("مرجع موثوق لواجهة طالب علم", calls[0]["messages"][0]["content"])

    def test_quota_error_and_empty_reply_have_offline_answer(self):
        for status, response in ((429, "error"), (503, "error"), (200, "")):
            answer, _ = self.mock_request("يا بو أنا مراكم محاضرات أعمل إيه", status=status, response=response)
            self.assertIn("احسب ورقتي", answer)

    def test_no_provider_key_faq_still_works_and_no_internal_settings_for_students(self):
        with patch.object(ai_engine, "API_KEY", ""):
            answer = asyncio.run(ai_engine.get_ai_reply(CHAT.id, "طالب", "يا بو تراكمات الواجبات", user_id=1))
            self.assertIn("احسب واجباتي", answer)
            unknown = asyncio.run(ai_engine.get_ai_reply(CHAT.id, "طالب", "اشرح قانون أوم", user_id=1))
            self.assertNotIn("API_KEY", unknown)
            self.assertNotIn("Railway", unknown)

    def test_model_app_command_never_executes_on_telegram(self):
        main.bot.session = Session()
        study._clear(CHAT.id)
        rate_limit.reset()
        features.set_enabled(CHAT.id, "ai", True)
        seen = {}

        async def fake_ai(*args, **kwargs):
            seen.update(kwargs)
            return "CMD: جلسة 30"

        with patch.object(ai_chat, "get_ai_reply", fake_ai):
            asyncio.run(main.dp.feed_update(main.bot, Update(update_id=51, message=_message(
                "يا بو اعمللي جلسة في تطبيق طالب علم", MEMBER, CHAT))))
        self.assertEqual(seen["extra_instructions"], "")
        self.assertIsNone(study.get_active(CHAT.id))
        texts = " ".join(getattr(method, "text", None) or "" for _, method in main.bot.session.calls)
        self.assertIn("ماقدرش أنفّذ تغيير داخل تطبيق طالب علم", texts)
