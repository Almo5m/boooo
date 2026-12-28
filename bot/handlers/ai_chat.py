from aiogram import Router
from aiogram.types import Message
from aiogram.exceptions import TelegramBadRequest
from bot.ai_engine import get_ai_reply, BOT_PERSONA_NAME
from bot.formatting import format_ai_reply, to_plain
from bot.text_utils import contains_phrase
from bot import features
from bot.bot import is_owner
from bot import nl_commands, poll_context, rate_limit
from bot.handlers.quiz import ACTIVE_EXAMS
from bot.permissions import is_bot_admin_id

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


async def is_ai_trigger(message: Message) -> bool:
    if not message.text:
        return False
    if message.chat.type != "private" and not features.is_enabled(message.chat.id, "ai"):
        return False

    # رد على رسالة البوت نفسه
    if message.reply_to_message and message.reply_to_message.from_user:
        me = await message.bot.me()
        if message.reply_to_message.from_user.id == me.id:
            return True

    low = message.text.lower()

    # مناداة صريحة بالاسم
    if any(contains_phrase(low, trigger) for trigger in TRIGGER_WORDS):
        return True

    # في الخاص: أي رسالة تتفاعل معاها طالما مش أمر تحكم
    if message.chat.type == "private":
        return True

    # في الجروب: سلام أو سؤال مباشر بس (عشان مايردش على كل حاجة)
    return _is_greeting(message.text) or _is_direct_question(message.text)


TELEGRAM_LIMIT = 4000  # الحد الفعلي 4096، وسايبين هامش أمان


@router.message(is_ai_trigger)
async def ai_chat_reply(message: Message):
    await message.bot.send_chat_action(message.chat.id, "typing")
    user_id = message.from_user.id
    if not is_bot_admin_id(user_id):
        verdict = rate_limit.check(user_id)
        if verdict != "ok":
            if verdict == "warn":
                await message.reply(rate_limit.LIMIT_MESSAGE)
            return

    replied = message.reply_to_message
    # الأوامر بالكلام العادي بس لما حد ينادي البوت أو يرد عليه في الجروب
    addressed = message.chat.type != "private" and (
        any(contains_phrase(message.text, trigger) for trigger in TRIGGER_WORDS)
        or bool(replied and replied.from_user and replied.from_user.id == message.bot.id)
    )
    quoted = (replied.text or replied.caption or "") if replied else ""
    if replied and replied.poll:
        # من غير الشرط ده العضو يقدر يسأل عن الإجابة والاختبار لسه شغال
        if not replied.poll.is_closed and ACTIVE_EXAMS:
            await message.reply("مش هينفع أقول حاجة عن السؤال والاختبار شغال 😄 اسألني أول ما يخلص.")
            return
        quoted = poll_context.describe(replied.poll)
    raw_reply = await get_ai_reply(
        message.chat.id, message.from_user.full_name, message.text,
        quoted=quoted,
        from_owner=is_owner(message.from_user.id),
        extra_instructions=nl_commands.instructions(user_id) if addressed else "",
    )
    command = nl_commands.parse(raw_reply)
    if command:
        if addressed:
            await nl_commands.execute(message, command)
        return
    formatted = format_ai_reply(raw_reply)

    # رد طويل: بنبعته نص عادي مقسّم عشان وسوم HTML مايتقطعش نصها
    if len(formatted) > TELEGRAM_LIMIT:
        plain = to_plain(formatted)
        for i in range(0, len(plain), TELEGRAM_LIMIT):
            await message.reply(plain[i:i + TELEGRAM_LIMIT], parse_mode=None)
        return

    try:
        await message.reply(formatted)
    except TelegramBadRequest:
        # لو تليجرام مقدرش يقرا التنسيق لأي سبب، نبعت الرد كنص عادي بدل ما الطالب مايستلمش حاجة
        await message.reply(to_plain(formatted), parse_mode=None)
