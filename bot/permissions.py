"""
الرتب في البوت (من الأعلى للأقل):
  مالك  ← الآيديات في OWNER_IDS
  مشرف  ← اللي المالك ضافه من لوحة الخاص (جدول Admin)، تحكم كامل في كل الجروبات
  مميز  ← بيتحدد لكل جروب لوحده، مستثنى من الأقفال والفلاتر بس (مفيش صلاحيات إدارة)
  عضو   ← أي حد تاني

أدمن تليجرام العادي مش مشرف في البوت، لكن بنستثنيه من الأقفال عشان ماتتحذفش رسايله.
"""
import time
from database import get_session, Admin, GroupVip

_TG_ADMINS_TTL = 300  # ثانية
_tg_admins_cache: dict[int, tuple[float, set[int]]] = {}


def is_bot_admin_id(user_id: int) -> bool:
    """مالك أو مشرف مضاف - الأساس الحقيقي لصلاحية التحكم في البوت."""
    from bot.bot import is_owner
    if is_owner(user_id):
        return True
    session = get_session()
    try:
        return session.query(Admin).filter_by(user_id=user_id).first() is not None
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
    if is_bot_admin_id(user_id):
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
    if is_bot_admin_id(user_id) or is_vip(chat_id, user_id):
        return True
    admins = await _telegram_admin_ids(bot, chat_id)
    return admins is None or user_id in admins
