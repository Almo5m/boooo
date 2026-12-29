"""أدوات مشتركة بين شاشات لوحة الخاص؛ تحقق مركزي لكل زر وعملية."""
from functools import wraps

from aiogram.types import CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, Message, MessageOriginUser, User

from bot.permissions import has_permission

PENDING: dict[int, dict] = {}
_KEEPS_PENDING = ("m:examq_toggle:", "m:examq_save", "m:examq_page:", "m:noop",
                  "m:sched_when:", "m:broadcast_send:")

PENDING_PERMISSIONS = {
    **{action: "education" for action in (
        "add_subject", "upload_questions", "q_text", "q_options", "q_correct", "q_explanation",
        "q_difficulty", "new_exam_title", "new_exam_time", "edit_exam_title", "edit_exam_time", "exam_picker"
    )},
    **{action: "groups" for action in (
        "edit_rules", "edit_welcome", "add_filter_word", "add_note", "add_vip", "add_auto_reply", "edit_warning_limit"
    )},
    **{action: "publishing" for action in ("schedule_content", "schedule_confirm", "broadcast_content", "broadcast_confirm")},
    "moderate": "moderation", "add_admin": "owner", "private_limit": "owner", "faq_edit": "owner",
}


def pending_allowed(user_id: int, pending: dict | None) -> bool:
    permission = PENDING_PERMISSIONS.get((pending or {}).get("action"))
    return bool(permission and has_permission(user_id, permission))


def kb(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=d) for t, d in row] for row in rows
    ])


def admin_only(permission: str = "panel"):
    """Check effective permission server-side, in the user's own private chat."""
    def decorate(func):
        @wraps(func)
        async def wrapper(callback: CallbackQuery):
            actor = callback.from_user.id
            chat = getattr(callback.message, "chat", None)
            if not chat or chat.type != "private" or chat.id != actor or not has_permission(actor, permission):
                # A revoked role must invalidate in-progress workflows as well.
                if actor in PENDING and not pending_allowed(actor, PENDING[actor]):
                    PENDING.pop(actor, None)
                await callback.answer("مش من صلاحياتك.", show_alert=True)
                return
            if not callback.data.startswith(_KEEPS_PENDING):
                PENDING.pop(actor, None)
            await func(callback)
        return wrapper
    return decorate


def user_from_input(message: Message) -> tuple[int | None, str]:
    """(الآيدي، الاسم) من رسالة محوّلة أو من رقم مكتوب."""
    origin = message.forward_origin
    if origin:
        if isinstance(origin, MessageOriginUser):
            user: User = origin.sender_user
            return user.id, user.full_name
        return None, ""
    text = (message.text or "").strip()
    if text.isdecimal() and len(text) <= 19:
        value = int(text)
        return (value, "") if 0 < value <= 2**63 - 1 else (None, "")
    return None, ""
