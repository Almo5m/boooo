"""
نظام الأقفال: كل قفل ليه مفتاح إنجليزي داخلي واسم عربي بيظهر للمستخدم.

التخزين:
  - الأقفال القديمة (الروابط، التوجيه، الملصقات) لسه في أعمدة GroupSettings عشان التوافق.
  - باقي الأقفال في جدول GroupLock (صف لكل قفل مفعّل).
  الدوال هنا (get_chat_locks / set_lock) بتخبي الفرق ده عن باقي الكود.
"""
import re
import time
from collections import deque
from database import get_session, GroupSettings, GroupLock

# المفتاح ← الاسم العربي (الترتيب هو ترتيب العرض في القوائم)
LOCKS: dict[str, str] = {
    "links": "الروابط",
    "usernames": "اليوزرات",
    "hashtags": "الهشتاق",
    "forward": "التوجيه",
    "photos": "الصور",
    "video": "الفيديو",
    "voice": "الفويسات",
    "audio": "الصوت",
    "documents": "الملفات",
    "gifs": "المتحركات",
    "stickers": "الملصقات",
    "contacts": "الجهات",
    "inline": "الانلاين",
    "channels": "القنوات",
    "persian": "الفارسية",
    "long_text": "الكلام الكثير",
    "flood": "التكرار",
    "edit": "التعديل",
    "bots": "البوتات",
    "chat": "الدردشه",
    "all": "الكل",
}

# أسماء بديلة بيكتبها الناس
_ALIASES = {
    "الاستيكرات": "stickers", "الاستيكر": "stickers", "الستيكرات": "stickers",
    "الدردشة": "chat", "الشات": "chat", "الكلام": "chat",
    "الفيديوهات": "video", "الفيديوات": "video",
    "الفويس": "voice", "الفويسات": "voice", "الصوتيات": "audio",
    "الصورة": "photos", "صور": "photos", "الصور": "photos",
    "الجيفات": "gifs", "المتحركه": "gifs", "الجيف": "gifs",
    "الروابط": "links", "الرابط": "links", "اللينكات": "links",
    "اليوزر": "usernames", "المعرفات": "usernames",
    "الهاشتاج": "hashtags", "الهاشتاق": "hashtags",
    "الفلود": "flood", "السبام": "flood",
    "الطويل": "long_text", "الرسائل الطويلة": "long_text",
    "الفارسيه": "persian", "الكل": "all", "كل شيء": "all",
}

# الأقفال القديمة اللي لسه في GroupSettings
_LEGACY_COLUMNS = {"links": "lock_links", "forward": "lock_forward", "stickers": "lock_stickers"}

# الأقفال الشاملة القديمة غير مؤكدة. نحتفظ بها في قاعدة البيانات لكن لا ننفذها
# إلا بعد اختيار صريح جديد من مشرف، باستخدام مفتاح تخزين مختلف.
BROAD_LOCKS = frozenset({"all", "chat"})
_CONFIRMED_STORAGE = {key: f"confirmed_{key}" for key in BROAD_LOCKS}
_STORAGE_TO_KEY = {stored: key for key, stored in _CONFIRMED_STORAGE.items()}

LONG_TEXT_LIMIT = 500
FLOOD_MAX_MESSAGES = 6      # رسائل
FLOOD_WINDOW = 8            # ثواني
REPEAT_MAX = 3              # نفس النص كام مرة
REPEAT_WINDOW = 30          # ثواني


def _norm(text: str) -> str:
    text = text.strip().replace("ة", "ه").replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    return re.sub(r"\s+", " ", text)


_NAME_TO_KEY: dict[str, str] = {}
for _key, _name in LOCKS.items():
    _NAME_TO_KEY[_norm(_name)] = _key
for _alias, _key in _ALIASES.items():
    _NAME_TO_KEY[_norm(_alias)] = _key


def find_lock_key(arabic_name: str) -> str | None:
    """بترجع مفتاح القفل من الاسم العربي (بتتساهل مع ال التعريف والتاء المربوطة)."""
    n = _norm(arabic_name)
    if n in _NAME_TO_KEY:
        return _NAME_TO_KEY[n]
    if n.startswith("ال") and n[2:] in _NAME_TO_KEY:
        return _NAME_TO_KEY[n[2:]]
    return _NAME_TO_KEY.get("ال" + n)


# ---------------- التخزين (مع كاش قصير عشان ماننادش الداتابيز مع كل رسالة) ----------------

_CACHE_TTL = 10
_cache: dict[int, tuple[float, frozenset]] = {}


def invalidate(chat_id: int) -> None:
    _cache.pop(chat_id, None)


def get_chat_locks(chat_id: int) -> frozenset:
    cached = _cache.get(chat_id)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    session = get_session()
    try:
        active = set()
        gs = session.query(GroupSettings).filter_by(chat_id=chat_id).first()
        if gs:
            for key, column in _LEGACY_COLUMNS.items():
                if getattr(gs, column):
                    active.add(key)
        for row in session.query(GroupLock).filter_by(chat_id=chat_id).all():
            if row.lock_type in _STORAGE_TO_KEY:
                active.add(_STORAGE_TO_KEY[row.lock_type])
            elif row.lock_type in LOCKS and row.lock_type not in BROAD_LOCKS:
                active.add(row.lock_type)
    finally:
        session.close()
    result = frozenset(active)
    _cache[chat_id] = (time.monotonic() + _CACHE_TTL, result)
    return result


def is_locked(chat_id: int, key: str) -> bool:
    return key in get_chat_locks(chat_id)


def suspended_broad_locks(chat_id: int) -> set[str]:
    session = get_session()
    try:
        rows = session.query(GroupLock).filter_by(chat_id=chat_id).all()
        stored = {row.lock_type for row in rows}
        return {key for key in BROAD_LOCKS if key in stored and _CONFIRMED_STORAGE[key] not in stored}
    finally:
        session.close()


def set_lock(chat_id: int, key: str, value: bool, *, confirmed: bool = False) -> None:
    if key not in LOCKS:
        raise ValueError(f"قفل غير معروف: {key}")
    if value and key in BROAD_LOCKS and not confirmed:
        raise ValueError("القفل الشامل يحتاج تأكيدًا صريحًا")
    session = get_session()
    try:
        if key in _LEGACY_COLUMNS:
            gs = session.query(GroupSettings).filter_by(chat_id=chat_id).first()
            if not gs:
                gs = GroupSettings(chat_id=chat_id)
                session.add(gs)
            setattr(gs, _LEGACY_COLUMNS[key], value)
        else:
            stored_key = _CONFIRMED_STORAGE.get(key, key)
            session.query(GroupLock).filter(
                GroupLock.chat_id == chat_id, GroupLock.lock_type.in_({key, stored_key})
            ).delete(synchronize_session=False)
            if value:
                session.add(GroupLock(chat_id=chat_id, lock_type=stored_key))
        session.commit()
    finally:
        session.close()
    invalidate(chat_id)


def locks_status_text(chat_id: int) -> str:
    active = get_chat_locks(chat_id)
    lines = ["🔐 <b>حالة الأقفال:</b>\n"]
    for key, name in LOCKS.items():
        lines.append(f"{'🔒' if key in active else '🔓'} {name}")
    suspended = suspended_broad_locks(chat_id)
    if suspended:
        lines.append("\n⚠️ أقفال قديمة غير مؤكدة (لا تنفّذ): " + "، ".join(LOCKS[k] for k in sorted(suspended)))
    return "\n".join(lines)


# ---------------- اكتشاف المخالفات ----------------

_URL_RE = re.compile(r"(https?://|www\.|t\.me/|telegram\.me/)", re.IGNORECASE)
_USERNAME_RE = re.compile(r"@[A-Za-z0-9_]{4,}")
# ي/ك الفارسيتان (ی/ک) ممكن تظهران في كتابة عربية عادية بسبب لوحة المفاتيح.
_PERSIAN_RE = re.compile(r"[\u067E\u0686\u0698\u06AF]")  # پ چ ژ گ

_SERVICE_ATTRS = (
    "new_chat_members", "left_chat_member", "new_chat_title", "new_chat_photo",
    "delete_chat_photo", "group_chat_created", "supergroup_chat_created", "pinned_message",
    "migrate_to_chat_id", "migrate_from_chat_id", "video_chat_started", "video_chat_ended",
    "forum_topic_created", "forum_topic_closed", "forum_topic_reopened",
)


def is_service_message(message) -> bool:
    return any(getattr(message, attr, None) for attr in _SERVICE_ATTRS)


def _text(message) -> str:
    return message.text or message.caption or ""


def _entity_types(message) -> set[str]:
    entities = list(message.entities or []) + list(message.caption_entities or [])
    return {e.type for e in entities}


def _is_channel_post(m) -> bool:
    return bool(m.sender_chat and m.sender_chat.id != m.chat.id)


_PREDICATES = {
    "links": lambda m: bool({"url", "text_link"} & _entity_types(m)) or bool(_URL_RE.search(_text(m))),
    "usernames": lambda m: "mention" in _entity_types(m) or bool(_USERNAME_RE.search(_text(m))),
    "hashtags": lambda m: "hashtag" in _entity_types(m),
    "forward": lambda m: m.forward_origin is not None,
    "photos": lambda m: bool(m.photo),
    "video": lambda m: bool(m.video or m.video_note),
    "voice": lambda m: bool(m.voice),
    "audio": lambda m: bool(m.audio),
    "documents": lambda m: bool(m.document and not m.animation),
    "gifs": lambda m: bool(m.animation),
    "stickers": lambda m: bool(m.sticker),
    "contacts": lambda m: bool(m.contact),
    "inline": lambda m: bool(m.via_bot),
    "channels": _is_channel_post,
    "persian": lambda m: bool(_PERSIAN_RE.search(_text(m))),
    "long_text": lambda m: len(_text(m)) > LONG_TEXT_LIMIT,
    "chat": lambda m: m.text is not None,
    "all": lambda m: True,
}

_flood_times: dict[tuple[int, int], deque] = {}
_flood_texts: dict[tuple[int, int], deque] = {}


def check_flood(chat_id: int, user_id: int, text: str) -> bool:
    """True لو العضو بيبعت رسائل كتير ورا بعض، أو بيكرر نفس النص."""
    now = time.monotonic()
    if len(_flood_times) > 5000:  # حماية الذاكرة
        _flood_times.clear()
        _flood_texts.clear()
    key = (chat_id, user_id)
    times = _flood_times.setdefault(key, deque())
    times.append(now)
    while times and now - times[0] > FLOOD_WINDOW:
        times.popleft()
    if len(times) >= FLOOD_MAX_MESSAGES:
        times.clear()
        return True

    if text.strip():
        texts = _flood_texts.setdefault(key, deque())
        texts.append((now, text.strip()))
        while texts and now - texts[0][0] > REPEAT_WINDOW:
            texts.popleft()
        if sum(1 for _, t in texts if t == text.strip()) >= REPEAT_MAX:
            texts.clear()
            return True
    return False


def violated_lock(message, locks: frozenset, *, check_repetition: bool = True) -> str | None:
    """بترجع مفتاح أول قفل اتخالف في الرسالة دي، أو None لو مفيش مخالفة."""
    if not locks or is_service_message(message):
        return None
    if "all" in locks:
        return "all"
    for key, predicate in _PREDICATES.items():
        if key in locks and key != "all" and predicate(message):
            return key
    if check_repetition and "flood" in locks and message.from_user and check_flood(message.chat.id, message.from_user.id, _text(message)):
        return "flood"
    return None
