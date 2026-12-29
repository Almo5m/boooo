"""حماية الرسائل: القرار والتنفيذ والتسجيل في مكان واحد.

الحذف تلقائي فقط عند وجود مخالفة واضحة وصلاحيات مؤكدة. عند فشل التحقق أو
الحذف تُترك الرسالة ولا يتعطل بقية البوت. لا نسجل محتوى رسائل الطلاب.
"""
import html
import logging

from database import log_action
from bot import features, locks
from bot.permissions import is_exempt
from bot.word_filter import find_banned_word


async def _is_exempt(message) -> bool:
    if message.sender_chat and message.sender_chat.id == message.chat.id:
        return True
    if not message.from_user:
        return True
    if message.from_user.id == message.bot.id:
        return True
    return await is_exempt(message.bot, message.chat.id, message.from_user.id)


async def enforce(message, *, edited: bool = False) -> bool:
    """True فقط عند تأكيد حذف الرسالة من تليجرام."""
    if message.chat.type not in ("group", "supergroup") or locks.is_service_message(message):
        return False

    chat_id = message.chat.id
    try:
        if not features.is_enabled(chat_id, "message_guard"):
            return False
        active = locks.get_chat_locks(chat_id)
        key = "edit" if edited and "edit" in active else locks.violated_lock(
            message, active, check_repetition=not edited
        )
        banned = None if key else find_banned_word(chat_id, message.text or message.caption or "")
        if not key and not banned:
            return False
        if await _is_exempt(message):
            return False
    except Exception as error:
        logging.warning("Guard skipped (chat=%s, message=%s, error=%s)",
                        chat_id, message.message_id, type(error).__name__)
        return False

    try:
        deleted = await message.bot.delete_message(chat_id, message.message_id)
        if not deleted:
            return False
    except Exception as error:
        logging.warning("Guard could not delete (chat=%s, message=%s, error=%s)",
                        chat_id, message.message_id, type(error).__name__)
        return False

    reason = f"قفل {locks.LOCKS[key]}" if key else f"فلتر #{banned.id}"
    try:
        log_action(chat_id, message.bot.id, "بو", "auto_delete",
                   target_id=message.from_user.id if message.from_user else None,
                   target_name=message.from_user.full_name if message.from_user else "",
                   details=f"{reason}؛ رسالة #{message.message_id}")
    except Exception as error:
        logging.warning("Guard audit failed (chat=%s, message=%s, error=%s)",
                        chat_id, message.message_id, type(error).__name__)
    if banned and banned.reply:
        try:
            await message.bot.send_message(chat_id, html.escape(banned.reply[:1000]))
        except Exception as error:
            logging.warning("Guard notice failed (chat=%s, error=%s)", chat_id, type(error).__name__)
    return True
