from aiogram import Router
from aiogram.types import Message
from aiogram.exceptions import TelegramBadRequest, TelegramAPIError
from bot.ai_engine import get_ai_reply, BOT_PERSONA_NAME
from bot.formatting import format_ai_reply, to_plain
from bot.text_utils import contains_phrase
from bot import features
from bot.bot import is_owner
from bot import ai_engine, app_knowledge, nl_commands, poll_context, rate_limit, private_quota
from bot.handlers.quiz import ACTIVE_EXAMS
from bot.permissions import can_access_panel
from bot.handlers.dm_common import kb
from bot.handlers.student_support import quota_text

router = Router()

TRIGGER_WORDS = [BOT_PERSONA_NAME.lower(), "يا بوت", "يا مساعد", "يا روبوت"]

GREETING_PATTERNS = [
    "السلام عليكم", "سلام عليكم", "صباح الخير", "مساء الخير",
    "هاي", "هلا", "أهلا", "اهلا", "صباح النور", "مساء النور",
]


def _is_greeting(text: str) -> bool:
    low = text.strip().lower()
    return any(contains_phrase(low, g) for g in GREETING_PATTERNS)


def _is_direct_question(text: str) -> bool:
    # سؤال واضح المعالم: بينتهي بعلامة استفهام، وقصير بما يكفي إنه موجه مش جزء من نقاش طويل
    stripped = text.strip()
    return (stripped.endswith("؟") or stripped.endswith("?")) and len(stripped) <= 200


def _addressed(message: Message) -> bool:
    replied = message.reply_to_message
    return (
        any(contains_phrase(message.text or "", trigger) for trigger in TRIGGER_WORDS)
        or bool(replied and replied.from_user and replied.from_user.id == message.bot.id)
    )


async def is_ai_trigger(message: Message) -> bool:
    if not message.text or not message.from_user or message.from_user.is_bot or message.text.startswith("/"):
        return False
    if message.chat.type == "private":
        return True
    if not features.is_enabled(message.chat.id, "ai"):
        return False
    if _addressed(message):
        return True
    # اختيار صريح لكل جروب. الوضع الهادي لا يتدخل في نقاشات الطلاب.
    return features.is_enabled(message.chat.id, "ai_auto") and (
        _is_greeting(message.text) or _is_direct_question(message.text)
    )


TELEGRAM_LIMIT = 4000  # الحد الفعلي 4096، وسايبين هامش أمان


@router.message(is_ai_trigger)
async def ai_chat_reply(message: Message):
    user_id = message.from_user.id
    private = message.chat.type == "private"
    config = private_quota.get_settings() if private else None
    menu = kb([[("❓ أسئلة جاهزة", "s:faq"), ("⌂ القائمة", "s:home")]]) if private else None
    if private:
        if not config.enabled:
            await message.reply("الأسئلة الحرة متوقفة مؤقتًا. الأسئلة الجاهزة متاحة من القائمة.", reply_markup=menu)
            return
        if len(message.text) > config.max_chars:
            await message.reply(f"اختصر السؤال لحد {config.max_chars} حرف، أو اسأل عن نقطة واحدة.", reply_markup=menu)
            return
    if not (is_owner(user_id) if private else can_access_panel(user_id)):
        verdict = rate_limit.check(user_id)
        if verdict != "ok":
            if verdict == "warn":
                await message.reply(rate_limit.LIMIT_MESSAGE, reply_markup=menu)
            return

    replied = message.reply_to_message
    # الأوامر بالكلام العادي بس لما حد ينادي البوت أو يرد عليه في الجروب
    addressed = message.chat.type != "private" and _addressed(message)
    # Do not interpret questions explicitly about the Android app as commands for Telegram.
    app_question = app_knowledge.app_support_scope(message.text)
    allow_commands = addressed and not app_question
    quoted = (replied.text or replied.caption or "") if replied else ""
    if replied and replied.poll:
        # من غير الشرط ده العضو يقدر يسأل عن الإجابة والاختبار لسه شغال
        bot_quiz = replied.poll.type == "quiz" and replied.from_user and replied.from_user.id == message.bot.id
        if not replied.poll.is_closed and (message.chat.id in ACTIVE_EXAMS or bot_quiz):
            await message.reply("مش هينفع أقول حاجة عن السؤال والاختبار شغال 😄 اسألني أول ما يخلص.")
            return
        quoted = poll_context.describe(replied.poll)
    if private and ai_engine.API_KEY:
        verdict = private_quota.reserve(user_id, personal_exempt=is_owner(user_id))
        if verdict != "ok":
            text = {
                "user": "خلصت حصتك من الأسئلة الحرة النهارده. هتتجدد منتصف الليل بتوقيت القاهرة.",
                "global": "الحد العام للأسئلة الحرة خلص النهارده.",
                "disabled": "الأسئلة الحرة متوقفة مؤقتًا.",
            }.get(verdict, "مش قادر أتأكد من رصيدك دلوقتي.")
            await message.reply(text + " تقدر تستخدم الأسئلة الجاهزة بدون خصم.", reply_markup=menu)
            return
    if private:
        quoted = quoted[:700]
    instructions = nl_commands.instructions(user_id) if allow_commands else ""
    if private and config.support_only:
        instructions += "\nالمحادثة الخاصة مخصصة أساسًا لدعم تطبيق طالب علم. ساعد في أسئلة الاستخدام وتنظيم الدراسة المرتبط بالتطبيق، ولو موضوع غير مرتبط اختصر ووجّه الطالب للمساعدة عن التطبيق."
    try:
        await message.bot.send_chat_action(message.chat.id, "typing")
    except TelegramAPIError:
        pass
    raw_reply = await get_ai_reply(
        message.chat.id, message.from_user.full_name, message.text,
        quoted=quoted,
        user_id=user_id,
        thread_id=message.message_thread_id,
        from_owner=is_owner(message.from_user.id),
        extra_instructions=instructions,
        history_limit=6 if private else 16,
        response_tokens=500 if private else 800,
    )
    command = nl_commands.parse(raw_reply)
    if command:
        if allow_commands:
            await nl_commands.execute(message, command)
        elif app_question or private:
            await message.reply("ماقدرش أنفّذ تغيير داخل تطبيق طالب علم من تليجرام. ممكن أشرح لك الخطوات لو تحدد اللي عايز تعمله.", reply_markup=menu)
        return
    formatted = format_ai_reply(raw_reply)
    if private:
        formatted += "\n\n" + quota_text(user_id)

    # رد طويل: بنبعته نص عادي مقسّم عشان وسوم HTML مايتقطعش نصها
    if len(formatted) > TELEGRAM_LIMIT:
        plain = to_plain(formatted)
        for i in range(0, len(plain), TELEGRAM_LIMIT):
            await message.reply(plain[i:i + TELEGRAM_LIMIT], parse_mode=None,
                                reply_markup=menu if i + TELEGRAM_LIMIT >= len(plain) else None)
        return

    try:
        await message.reply(formatted, reply_markup=menu)
    except TelegramBadRequest:
        # لو تليجرام مقدرش يقرا التنسيق لأي سبب، نبعت الرد كنص عادي بدل ما الطالب مايستلمش حاجة
        await message.reply(to_plain(formatted), parse_mode=None, reply_markup=menu)
