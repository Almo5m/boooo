from aiogram import Router, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, Message
from aiogram.filters import Command

from bot.ai_engine import BOT_PERSONA_NAME
from bot.help_texts import SECTIONS
from bot.permissions import can_access_panel

router = Router()


def help_keyboard(user_id: int) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text=title, callback_data=f"help:{key}")
        for key, (title, _) in SECTIONS.items()
        if key != "admin" or can_access_panel(user_id)
    ]
    return InlineKeyboardMarkup(inline_keyboard=[buttons])


@router.message(Command("start"), F.chat.type != "private")
async def start_cmd(message: Message):
    await message.reply(
        f"أهلاً بيك! أنا {BOT_PERSONA_NAME}، بساعد في إدارة جروب الصف الثالث الثانوي 🎓\nاكتب /help عشان تشوف كل الأوامر."
    )


@router.message(Command("help"))
async def help_cmd(message: Message):
    if message.chat.type == "private" and not can_access_panel(message.from_user.id):
        from bot.handlers.student_support import show_home
        await show_home(message)
        return
    await message.reply(SECTIONS["general"][1], reply_markup=help_keyboard(message.from_user.id))


@router.callback_query(F.data.startswith("help:"))
async def help_section(callback: CallbackQuery):
    key = callback.data.split(":", 1)[1]
    user_id = callback.from_user.id
    if key not in SECTIONS or (key == "admin" and not can_access_panel(user_id)):
        await callback.answer("القسم ده للمشرفين بس.", show_alert=True)
        return
    try:
        await callback.message.edit_text(SECTIONS[key][1], reply_markup=help_keyboard(user_id))
    except TelegramBadRequest as error:
        if "message is not modified" not in str(error):
            raise
    await callback.answer()
