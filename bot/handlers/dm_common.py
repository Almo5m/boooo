"""أدوات مشتركة بين شاشات لوحة الخاص."""
from functools import wraps

from aiogram.types import CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, Message, MessageOriginUser, User

from bot.permissions import is_bot_admin_id

# خطوة كل مشرف وسط عملية مستنية منه نص
PENDING: dict[int, dict] = {}

# أزرار بتكمّل عملية شغالة، فماينفعش تمسح حالتها
_KEEPS_PENDING = ("m:examq_toggle:", "m:examq_save", "m:examq_page:", "m:noop", "m:sched_when:")


def kb(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=d) for t, d in row] for row in rows
    ])


def admin_only(func):
    """للمشرفين بس. وأي زرار تنقل بيلغي العملية المعلقة، عشان "إلغاء" يلغي فعلًا."""
    @wraps(func)
    async def wrapper(callback: CallbackQuery):
        if not is_bot_admin_id(callback.from_user.id):
            await callback.answer("مش من صلاحياتك 🙏", show_alert=True)
            return
        if not callback.data.startswith(_KEEPS_PENDING):
            PENDING.pop(callback.from_user.id, None)
        await func(callback)
    return wrapper


def user_from_input(message: Message) -> tuple[int | None, str]:
    """(الآيدي، الاسم) من رسالة محوّلة أو من رقم مكتوب."""
    origin = message.forward_origin
    if origin:
        # لو صاحب الرسالة مخفي حسابه مانقراش أي رقم من نص الرسالة المحوّلة
        if isinstance(origin, MessageOriginUser):
            user: User = origin.sender_user
            return user.id, user.full_name
        return None, ""
    text = (message.text or "").strip()
    return (int(text), "") if text.isdecimal() else (None, "")
