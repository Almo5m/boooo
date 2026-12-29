"""شاشات لوحة الخاص الخاصة بكل جروب: الأقفال، المميزين، الردود التلقائية."""
import html
import secrets
import time

from aiogram import Router, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message

from database import log_action, get_session, ActivityLog
from bot import auto_replies, features, locks
from bot.handlers.dm_common import PENDING, kb, admin_only, user_from_input, pending_allowed
from bot.permissions import is_bot_admin_id, add_vip, remove_vip, list_vips

router = Router()

_ACTIONS = {"add_vip", "add_auto_reply"}
_lock_confirmations: dict[int, tuple[int, str, str, float]] = {}


async def _edit(callback: CallbackQuery, text: str, rows: list):
    try:
        await callback.message.edit_text(text, reply_markup=kb(rows))
    except TelegramBadRequest as error:
        # ضغطتين ورا بعض على نفس الزرار
        if "message is not modified" not in str(error):
            raise


def _back(chat_id: int) -> list:
    return [("« رجوع", f"m:group_settings:{chat_id}")]


# ---------------- الأقفال ----------------

async def render_locks(callback: CallbackQuery, chat_id: int):
    _lock_confirmations.pop(callback.from_user.id, None)
    active = locks.get_chat_locks(chat_id)
    suspended = locks.suspended_broad_locks(chat_id)
    protection = features.is_enabled(chat_id, "message_guard")
    buttons = [
        (f"{'🔒' if key in active else '🔓'} {name}", f"m:lock_t:{key}:{chat_id}")
        for key, name in locks.LOCKS.items()
    ]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.insert(0, [("⏸ إيقاف الحماية التلقائية" if protection else "▶️ استئناف الحماية التلقائية",
                     f"m:guard_set:{0 if protection else 1}:{chat_id}")])
    rows.append([("📋 سجل الحذف التلقائي", f"m:guard_log:{chat_id}")])
    rows.append(_back(chat_id))
    text = "🔒 <b>الأقفال</b>\n" + ("الحماية التلقائية شغالة." if protection else "⚠️ الحماية التلقائية متوقفة، الأقفال محفوظة.")
    if suspended:
        text += "\n⚠️ أقفال قديمة متوقفة لحين تأكيدها: " + "، ".join(locks.LOCKS[k] for k in sorted(suspended))
    await _edit(callback, text, rows)


@router.callback_query(F.data.startswith("m:locks:"))
@admin_only("groups")
async def cb_locks(callback: CallbackQuery):
    await render_locks(callback, int(callback.data.split(":")[2]))
    await callback.answer()


@router.callback_query(F.data.startswith("m:lock_t:"))
@admin_only("groups")
async def cb_lock_toggle(callback: CallbackQuery):
    _, _, key, raw_chat_id = callback.data.split(":")
    chat_id = int(raw_chat_id)
    if key not in locks.LOCKS:
        await callback.answer("قفل غير معروف.", show_alert=True)
        return
    locking = not locks.is_locked(chat_id, key)
    if locking and key in locks.BROAD_LOCKS:
        nonce = secrets.token_hex(4)
        _lock_confirmations[callback.from_user.id] = (chat_id, key, nonce, time.monotonic() + 120)
        await _edit(callback,
                    f"⚠️ <b>تأكيد قفل {locks.LOCKS[key]}</b>\nده ممكن يمسح كل رسائل الطلاب{' النصية' if key == 'chat' else ''}.",
                    [[("تأكيد القفل", f"m:lock_confirm:{key}:{chat_id}:{nonce}")],
                     [("إلغاء", f"m:locks:{chat_id}")]])
        await callback.answer()
        return
    locks.set_lock(chat_id, key, locking)
    log_action(chat_id, callback.from_user.id, callback.from_user.full_name,
               "lock" if locking else "unlock", details=locks.LOCKS[key])
    await render_locks(callback, chat_id)
    await callback.answer()


@router.callback_query(F.data.startswith("m:lock_confirm:"))
@admin_only("groups")
async def cb_lock_confirmation(callback: CallbackQuery):
    _, _, key, raw_chat_id, nonce = callback.data.split(":")
    chat_id = int(raw_chat_id)
    pending = _lock_confirmations.get(callback.from_user.id)
    if not pending or pending[:3] != (chat_id, key, nonce) or pending[3] < time.monotonic() or key not in locks.BROAD_LOCKS:
        await callback.answer("التأكيد انتهى. افتح شاشة الأقفال من جديد.", show_alert=True)
        return
    _lock_confirmations.pop(callback.from_user.id, None)
    locks.set_lock(chat_id, key, True, confirmed=True)
    log_action(chat_id, callback.from_user.id, callback.from_user.full_name, "lock", details=locks.LOCKS[key])
    await render_locks(callback, chat_id)
    await callback.answer("تم تفعيل القفل")


@router.callback_query(F.data.startswith("m:guard_set:"))
@admin_only("groups")
async def cb_guard_set(callback: CallbackQuery):
    _, _, value, raw_chat_id = callback.data.split(":")
    if value not in {"0", "1"}:
        await callback.answer("إعداد غير معروف.", show_alert=True)
        return
    chat_id, enabled = int(raw_chat_id), value == "1"
    features.set_enabled(chat_id, "message_guard", enabled)
    log_action(chat_id, callback.from_user.id, callback.from_user.full_name,
               "feature_on" if enabled else "feature_off", details=features.FEATURES["message_guard"][0])
    await render_locks(callback, chat_id)
    await callback.answer("الحماية شغالة" if enabled else "تم إيقاف الحماية التلقائية")


@router.callback_query(F.data.startswith("m:guard_log:"))
@admin_only("groups")
async def cb_guard_log(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    session = get_session()
    try:
        items = (session.query(ActivityLog).filter_by(chat_id=chat_id, action="auto_delete")
                 .order_by(ActivityLog.id.desc()).limit(12).all())
        lines = ["🛡 <b>آخر عمليات الحذف التلقائي في الجروب</b>"]
        for item in items:
            when = item.created_at.strftime("%d/%m %H:%M") if item.created_at else ""
            lines.append(f"• {when} UTC — {html.escape(item.target_name or str(item.target_id))} — {html.escape(item.details or '')}")
        if not items:
            lines.append("لا توجد عمليات حذف مسجلة بعد التحديث.")
    finally:
        session.close()
    await _edit(callback, "\n".join(lines), [[("« رجوع للأقفال", f"m:locks:{chat_id}")]])
    await callback.answer()


# ---------------- الميزات ----------------

async def render_features(callback: CallbackQuery, chat_id: int):
    rows = [
        [(f"{'✅' if features.is_enabled(chat_id, key) else '⬜'} {name}", f"m:feat_t:{key}:{chat_id}")]
        for key, (name, _) in features.FEATURES.items()
    ]
    rows.append(_back(chat_id))
    await _edit(callback, "🧩 <b>الميزات</b>", rows)


@router.callback_query(F.data.startswith("m:features:"))
@admin_only("groups")
async def cb_features(callback: CallbackQuery):
    await render_features(callback, int(callback.data.split(":")[2]))
    await callback.answer()


@router.callback_query(F.data.startswith("m:feat_t:"))
@admin_only("groups")
async def cb_feature_toggle(callback: CallbackQuery):
    _, _, key, raw_chat_id = callback.data.split(":")
    chat_id = int(raw_chat_id)
    if key not in features.FEATURES:
        await callback.answer("ميزة غير معروفة.", show_alert=True)
        return
    enabled = not features.is_enabled(chat_id, key)
    features.set_enabled(chat_id, key, enabled)
    log_action(chat_id, callback.from_user.id, callback.from_user.full_name,
               "feature_on" if enabled else "feature_off", details=features.FEATURES[key][0])
    await render_features(callback, chat_id)
    await callback.answer()


# ---------------- المميزين ----------------

async def render_vips(callback: CallbackQuery, chat_id: int):
    vips = list_vips(chat_id)
    rows = [[("➕ إضافة مميز", f"m:vip_add:{chat_id}")]]
    rows += [[(f"🗑 {v.name or v.user_id}", f"m:vip_del:{chat_id}:{v.user_id}")] for v in vips]
    rows.append(_back(chat_id))
    text = "⭐ <b>المميزين</b> (مستثنيين من الأقفال والفلاتر)"
    await _edit(callback, text if vips else text + "\n\nمفيش حد لسه.", rows)


@router.callback_query(F.data.startswith("m:vips:"))
@admin_only("groups")
async def cb_vips(callback: CallbackQuery):
    await render_vips(callback, int(callback.data.split(":")[2]))
    await callback.answer()


@router.callback_query(F.data.startswith("m:vip_add:"))
@admin_only("groups")
async def cb_vip_add(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    PENDING[callback.from_user.id] = {"action": "add_vip", "chat_id": chat_id}
    await _edit(callback, "حوّلي رسالة من العضو، أو ابعت الآيدي بتاعه:", [[("« إلغاء", f"m:vips:{chat_id}")]])
    await callback.answer()


@router.callback_query(F.data.startswith("m:vip_del:"))
@admin_only("groups")
async def cb_vip_del(callback: CallbackQuery):
    _, _, chat_id, user_id = callback.data.split(":")
    if remove_vip(int(chat_id), int(user_id)):
        log_action(int(chat_id), callback.from_user.id, callback.from_user.full_name, "vip_del", int(user_id))
    await render_vips(callback, int(chat_id))
    await callback.answer("تم الحذف ✅")


# ---------------- الردود التلقائية ----------------

async def render_replies(callback: CallbackQuery, chat_id: int):
    items = auto_replies.list_replies(chat_id)
    rows = [[("➕ إضافة رد", f"m:reply_add:{chat_id}")]]
    rows += [[(f"🗑 {r.trigger}", f"m:reply_del:{r.id}:{chat_id}")] for r in items]
    rows.append(_back(chat_id))
    text = "💬 <b>الردود التلقائية</b>"
    await _edit(callback, text if items else text + "\n\nمفيش ردود لسه.", rows)


@router.callback_query(F.data.startswith("m:replies:"))
@admin_only("groups")
async def cb_replies(callback: CallbackQuery):
    await render_replies(callback, int(callback.data.split(":")[2]))
    await callback.answer()


@router.callback_query(F.data.startswith("m:reply_add:"))
@admin_only("groups")
async def cb_reply_add(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    PENDING[callback.from_user.id] = {"action": "add_auto_reply", "chat_id": chat_id}
    await _edit(callback, "اكتب بالشكل ده:\nالكلمة | الرد", [[("« إلغاء", f"m:replies:{chat_id}")]])
    await callback.answer()


@router.callback_query(F.data.startswith("m:reply_del:"))
@admin_only("groups")
async def cb_reply_del(callback: CallbackQuery):
    _, _, reply_id, chat_id = callback.data.split(":")
    if auto_replies.remove_reply_by_id(int(chat_id), int(reply_id)):
        log_action(int(chat_id), callback.from_user.id, callback.from_user.full_name,
                   "reply_del", details="من لوحة الخاص")
    await render_replies(callback, int(chat_id))
    await callback.answer("تم الحذف ✅")


# ---------------- استقبال النص ----------------

def has_feature_input(message: Message) -> bool:
    if message.chat.type != "private" or (message.text or "").startswith("/"):
        return False
    pending = PENDING.get(message.from_user.id)
    return bool(pending) and pending["action"] in _ACTIONS 


@router.message(has_feature_input)
async def handle_feature_input(message: Message):
    actor = message.from_user
    pending = PENDING[actor.id]
    if not pending_allowed(actor.id, pending):
        PENDING.pop(actor.id, None)
        await message.answer("العملية اتلغت لأن الصلاحية مش متاحة.")
        return
    chat_id = pending["chat_id"]

    if pending["action"] == "add_vip":
        user_id, name = user_from_input(message)
        if not user_id:
            await message.answer("محتاج رسالة محوّلة من الشخص (وحسابه مش مخفي) أو آيدي رقمي.")
            return
        if add_vip(chat_id, user_id, name):
            log_action(chat_id, actor.id, actor.full_name, "vip_add", user_id, name)
        done = f"⭐ {html.escape(name or str(user_id))} بقى مميز."
        back = f"m:vips:{chat_id}"
    else:
        trigger, separator, reply = (message.text or "").partition("|")
        error = auto_replies.add_reply(chat_id, trigger, reply) if separator else "اكتب بالشكل: الكلمة | الرد"
        if error:
            await message.answer(error)
            return
        log_action(chat_id, actor.id, actor.full_name, "reply_add", details=trigger.strip())
        done, back = "✅ تم حفظ الرد.", f"m:replies:{chat_id}"

    PENDING.pop(actor.id, None)
    await message.answer(done, reply_markup=kb([[("« رجوع", back)]]))
