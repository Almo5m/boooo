"""تفعيل وتعطيل ميزات البوت لكل جروب."""
from database import get_session, GroupFeature, GroupSettings
from bot.text_utils import normalize_arabic

# المفتاح ← (الاسم العربي، شغالة افتراضيًا؟)
FEATURES: dict[str, tuple[str, bool]] = {
    "message_guard": ("الحماية التلقائية", True),
    "ai_auto": ("التفاعل التلقائي", False),
    "welcome": ("الترحيب", True),
    "captcha": ("التحقق", False),
    "replies": ("الردود", True),
    "warnings": ("التحذير", True),
    "ai": ("الذكاء", True),
    "voice": ("الفويسات", True),
    "study": ("الجلسات", True),
}
_NAME_TO_KEY = {normalize_arabic(name): key for key, (name, _) in FEATURES.items()}


def find_feature(name: str) -> str | None:
    return _NAME_TO_KEY.get(normalize_arabic(name))


def is_enabled(chat_id: int, key: str) -> bool:
    session = get_session()
    try:
        if key == "welcome":
            settings = session.query(GroupSettings).filter_by(chat_id=chat_id).first()
            return settings.welcome_enabled if settings else True
        row = session.query(GroupFeature).filter_by(chat_id=chat_id, name=key).first()
        return row.enabled if row else FEATURES[key][1]
    finally:
        session.close()


def set_enabled(chat_id: int, key: str, enabled: bool) -> None:
    session = get_session()
    try:
        if key == "welcome":
            settings = session.query(GroupSettings).filter_by(chat_id=chat_id).first()
            if not settings:
                settings = GroupSettings(chat_id=chat_id)
                session.add(settings)
            settings.welcome_enabled = enabled
        else:
            row = session.query(GroupFeature).filter_by(chat_id=chat_id, name=key).first()
            if not row:
                row = GroupFeature(chat_id=chat_id, name=key)
                session.add(row)
            row.enabled = enabled
        session.commit()
    finally:
        session.close()
