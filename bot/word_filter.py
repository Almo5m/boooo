"""الكلمات الممنوعة: مطابقة كلمات كاملة مع حماية من المدخلات الفارغة."""
from database import get_session, FilterWord
from bot.text_utils import normalize_arabic, contains_phrase

MIN_TRIGGER_LENGTH = 2
MAX_TRIGGER_LENGTH = 80


def valid_trigger(text: str) -> bool:
    normalized = normalize_arabic(text)
    return MIN_TRIGGER_LENGTH <= len(normalized) <= MAX_TRIGGER_LENGTH and any(c.isalnum() for c in normalized)


def add_word(chat_id: int, trigger: str, reply: str = "") -> str | None:
    if not valid_trigger(trigger):
        return "الكلمة الممنوعة لازم تكون من ٢ إلى ٨٠ حرفًا، وفيها حروف أو أرقام."
    trigger = normalize_arabic(trigger)
    session = get_session()
    try:
        rows = session.query(FilterWord).filter_by(chat_id=chat_id).all()
        existing = [row for row in rows if normalize_arabic(row.trigger) == trigger]
        if existing:
            existing[0].trigger = trigger
            existing[0].reply = reply.strip()
            for duplicate in existing[1:]:
                session.delete(duplicate)
        else:
            session.add(FilterWord(chat_id=chat_id, trigger=trigger, reply=reply.strip()))
        session.commit()
    finally:
        session.close()
    return None


def remove_word(chat_id: int, trigger: str) -> int:
    trigger = normalize_arabic(trigger)
    session = get_session()
    try:
        rows = session.query(FilterWord).filter_by(chat_id=chat_id).all()
        matching = [row for row in rows if normalize_arabic(row.trigger) == trigger]
        for row in matching:
            session.delete(row)
        session.commit()
        return len(matching)
    finally:
        session.close()


def find_banned_word(chat_id: int, text: str) -> FilterWord | None:
    if not text:
        return None
    session = get_session()
    try:
        words = session.query(FilterWord).filter_by(chat_id=chat_id).order_by(FilterWord.id).all()
        # تتجاهل أيضًا القواعد التالفة أو القصيرة الموجودة في الداتا القديمة.
        words = sorted(words, key=lambda w: -len(normalize_arabic(w.trigger)))
        return next((w for w in words if valid_trigger(w.trigger) and contains_phrase(text, w.trigger)), None)
    finally:
        session.close()
