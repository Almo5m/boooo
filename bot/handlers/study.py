"""أوامر جلسات المذاكرة، عداد الامتحانات، وأوامر المرح."""
import html

from aiogram import Router, F
from aiogram.types import CallbackQuery, Message

from database import log_action
from bot import countdown, features, rate_limit, study
from bot.permissions import can_access_panel
from bot.ai_engine import get_ai_reply
from bot.formatting import format_ai_reply
from bot.handlers.arabic_commands import is_group_admin, match_command
from bot.text_utils import normalize_arabic

router = Router()

# المفاتيح متكتوبة بعد التوحيد
EXACT_COMMANDS = {
    "كام باقي": "left", "انهاء الجلسه": "end", "ترتيب المذاكره": "ranking", "فاضل كام": "countdown",
}
FUN_REQUESTS = {
    "نكته": "قولي نكتة قصيرة مصرية نضيفة تناسب طلاب ثانوي.",
    "فزوره": "قولي فزورة قصيرة ليها حل واضح، وماتقولش الحل غير لما أسأل.",
    "حمسني": "حمّسني أقوم أذاكر بكلمتين من القلب وبخفة دم، من غير محاضرة.",
}
SESSION_WORD = "جلسه"
EXAM_PHRASE = "ميعاد الامتحان"


def _parse(message: Message) -> tuple[str, str] | None:
    """(الأمر، اللي بعده) أو None لو الرسالة مش من أوامرنا."""
    if not message.text or message.chat.type == "private":
        return None
    text = normalize_arabic(message.text).rstrip("؟? ")
    if text in EXACT_COMMANDS:
        return EXACT_COMMANDS[text], ""
    if text in FUN_REQUESTS:
        return "fun", text
    word, _, rest = text.partition(" ")
    # "جلسة" لوحدها أو وراها رقم بس، عشان الكلام العادي مايبدأش جلسة
    if word == SESSION_WORD and (not rest or rest.isdecimal()):
        return "start", rest
    command, date_text = match_command(message.text, {EXAM_PHRASE})
    if command and countdown.parse_date(date_text):
        return "set_date", date_text
    return None


def study_command(message: Message) -> dict | bool:
    parsed = _parse(message)
    return {"parsed": parsed} if parsed else False


@router.message(study_command)
async def handle(message: Message, parsed: tuple[str, str]):
    command, argument = parsed
    chat_id, user = message.chat.id, message.from_user

    if command == "countdown":
        await message.reply(countdown.status_text(chat_id))
    elif command == "set_date":
        if not await is_group_admin(message, "education"):
            return
        day = countdown.parse_date(argument)
        if day < countdown.today():
            await message.reply("الميعاد ده عدّى.")
            return
        countdown.set_date(chat_id, day)
        log_action(chat_id, user.id, user.full_name, "exam_date", details=day.isoformat())
        await message.reply(countdown.status_text(chat_id))
    elif command == "fun":
        if not features.is_enabled(chat_id, "ai"):
            await message.reply("الذكاء متعطل في الجروب ده.")
            return
        if not can_access_panel(user.id) and rate_limit.check(user.id) != "ok":
            await message.reply(rate_limit.LIMIT_MESSAGE)
            return
        await message.bot.send_chat_action(chat_id, "typing")
        reply = await get_ai_reply(chat_id, user.full_name, FUN_REQUESTS[argument])
        await message.reply(format_ai_reply(reply))
    elif command == "ranking":
        rows = study.weekly_ranking(chat_id)
        lines = [f"{i}. {html.escape(name)}: {minutes} دقيقة" for i, (name, minutes) in enumerate(rows, 1)]
        await message.reply(
            "📊 <b>ترتيب المذاكرة (آخر ٧ أيام)</b>\n" + "\n".join(lines) if rows else "لسه مفيش جلسات الأسبوع ده."
        )
    elif not features.is_enabled(chat_id, "study"):
        await message.reply("الجلسات متعطلة. المشرف يكتب: تفعيل الجلسات")
    elif command == "start":
        minutes = int(argument) if argument else study.DEFAULT_MINUTES
        if not study.MIN_MINUTES <= minutes <= study.MAX_MINUTES:
            await message.reply(f"المدة من {study.MIN_MINUTES} لـ {study.MAX_MINUTES} دقيقة.")
        elif not await study.start(message.bot, chat_id, user, minutes):
            await message.reply("فيه جلسة شغالة بالفعل. دوس \"أنا معاكم\" على رسالتها.")
    else:
        await _left_or_end(message, command)


async def _left_or_end(message: Message, command: str):
    chat_id = message.chat.id
    active = study.get_active(chat_id)
    if not active:
        await message.reply("مفيش جلسة شغالة. اكتب: جلسة 25")
    elif command == "left":
        what = "المذاكرة" if active.phase == "study" else "الراحة"
        await message.reply(f"⏳ باقي على {what}: {study.minutes_left(active)} دقيقة")
    elif active.phase != "study":
        await message.reply("الجلسة خلصت خلاص، دي الراحة.")
    elif active.starter_id == message.from_user.id or await is_group_admin(message, "education"):
        await study.finish(message.bot, chat_id)
    else:
        await message.reply("اللي بدأ الجلسة أو المشرف بس يقدر ينهيها.")


@router.callback_query(F.data == study.JOIN_CALLBACK)
async def join_button(callback: CallbackQuery):
    await callback.answer(study.join(callback.message.chat.id, callback.from_user))
