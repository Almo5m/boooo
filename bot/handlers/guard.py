"""حراسة الجروب: التعامل مع الرسائل المعدّلة (قفل التعديل)."""
from aiogram import Router, F
from aiogram.types import Message
from bot import locks
from bot.permissions import is_exempt

router = Router()


@router.edited_message(F.chat.type.in_({"group", "supergroup"}))
async def on_edited_message(message: Message):
    if not locks.is_locked(message.chat.id, "edit") or not message.from_user:
        return
    if await is_exempt(message.bot, message.chat.id, message.from_user.id):
        return
    try:
        await message.bot.delete_message(message.chat.id, message.message_id)
    except Exception:
        pass
