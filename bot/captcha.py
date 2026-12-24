"""التحقق من العضو الجديد: بيتقيّد لحد ما يدوس الزرار، ولو المهلة خلصت بيتطرد."""
import datetime
import html
import logging

from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, User

from database import get_session, PendingCaptcha, log_action
from bot import moderation
from scheduler import scheduler

TIMEOUT_SECONDS = 120
CALLBACK_PREFIX = "cap:"


def _job_id(chat_id: int, user_id: int) -> str:
    return f"captcha_{chat_id}_{user_id}"


def claim(chat_id: int, user_id: int) -> int | None:
    """بتشيل التحقق المعلق وترجّع آيدي رسالته. مرة واحدة بس، عشان الزرار والمهلة مايتخانقوش."""
    session = get_session()
    try:
        row = session.query(PendingCaptcha).filter_by(chat_id=chat_id, user_id=user_id).first()
        if not row:
            return None
        message_id = row.message_id
        session.delete(row)
        session.commit()
        return message_id
    finally:
        session.close()


def _schedule(bot, chat_id: int, user_id: int, expires_at: datetime.datetime):
    scheduler.add_job(
        expire, "date", run_date=expires_at.replace(tzinfo=datetime.timezone.utc),
        args=[bot, chat_id, user_id], id=_job_id(chat_id, user_id),
        replace_existing=True, misfire_grace_time=None,
    )


async def _delete_message(bot, chat_id: int, message_id: int):
    try:
        await bot.delete_message(chat_id, message_id)
    except TelegramAPIError:
        pass


async def start(bot, chat_id: int, user: User) -> bool:
    """بترجع False لو البوت ماعرفش يقيّد العضو (مش أدمن مثلًا)."""
    try:
        await bot.restrict_chat_member(chat_id, user.id, moderation.NO_PERMS)
    except TelegramAPIError as error:
        logging.warning("captcha restrict failed in %s: %s", chat_id, error)
        return False

    button = InlineKeyboardButton(text="✅ أنا مش بوت", callback_data=f"{CALLBACK_PREFIX}{user.id}")
    try:
        sent = await bot.send_message(
            chat_id,
            f"أهلاً <a href=\"tg://user?id={user.id}\">{html.escape(user.full_name)}</a> 👋\n"
            f"دوس على الزرار خلال {TIMEOUT_SECONDS // 60} دقيقة عشان تقدر تكتب.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[button]]),
        )
    except TelegramAPIError:
        # من غير الزرار العضو هيفضل مكتوم للأبد، فنرجّعله صلاحياته
        await moderation.restore_permissions(bot, chat_id, user.id)
        return False

    expires_at = datetime.datetime.utcnow() + datetime.timedelta(seconds=TIMEOUT_SECONDS)
    claim(chat_id, user.id)
    session = get_session()
    try:
        session.add(PendingCaptcha(chat_id=chat_id, user_id=user.id, message_id=sent.message_id, expires_at=expires_at))
        session.commit()
    finally:
        session.close()
    _schedule(bot, chat_id, user.id, expires_at)
    return True


async def passed(bot, chat_id: int, user_id: int) -> bool:
    message_id = claim(chat_id, user_id)
    if message_id is None:
        return False
    if scheduler.get_job(_job_id(chat_id, user_id)):
        scheduler.remove_job(_job_id(chat_id, user_id))
    await moderation.restore_permissions(bot, chat_id, user_id)
    await _delete_message(bot, chat_id, message_id)
    return True


async def expire(bot, chat_id: int, user_id: int):
    message_id = claim(chat_id, user_id)
    if message_id is None:
        return
    try:
        # طرد مش حظر: يقدر يدخل تاني ويجرب
        await bot.ban_chat_member(chat_id, user_id)
        await bot.unban_chat_member(chat_id, user_id, only_if_banned=True)
        log_action(chat_id, 0, "التحقق", "kick", user_id, details="ماأكدش في المهلة")
    except TelegramAPIError as error:
        logging.warning("captcha kick failed in %s: %s", chat_id, error)
    await _delete_message(bot, chat_id, message_id)


def load_pending(bot):
    session = get_session()
    try:
        for row in session.query(PendingCaptcha).all():
            _schedule(bot, row.chat_id, row.user_id, row.expires_at)
    finally:
        session.close()
