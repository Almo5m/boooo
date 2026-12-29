"""
الرتب في البوت (من الأعلى للأقل):
  مالك  ← الآيديات في OWNER_IDS
  مشرف  ← اللي المالك ضافه ومنحه صلاحيات من لوحة الخاص، في الجروبات المسجلة
  مميز  ← بيتحدد لكل جروب لوحده، مستثنى من الأقفال والفلاتر بس (مفيش صلاحيات إدارة)
  عضو   ← أي حد تاني

أدمن تليجرام العادي مش مشرف في البوت، لكن بنستثنيه من الأقفال عشان ماتتحذفش رسايله.
"""
import time
import json
from database import get_session, Admin, AdminAccess, GroupVip

_TG_ADMINS_TTL = 300  # ثانية
_tg_admins_cache: dict[int, tuple[float, set[int]]] = {}


def is_bot_admin_id(user_id: int) -> bool:
    """هوية مالك أو مشرف مضاف؛ لا تستخدم وحدها لمنح صلاحية إجراء."""
    from bot.bot import is_owner
    if is_owner(user_id):
        return True
    session = get_session()
    try:
        return session.query(Admin).filter_by(user_id=user_id).first() is not None
    finally:
        session.close()



PERMISSIONS = {
    "groups": "إعدادات الجروبات والحماية",
    "moderation": "إدارة الأعضاء والتحذيرات",
    "education": "المواد والأسئلة والاختبارات",
    "publishing": "الجدولة والإرسال",
    "analytics": "الإحصائيات والمستخدمون والسجل",
}
PRESETS = {
    "full": ("مشرف عام", frozenset(PERMISSIONS)),
    "moderator": ("مشرف جروبات", frozenset({"groups", "moderation"})),
    "teacher": ("مشرف تعليمي", frozenset({"education"})),
    "publisher": ("مسؤول النشر", frozenset({"publishing"})),
    "viewer": ("متابع الإحصائيات", frozenset({"analytics"})),
    "none": ("إيقاف كل الصلاحيات", frozenset()),
}


def get_permissions(user_id: int) -> frozenset[str]:
    from bot.bot import is_owner
    if is_owner(user_id):
        return frozenset(PERMISSIONS) | {"owner"}
    session = get_session()
    try:
        if not session.query(Admin).filter_by(user_id=user_id).first():
            return frozenset()
        row = session.query(AdminAccess).filter_by(user_id=user_id).first()
        if not row:
            # Existing admins keep their normal operational access after upgrade.
            # Access/roles, bot-wide settings and backups are owner-only.
            return frozenset(PERMISSIONS)
        try:
            values = json.loads(row.permissions)
        except (TypeError, ValueError):
            return frozenset()
        return frozenset(value for value in values if isinstance(value, str) and value in PERMISSIONS) if isinstance(values, list) else frozenset()
    finally:
        session.close()


def has_permission(user_id: int, permission: str) -> bool:
    grants = get_permissions(user_id)
    if permission == "panel":
        return bool(grants)
    return permission in grants


def can_access_panel(user_id: int) -> bool:
    return has_permission(user_id, "panel")


def role_label(user_id: int) -> str:
    grants = get_permissions(user_id)
    if "owner" in grants:
        return "المالك"
    for _, (label, values) in PRESETS.items():
        if grants == values:
            return label
    return "صلاحيات مخصصة"


def set_permissions(user_id: int, permissions: set[str] | frozenset[str]) -> bool:
    from bot.bot import is_owner
    if is_owner(user_id) or not set(permissions) <= set(PERMISSIONS):
        return False
    session = get_session()
    try:
        if not session.query(Admin).filter_by(user_id=user_id).first():
            return False
        row = session.query(AdminAccess).filter_by(user_id=user_id).first()
        value = json.dumps(sorted(permissions), ensure_ascii=False)
        if row:
            row.permissions = value
        else:
            session.add(AdminAccess(user_id=user_id, permissions=value))
        session.commit()
        return True
    finally:
        session.close()


def register_admin(user_id: int, name: str = "") -> bool:
    """New staff start with no access until the owner confirms a role."""
    from bot.bot import is_owner
    if is_owner(user_id) or not 0 < user_id <= 2**63 - 1:
        return False
    session = get_session()
    try:
        if session.query(Admin).filter_by(user_id=user_id).first():
            return False
        session.query(AdminAccess).filter_by(user_id=user_id).delete()
        session.add(Admin(user_id=user_id, name=name))
        session.add(AdminAccess(user_id=user_id, permissions="[]"))
        session.commit()
        return True
    finally:
        session.close()


def remove_admin(user_id: int) -> bool:
    from bot.bot import is_owner
    if is_owner(user_id):
        return False
    session = get_session()
    try:
        deleted = session.query(Admin).filter_by(user_id=user_id).delete()
        session.query(AdminAccess).filter_by(user_id=user_id).delete()
        session.commit()
        return bool(deleted)
    finally:
        session.close()

def is_vip(chat_id: int, user_id: int) -> bool:
    session = get_session()
    try:
        return session.query(GroupVip).filter_by(chat_id=chat_id, user_id=user_id).first() is not None
    finally:
        session.close()


def add_vip(chat_id: int, user_id: int, name: str = "") -> bool:
    """بترجع True لو اتضاف دلوقتي، False لو كان مميز أصلًا."""
    session = get_session()
    try:
        if session.query(GroupVip).filter_by(chat_id=chat_id, user_id=user_id).first():
            return False
        session.add(GroupVip(chat_id=chat_id, user_id=user_id, name=name))
        session.commit()
        return True
    finally:
        session.close()


def remove_vip(chat_id: int, user_id: int) -> bool:
    session = get_session()
    try:
        deleted = session.query(GroupVip).filter_by(chat_id=chat_id, user_id=user_id).delete()
        session.commit()
        return deleted > 0
    finally:
        session.close()


def list_vips(chat_id: int) -> list[GroupVip]:
    session = get_session()
    try:
        return session.query(GroupVip).filter_by(chat_id=chat_id).order_by(GroupVip.id).all()
    finally:
        session.close()


def rank_of(chat_id: int, user_id: int) -> str:
    from bot.bot import is_owner
    if is_owner(user_id):
        return "مالك"
    if can_access_panel(user_id):
        return "مشرف"
    if is_vip(chat_id, user_id):
        return "مميز"
    return "عضو"


async def _telegram_admin_ids(bot, chat_id: int) -> set[int] | None:
    cached = _tg_admins_cache.get(chat_id)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    try:
        admins = await bot.get_chat_administrators(chat_id)
        ids = {a.user.id for a in admins}
    except Exception:
        # لو الصلاحيات غير معروفة، لا نفترض إن صاحب الرسالة عضو عادي.
        # لا نُخزن فشل الشبكة كقائمة مشرفين فاضية.
        return None
    _tg_admins_cache[chat_id] = (time.monotonic() + _TG_ADMINS_TTL, ids)
    return ids


async def is_exempt(bot, chat_id: int, user_id: int) -> bool:
    """هل العضو مستثنى من الأقفال والفلاتر؟ (مشرف بوت، مميز، أو أدمن تليجرام)"""
    if can_access_panel(user_id) or is_vip(chat_id, user_id):
        return True
    admins = await _telegram_admin_ids(bot, chat_id)
    return admins is None or user_id in admins
