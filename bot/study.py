"""جلسات المذاكرة: مؤقت برسالة واحدة بتتحدث، وبعده راحة، وتسجيل دقايق كل مشترك."""
import datetime
import html
import logging
import math

from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, User
from sqlalchemy import func

from database import get_session, StudySession, StudyMember, StudyLog
from bot.points import award_points
from scheduler import scheduler

DEFAULT_MINUTES = 25
MIN_MINUTES, MAX_MINUTES = 5, 120
BREAK_MINUTES = 5
MINUTES_PER_POINT = 5
MAX_MENTIONS = 50
JOIN_CALLBACK = "study:join"

_JOIN_KEYBOARD = InlineKeyboardMarkup(inline_keyboard=[
    [InlineKeyboardButton(text="🙋 أنا معاكم", callback_data=JOIN_CALLBACK)]
])


def _now() -> datetime.datetime:
    return datetime.datetime.utcnow()


def _job_id(chat_id: int) -> str:
    return f"study_{chat_id}"


def get_active(chat_id: int) -> StudySession | None:
    session = get_session()
    try:
        return session.query(StudySession).filter_by(chat_id=chat_id).first()
    finally:
        session.close()


def minutes_left(active: StudySession) -> int:
    return max(0, math.ceil((active.ends_at - _now()).total_seconds() / 60))


def _status_text(chat_id: int, left: int) -> str:
    session = get_session()
    try:
        count = session.query(StudyMember).filter_by(chat_id=chat_id).count()
    finally:
        session.close()
    return f"📚 <b>جلسة مذاكرة شغالة</b>\n⏳ باقي: {left} دقيقة\n👥 المشتركين: {count}"


def _schedule(bot, chat_id: int, **kwargs):
    scheduler.add_job(
        tick, "interval", seconds=60, args=[bot, chat_id], id=_job_id(chat_id),
        replace_existing=True, misfire_grace_time=None, **kwargs,
    )


def _stop_job(chat_id: int):
    if scheduler.get_job(_job_id(chat_id)):
        scheduler.remove_job(_job_id(chat_id))


async def start(bot, chat_id: int, user: User, minutes: int) -> bool:
    """بترجع False لو فيه جلسة شغالة بالفعل."""
    active = get_active(chat_id)
    if active and active.phase == "study":
        return False
    _clear(chat_id)

    started = _now()
    session = get_session()
    try:
        session.add(StudySession(
            chat_id=chat_id, starter_id=user.id, ends_at=started + datetime.timedelta(minutes=minutes),
        ))
        session.add(StudyMember(chat_id=chat_id, user_id=user.id, name=user.full_name, joined_at=started))
        session.commit()
    finally:
        session.close()

    try:
        sent = await bot.send_message(chat_id, _status_text(chat_id, minutes), reply_markup=_JOIN_KEYBOARD)
    except TelegramAPIError:
        _clear(chat_id)  # من غير كده الجلسة بتفضل معلقة
        raise
    session = get_session()
    try:
        session.query(StudySession).filter_by(chat_id=chat_id).update({"message_id": sent.message_id})
        session.commit()
    finally:
        session.close()
    _schedule(bot, chat_id)
    return True


def join(chat_id: int, user: User) -> str:
    """بترجع الرسالة اللي تظهر لصاحب الضغطة."""
    active = get_active(chat_id)
    if not active or active.phase != "study":
        return "الجلسة خلصت. ابدأ واحدة جديدة بـ: جلسة"
    session = get_session()
    try:
        if session.query(StudyMember).filter_by(chat_id=chat_id, user_id=user.id).first():
            return "إنت مشترك بالفعل 👍"
        session.add(StudyMember(chat_id=chat_id, user_id=user.id, name=user.full_name))
        session.commit()
    finally:
        session.close()
    return "تمام، انضميت. ركّز بقى 💪"


def _clear(chat_id: int):
    _stop_job(chat_id)
    session = get_session()
    try:
        session.query(StudySession).filter_by(chat_id=chat_id).delete()
        session.query(StudyMember).filter_by(chat_id=chat_id).delete()
        session.commit()
    finally:
        session.close()


def _record(chat_id: int, ends_at: datetime.datetime) -> list[tuple[int, str, int]]:
    """بتسجل دقايق المشتركين وتفضّي قايمتهم. بترجع (الآيدي، الاسم، الدقايق)."""
    end = min(_now(), ends_at)
    session = get_session()
    try:
        results = []
        for member in session.query(StudyMember).filter_by(chat_id=chat_id).all():
            minutes = max(0, int((end - member.joined_at).total_seconds() // 60))
            results.append((member.user_id, member.name, minutes))
            if minutes:
                session.add(StudyLog(chat_id=chat_id, user_id=member.user_id, name=member.name, minutes=minutes))
            session.delete(member)
        session.commit()
    finally:
        session.close()
    for user_id, name, minutes in results:
        if minutes >= MINUTES_PER_POINT:
            award_points(chat_id, user_id, name, minutes // MINUTES_PER_POINT, correct=False)
    return results


async def finish(bot, chat_id: int):
    """إنهاء فترة المذاكرة (بالوقت أو بأمر) وبدء الراحة."""
    active = get_active(chat_id)
    if not active or active.phase != "study":
        return
    results = _record(chat_id, active.ends_at)

    session = get_session()
    try:
        session.query(StudySession).filter_by(chat_id=chat_id).update(
            {"phase": "break", "ends_at": _now() + datetime.timedelta(minutes=BREAK_MINUTES)}
        )
        session.commit()
    finally:
        session.close()
    _schedule(bot, chat_id)

    lines = [
        f"• <a href=\"tg://user?id={user_id}\">{html.escape(name)}</a>: {minutes} دقيقة"
        for user_id, name, minutes in results[:MAX_MENTIONS]
    ]
    await bot.send_message(
        chat_id, "⏰ <b>الجلسة خلصت، عاش!</b>\n" + "\n".join(lines) + f"\n\nراحة {BREAK_MINUTES} دقايق ☕"
    )


async def tick(bot, chat_id: int):
    active = get_active(chat_id)
    if not active:
        _stop_job(chat_id)
        return
    over = _now() >= active.ends_at
    try:
        if active.phase == "break":
            if over:
                _clear(chat_id)
                await bot.send_message(chat_id, "🔔 الراحة خلصت. اكتب \"جلسة\" لو هنكمل.")
        elif over:
            await finish(bot, chat_id)
        else:
            await bot.edit_message_text(
                _status_text(chat_id, minutes_left(active)),
                chat_id=chat_id, message_id=active.message_id, reply_markup=_JOIN_KEYBOARD,
            )
    except TelegramAPIError as error:
        logging.warning("study tick failed in %s: %s", chat_id, error)


def weekly_ranking(chat_id: int, limit: int = 10) -> list[tuple[str, int]]:
    since = _now() - datetime.timedelta(days=7)
    session = get_session()
    try:
        total = func.sum(StudyLog.minutes)
        rows = (
            session.query(func.max(StudyLog.name), total)
            .filter(StudyLog.chat_id == chat_id, StudyLog.created_at >= since)
            .group_by(StudyLog.user_id).order_by(total.desc()).limit(limit).all()
        )
        return [(name, int(minutes)) for name, minutes in rows]
    finally:
        session.close()


def load_sessions(bot):
    session = get_session()
    try:
        chat_ids = [row.chat_id for row in session.query(StudySession).all()]
    finally:
        session.close()
    for chat_id in chat_ids:
        _schedule(bot, chat_id, next_run_time=datetime.datetime.now(datetime.timezone.utc))
