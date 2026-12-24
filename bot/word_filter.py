"""الكلمات الممنوعة."""
from database import get_session, FilterWord


def find_banned_word(chat_id: int, text: str) -> FilterWord | None:
    if not text:
        return None
    lowered = text.lower()
    session = get_session()
    try:
        words = session.query(FilterWord).filter_by(chat_id=chat_id).all()
        return next((w for w in words if w.trigger in lowered), None)
    finally:
        session.close()
