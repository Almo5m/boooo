from aiogram import Router, F
from aiogram.types import Message
from database import get_session, FilterWord, Note, log_action
from bot.handlers.welcome import get_or_create_settings
from bot.handlers.arabic_commands import is_group_admin, match_command
from bot import locks
from bot.permissions import is_exempt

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
        return locks.find_lock_key(rest) is not None
    return True


@router.message(is_filter_command)
async def filter_control_router(message: Message):
    text = message.text.strip()
    cmd, rest = match_command(text, CTRL_WORDS)
    rest = rest.strip()

    if cmd in ADDFILTER_WORDS:
        if not await is_group_admin(message):
            return
        parts = rest.split(maxsplit=1)
        if len(parts) < 2:
            await message.reply("استخدم: اضف كلمة ممنوعة [الكلمة] [الرد]")
            return
        trigger, reply = parts
        session = get_session()
        try:
            session.add(FilterWord(chat_id=message.chat.id, trigger=trigger.lower(), reply=reply))
            session.commit()
            log_action(message.chat.id, message.from_user.id, message.from_user.full_name, "filter_add", details=trigger)
            await message.reply(f"✅ تمت إضافة الفلتر على كلمة: {trigger}")
        finally:
            session.close()
        return

    if cmd in DELFILTER_WORDS:
        if not await is_group_admin(message):
            return
        if not rest:
            await message.reply("استخدم: احذف كلمة ممنوعة [الكلمة]")
            return
        session = get_session()
        try:
            session.query(FilterWord).filter_by(chat_id=message.chat.id, trigger=rest.lower()).delete()
            session.commit()
            log_action(message.chat.id, message.from_user.id, message.from_user.full_name, "filter_del", details=rest)
            await message.reply("✅ تم حذف الفلتر.")
        finally:
            session.close()
        return

    if cmd in SAVE_WORDS:
        if not await is_group_admin(message):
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
        if not await is_group_admin(message):
            return
        key = locks.find_lock_key(rest)
        locking = cmd in LOCK_WORDS
        locks.set_lock(message.chat.id, key, locking)
        label = locks.LOCKS[key]
        log_action(message.chat.id, message.from_user.id, message.from_user.full_name,
                   "lock" if locking else "unlock", details=label)
        await message.reply(f"{'🔒' if locking else '🔓'} تم {'قفل' if locking else 'فتح'}: {label}")
        return


# هاندلر عام لأي رسالة نصية: الملاحظات (#كلمة) والكلمات الممنوعة.
# أقفال الروابط/التوجيه/الملصقات وغيرها بتتطبق في LockEnforcerMiddleware قبل ما توصل هنا.
@router.message(F.text, F.chat.type != "private")
async def handle_text(message: Message):
    session = get_session()
    try:
        if message.text.startswith("#"):
            keyword = message.text[1:].strip().lower()
            note = session.query(Note).filter_by(chat_id=message.chat.id, keyword=keyword).first()
            if note:
                await message.reply(note.content)
                return

        filters_ = session.query(FilterWord).filter_by(chat_id=message.chat.id).all()
        low = message.text.lower()
        for f in filters_:
            if f.trigger in low:
                if message.from_user and await is_exempt(message.bot, message.chat.id, message.from_user.id):
                    return  # المشرفين والمميزين مستثنين من الكلمات الممنوعة
                try:
                    await message.delete()
                except Exception:
                    pass
                if f.reply:
                    await message.answer(f.reply)
                return
    finally:
        session.close()
