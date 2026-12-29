"""أوامر المعلومات: ايدي، معلوماتي، الرابط، المجموعه، الساعه، التاريخ، الاقفال، المشرفين."""
import datetime
import html
from zoneinfo import ZoneInfo

from aiogram import Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import Message

from database import get_session, Admin, BotUser, StudentPoints, Warning
from bot import locks, features
from bot.bot import OWNER_IDS
from bot.handlers.arabic_commands import is_group_admin, match_command, resolve_target
from bot.handlers.welcome import get_or_create_settings
from bot.permissions import rank_of, list_vips, can_access_panel
from bot.points import get_badge
from bot.text_utils import normalize_arabic

router = Router()

CAIRO = ZoneInfo("Africa/Cairo")
WEEKDAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
          "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]

# المفاتيح متكتوبة بعد التوحيد (ه بدل ة، ا بدل أ)
COMMANDS = {
    "ايدي": "id", "معلوماتي": "me", "الرابط": "link", "المجموعه": "group",
    "الساعه": "time", "التاريخ": "date", "الاقفال": "locks", "المشرفين": "admins",
}
WORKS_IN_PRIVATE = {"id", "time", "date"}

_invite_links: dict[int, str] = {}


def _parse(message: Message) -> str | None:
    if not message.text:
        return None
    text = normalize_arabic(message.text)
    command = COMMANDS.get(text)
    if not command:
        # "ايدي @user" بس هو اللي بياخد حاجة بعده
        word, rest = match_command(text, {"ايدي"})
        command = "id" if word and rest.startswith("@") and len(rest.split()) == 1 else None
    if command and message.chat.type == "private" and command not in WORKS_IN_PRIVATE:
        return None
    return command


def is_info_command(message: Message) -> dict | bool:
    command = _parse(message)
    return {"command": command} if command else False


async def _show_id(message: Message):
    rest = message.text.strip().partition(" ")[2]
    if message.reply_to_message or rest:
        target, _, error = resolve_target(message, rest)
        if not target:
            await message.reply(error)
            return
        await message.reply(f"🆔 {html.escape(target.full_name)}: <code>{target.id}</code>")
        return
    lines = [f"🆔 آيديك: <code>{message.from_user.id}</code>"]
    if message.chat.type != "private":
        lines.append(f"آيدي الجروب: <code>{message.chat.id}</code>")
    await message.reply("\n".join(lines))


async def _show_me(message: Message):
    chat_id, user = message.chat.id, message.from_user
    session = get_session()
    try:
        known = session.query(BotUser).filter_by(user_id=user.id).first()
        score = session.query(StudentPoints).filter_by(chat_id=chat_id, user_id=user.id).first()
        warnings = session.query(Warning).filter_by(chat_id=chat_id, user_id=user.id).count()
        max_warnings = get_or_create_settings(session, chat_id).max_warnings
        messages = known.message_count if known else 0
        points = score.points if score else 0
    finally:
        session.close()
    emoji, badge = get_badge(points)
    await message.reply(
        f"👤 <b>{html.escape(user.full_name)}</b>\n"
        f"🎖 الرتبة: {rank_of(chat_id, user.id)}\n"
        f"💬 رسايلك مع البوت: {messages}\n"
        f"🏆 نقاطك: {points} ({emoji} {badge})\n"
        f"⚠️ تحذيراتك: {warnings}/{max_warnings}"
    )


async def _show_link(message: Message):
    if not await is_group_admin(message, "groups"):
        return
    chat_id = message.chat.id
    if chat_id not in _invite_links:
        try:
            link = await message.bot.create_chat_invite_link(chat_id, name="bot")
        except TelegramAPIError:
            await message.reply("مقدرتش أعمل رابط. اتأكد إن البوت أدمن وعنده صلاحية دعوة الأعضاء.")
            return
        _invite_links[chat_id] = link.invite_link
    await message.reply(f"🔗 رابط الجروب:\n{_invite_links[chat_id]}")


async def _show_group(message: Message):
    chat = message.chat
    try:
        members = await message.bot.get_chat_member_count(chat.id)
    except TelegramAPIError:
        members = "غير معروف"
    await message.reply(
        f"👥 <b>{html.escape(chat.title or '')}</b>\n"
        f"🆔 <code>{chat.id}</code>\n"
        f"عدد الأعضاء: {members}\n"
        f"الأقفال المفعّلة: {len(locks.get_chat_locks(chat.id))}\n"
        f"المميزين: {len(list_vips(chat.id))}"
    )


async def _show_admins(message: Message):
    session = get_session()
    try:
        owners = session.query(BotUser).filter(BotUser.user_id.in_(OWNER_IDS)).all()
        owner_names = [u.name for u in owners if u.name] or ["المالك"]
        admin_names = []
        for admin in session.query(Admin).all():
            if not can_access_panel(admin.user_id):
                continue
            known = session.query(BotUser).filter_by(user_id=admin.user_id).first()
            admin_names.append(admin.name or (known.name if known else "") or "مشرف")
    finally:
        session.close()
    lines = [f"👑 {html.escape(n)}" for n in owner_names] + [f"🛡 {html.escape(n)}" for n in admin_names]
    await message.reply("<b>المشرفين على البوت:</b>\n" + "\n".join(lines))


@router.message(is_info_command)
async def info_router(message: Message, command: str):
    now = datetime.datetime.now(CAIRO)
    if command == "time":
        period = "ص" if now.hour < 12 else "م"
        await message.reply(f"🕒 الساعة {now.hour % 12 or 12}:{now.minute:02d} {period} بتوقيت القاهرة")
    elif command == "date":
        await message.reply(f"📅 {WEEKDAYS[now.weekday()]} {now.day} {MONTHS[now.month - 1]} {now.year}")
    elif command == "locks":
        await message.reply(locks.locks_status_text(message.chat.id) + ("\n\n🛡 الحماية التلقائية شغالة." if features.is_enabled(message.chat.id, "message_guard") else "\n\n⏸ الحماية التلقائية متوقفة."))
    elif command == "id":
        await _show_id(message)
    elif command == "me":
        await _show_me(message)
    elif command == "link":
        await _show_link(message)
    elif command == "group":
        await _show_group(message)
    else:
        await _show_admins(message)
