"""تخزين الردود التلقائية ومطابقتها، مع كاش قصير عشان ماننادش الداتابيز مع كل رسالة."""
import time

from database import get_session, AutoReply
from bot.text_utils import normalize_arabic, contains_phrase

MIN_TRIGGER_LENGTH = 2
MAX_TRIGGER_LENGTH = 50
MAX_REPLY_LENGTH = 1000
MAX_REPLIES_PER_CHAT = 100

_CACHE_TTL = 10
_cache: dict[int, tuple[float, list[tuple[str, str]]]] = {}


def list_replies(chat_id: int) -> list[AutoReply]:
    session = get_session()
    try:
        return session.query(AutoReply).filter_by(chat_id=chat_id).order_by(AutoReply.id).all()
    finally:
        session.close()


def add_reply(chat_id: int, trigger: str, reply: str) -> str | None:
    """بتضيف الرد أو تحدّثه. بترجع رسالة خطأ، أو None لو نجحت."""
    trigger, reply = normalize_arabic(trigger), reply.strip()
    if not MIN_TRIGGER_LENGTH <= len(trigger) <= MAX_TRIGGER_LENGTH:
        return f"الكلمة لازم تكون من {MIN_TRIGGER_LENGTH} لـ {MAX_TRIGGER_LENGTH} حرف."
    if not reply or len(reply) > MAX_REPLY_LENGTH:
        return f"الرد لازم يكون موجود ومايزيدش عن {MAX_REPLY_LENGTH} حرف."

    session = get_session()
    try:
        existing = session.query(AutoReply).filter_by(chat_id=chat_id, trigger=trigger).first()
        if existing:
            existing.reply = reply
        elif session.query(AutoReply).filter_by(chat_id=chat_id).count() >= MAX_REPLIES_PER_CHAT:
            return f"وصلت للحد الأقصى ({MAX_REPLIES_PER_CHAT} رد)."
        else:
            session.add(AutoReply(chat_id=chat_id, trigger=trigger, reply=reply))
        session.commit()
    finally:
        session.close()
    _cache.pop(chat_id, None)
    return None


def _delete(chat_id: int, **criteria) -> int:
    session = get_session()
    try:
        deleted = session.query(AutoReply).filter_by(chat_id=chat_id, **criteria).delete()
        session.commit()
    finally:
        session.close()
    _cache.pop(chat_id, None)
    return deleted


def remove_reply(chat_id: int, trigger: str) -> bool:
    return _delete(chat_id, trigger=normalize_arabic(trigger)) > 0


def remove_reply_by_id(chat_id: int, reply_id: int) -> bool:
    return _delete(chat_id, id=reply_id) > 0


def clear_replies(chat_id: int) -> int:
    return _delete(chat_id)


def find_reply(chat_id: int, text: str) -> str | None:
    cached = _cache.get(chat_id)
    if not cached or cached[0] <= time.monotonic():
        # الأطول الأول عشان "مواعيد الامتحان" تكسب "مواعيد"
        pairs = sorted(((r.trigger, r.reply) for r in list_replies(chat_id)), key=lambda p: -len(p[0]))
        cached = (time.monotonic() + _CACHE_TTL, pairs)
        _cache[chat_id] = cached
    return next((reply for trigger, reply in cached[1] if contains_phrase(text, trigger)), None)
