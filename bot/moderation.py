"""
عمليات الإدارة (حظر/كتم/تقييد/مسح) في مكان واحد، عشان أوامر الجروب ولوحة الخاص يستخدموا
نفس الكود ونفس التسجيل في سجل النشاط.

الصلاحيات: ChatPermissions في aiogram 3.13 مفيهاش can_send_media_messages القديم، ولازم كل
صلاحية تتحدد صراحة، وإلا تليجرام بيعتبر الناقصة "ممنوعة" وفك الكتم مابيرجّعش الصور والفويسات.
"""
import re
import datetime
from aiogram.types import ChatPermissions
from database import get_session, ActivityLog, log_action

_ALL_FIELDS = (
    "can_send_messages", "can_send_audios", "can_send_documents", "can_send_photos",
    "can_send_videos", "can_send_video_notes", "can_send_voice_notes", "can_send_polls",
    "can_send_other_messages", "can_add_web_page_previews",
)


def _perms(value: bool, **overrides) -> ChatPermissions:
    data = {field: value for field in _ALL_FIELDS}
    data.update(overrides)
    return ChatPermissions(**data)


NO_PERMS = _perms(False)                                   # كتم كامل
MEDIA_RESTRICTED = _perms(False, can_send_messages=True)   # تقييد: نص بس، من غير ميديا
FULL_PERMS = _perms(True)


async def restore_permissions(bot, chat_id: int, user_id: int) -> None:
    """بيرجّع العضو لصلاحيات الجروب الافتراضية (مش لـ"كل حاجة مسموحة")."""
    perms = FULL_PERMS
    try:
        chat = await bot.get_chat(chat_id)
        if getattr(chat, "permissions", None):
            perms = chat.permissions
    except Exception:
        pass
    await bot.restrict_chat_member(chat_id, user_id, perms)


async def ban_user(bot, chat_id, actor, target_id, target_name, details=""):
    await bot.ban_chat_member(chat_id, target_id)
    log_action(chat_id, actor.id, actor.full_name, "ban", target_id, target_name, details=details)


async def unban_user(bot, chat_id, actor, target_id, target_name):
    await bot.unban_chat_member(chat_id, target_id, only_if_banned=True)
    log_action(chat_id, actor.id, actor.full_name, "unban", target_id, target_name)


async def kick_user(bot, chat_id, actor, target_id, target_name):
    await bot.ban_chat_member(chat_id, target_id)
    await bot.unban_chat_member(chat_id, target_id, only_if_banned=True)
    log_action(chat_id, actor.id, actor.full_name, "kick", target_id, target_name)


async def mute_user(bot, chat_id, actor, target_id, target_name, minutes: int | None = None, details_suffix=""):
    until = datetime.datetime.now() + datetime.timedelta(minutes=minutes) if minutes else None
    await bot.restrict_chat_member(chat_id, target_id, NO_PERMS, until_date=until)
    details = (f" لمدة {minutes} دقيقة" if minutes else "") + details_suffix
    log_action(chat_id, actor.id, actor.full_name, "mute", target_id, target_name, details=details)


async def unmute_user(bot, chat_id, actor, target_id, target_name):
    await restore_permissions(bot, chat_id, target_id)
    log_action(chat_id, actor.id, actor.full_name, "unmute", target_id, target_name)


async def restrict_user(bot, chat_id, actor, target_id, target_name):
    await bot.restrict_chat_member(chat_id, target_id, MEDIA_RESTRICTED)
    log_action(chat_id, actor.id, actor.full_name, "restrict", target_id, target_name)


async def lift_restrictions(bot, chat_id, actor, target_id, target_name):
    """يشيل الحظر والكتم والتقييد مرة واحدة."""
    await bot.unban_chat_member(chat_id, target_id, only_if_banned=True)
    await restore_permissions(bot, chat_id, target_id)
    log_action(chat_id, actor.id, actor.full_name, "lift", target_id, target_name)


async def delete_recent(bot, chat_id: int, last_message_id: int, count: int) -> int:
    """بيمسح آخر count رسالة (بما فيهم رسالة الأمر). تليجرام بيتجاهل الأرقام اللي مالقاهاش."""
    count = max(1, min(count, 99))
    ids = list(range(max(1, last_message_id - count), last_message_id + 1))
    await bot.delete_messages(chat_id, ids)
    return len(ids)


# ---------------- قوائم المعاقَبين (مستخرجة من سجل النشاط) ----------------

_MINUTES_RE = re.compile(r"لمدة (\d+) دقيقة")


def active_punishments(chat_id: int) -> dict[str, dict[int, str]]:
    """
    بتحسب مين محظور/مكتوم/مقيّد دلوقتي من آخر عملية على كل شخص في سجل النشاط.
    (تليجرام مابيدّيش البوت قائمة المحظورين، فبنعتمد على اللي البوت نفسه عمله.)
    الكتم المؤقت اللي وقته خلص مابيظهرش.
    """
    session = get_session()
    try:
        rows = (
            session.query(ActivityLog)
            .filter(
                ActivityLog.chat_id == chat_id,
                ActivityLog.target_id.isnot(None),
                ActivityLog.action.in_(["ban", "unban", "mute", "unmute", "restrict", "lift"]),
            )
            .order_by(ActivityLog.id)
            .all()
        )
    finally:
        session.close()

    banned: dict[int, str] = {}
    muted: dict[int, tuple[str, datetime.datetime | None]] = {}
    restricted: dict[int, str] = {}
    for r in rows:
        tid, name = r.target_id, r.target_name or str(r.target_id)
        if r.action == "ban":
            banned[tid] = name
        elif r.action == "unban":
            banned.pop(tid, None)
        elif r.action == "mute":
            m = _MINUTES_RE.search(r.details or "")
            expires = r.created_at + datetime.timedelta(minutes=int(m.group(1))) if m else None
            muted[tid] = (name, expires)
            restricted.pop(tid, None)
        elif r.action == "restrict":
            restricted[tid] = name
            muted.pop(tid, None)
        elif r.action in ("unmute", "lift"):
            muted.pop(tid, None)
            restricted.pop(tid, None)
            if r.action == "lift":
                banned.pop(tid, None)

    now = datetime.datetime.utcnow()
    return {
        "banned": banned,
        "muted": {tid: name for tid, (name, exp) in muted.items() if exp is None or exp > now},
        "restricted": restricted,
    }
