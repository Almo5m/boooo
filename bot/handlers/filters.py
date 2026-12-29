from aiogram import Router, F
from aiogram.types import Message
import html
from database import get_session, Note, log_action
from bot.handlers.arabic_commands import is_group_admin, match_command
from bot import locks, word_filter

router = Router()

ADDFILTER_WORDS = {"اضف كلمة ممنوعة", "ضيف كلمة ممنوعة"}
DELFILTER_WORDS = {"احذف كلمة ممنوعة", "امسح كلمة ممنوعة"}
SAVE_WORDS = {"احفظ", "احفظها"}
NOTES_WORDS = {"الملاحظات"}
LOCK_WORDS = {"اقفل", "قفل"}
UNLOCK_WORDS = {"افتح", "فتح"}

CTRL_WORDS = ADDFILTER_WORDS | DELFILTER_WORDS | SAVE_WORDS | NOTES_WORDS | LOCK_WORDS | UNLOCK_WORDS


def is_filter_command(message: Message) -> bool:
    if not message.text or message.chat.type == "private":
        return False
    cmd, rest = match_command(message.text, CTRL_WORDS)
    if cmd is None:
        return False
    if cmd in LOCK_WORDS | UNLOCK_WORDS:
        key, confirmed = _parse_lock(rest)
        return key is not None and (not confirmed or (cmd in LOCK_WORDS and key in locks.BROAD_LOCKS))
    return True


def _parse_lock(rest: str) -> tuple[str | None, bool]:
    key = locks.find_lock_key(rest)
    if key:
        return key, False
    if rest.endswith(" تأكيد"):
        return locks.find_lock_key(rest.rsplit(" ", 1)[0]), True
    return None, False


@router.message(is_filter_command)
async def filter_control_router(message: Message):
    text = message.text.strip()
    cmd, rest = match_command(text, CTRL_WORDS)
    rest = rest.strip()

    if cmd in ADDFILTER_WORDS:
        if not await is_group_admin(message, "groups"):
            return
        parts = rest.split(maxsplit=1)
        if not parts:
            await message.reply("استخدم: اضف كلمة ممنوعة [الكلمة] [الرد اختياري]")
            return
        trigger, reply = parts[0], parts[1] if len(parts) > 1 else ""
        error = word_filter.add_word(message.chat.id, trigger, reply)
        if error:
            await message.reply(error)
            return
        log_action(message.chat.id, message.from_user.id, message.from_user.full_name, "filter_add", details=trigger)
        await message.reply(f"✅ تمت إضافة الفلتر على كلمة: {html.escape(trigger)}")
        return

    if cmd in DELFILTER_WORDS:
        if not await is_group_admin(message, "groups"):
            return
        if not rest:
            await message.reply("استخدم: احذف كلمة ممنوعة [الكلمة]")
            return
        removed = word_filter.remove_word(message.chat.id, rest)
        if removed:
            log_action(message.chat.id, message.from_user.id, message.from_user.full_name, "filter_del", details=rest)
        await message.reply("✅ تم حذف الفلتر." if removed else "مفيش كلمة ممنوعة بالاسم ده.")
        return

    if cmd in SAVE_WORDS:
        if not await is_group_admin(message, "groups"):
            return
        parts = rest.split(maxsplit=1)
        if len(parts) < 2:
            await message.reply("استخدم: احفظ [الكلمة_المفتاحية] [المحتوى]")
            return
        keyword, content = parts
        session = get_session()
        try:
            session.query(Note).filter_by(chat_id=message.chat.id, keyword=keyword.lower()).delete()
            session.add(Note(chat_id=message.chat.id, keyword=keyword.lower(), content=content))
            session.commit()
            log_action(message.chat.id, message.from_user.id, message.from_user.full_name, "note_add", details=keyword)
            await message.reply(f"✅ تم حفظ الملاحظة تحت الكلمة: #{keyword}")
        finally:
            session.close()
        return

    if cmd in NOTES_WORDS:
        session = get_session()
        try:
            notes = session.query(Note).filter_by(chat_id=message.chat.id).all()
            if not notes:
                await message.reply("مفيش ملاحظات محفوظة.")
                return
            text_out = "🗒 <b>الملاحظات المحفوظة:</b>\n" + "\n".join(f"• #{n.keyword}" for n in notes)
            await message.reply(text_out)
        finally:
            session.close()
        return

    if cmd in LOCK_WORDS or cmd in UNLOCK_WORDS:
        if not await is_group_admin(message, "groups"):
            return
        key, confirmed = _parse_lock(rest)
        locking = cmd in LOCK_WORDS
        label = locks.LOCKS[key]
        if locking and key in locks.BROAD_LOCKS and not confirmed:
            await message.reply(
                f"⚠️ قفل {label} ممكن يحذف كل رسائل الطلاب{' النصية' if key == 'chat' else ''}. "
                f"لو متأكد اكتب: اقفل {label} تأكيد"
            )
            return
        locks.set_lock(message.chat.id, key, locking, confirmed=confirmed)
        log_action(message.chat.id, message.from_user.id, message.from_user.full_name,
                   "lock" if locking else "unlock", details=label)
        await message.reply(f"{'🔒' if locking else '🔓'} تم {'قفل' if locking else 'فتح'}: {label}")
        return


# استدعاء الملاحظات (#كلمة). الأقفال والكلمات الممنوعة بتتطبق في الميدل وير.
@router.message(F.text.startswith("#"), F.chat.type != "private")
async def send_note(message: Message):
    keyword = message.text[1:].strip().lower()
    session = get_session()
    try:
        note = session.query(Note).filter_by(chat_id=message.chat.id, keyword=keyword).first()
    finally:
        session.close()
    if note:
        await message.reply(note.content)
