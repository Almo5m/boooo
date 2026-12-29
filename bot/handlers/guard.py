"""إعادة فحص الرسائل المعدلة عشان القواعد ماتتجاوزش بالتعديل."""
from aiogram import Router, F
from aiogram.types import Message
from bot.message_guard import enforce

router = Router()


@router.edited_message(F.chat.type.in_({"group", "supergroup"}))
async def on_edited_message(message: Message):
    await enforce(message, edited=True)
