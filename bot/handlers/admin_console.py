"""Owner-only settings and permission editor."""
import html

from aiogram import Router, F
from aiogram.types import CallbackQuery, Message, BufferedInputFile
from aiogram.exceptions import TelegramBadRequest

from database import Admin, get_session, log_action
from bot import permissions, private_quota, ai_engine
from bot.handlers.dm_common import admin_only, kb, PENDING, pending_allowed

router = Router()


async def _edit(callback, text, rows):
    try:
        await callback.message.edit_text(text, reply_markup=kb(rows))
    except TelegramBadRequest as error:
        if "message is not modified" not in str(error):
            raise


def _admin_name(user_id: int) -> str | None:
    session = get_session()
    try:
        admin = session.query(Admin).filter_by(user_id=user_id).first()
        return (admin.name or str(user_id)) if admin else None
    finally:
        session.close()


async def render_access(callback: CallbackQuery, user_id: int):
    name = _admin_name(user_id)
    if name is None or permissions.has_permission(user_id, "owner"):
        await _edit(callback, "الحساب مش مشرف قابل للتعديل.", [[("« المشرفون", "m:admins")]])
        return
    grants = permissions.get_permissions(user_id)
    rows = [[(f"{'✅' if key in grants else '⬜'} {label}", f"m:perm:{user_id}:{key}:{0 if key in grants else 1}")]
            for key, label in permissions.PERMISSIONS.items()]
    rows += [[(label, f"m:role:{user_id}:{key}")] for key, (label, _) in permissions.PRESETS.items()]
    rows.append([("« المشرفون", "m:admins")])
    await _edit(callback,
        f"🔐 <b>صلاحيات {html.escape(name)}</b>\nالدور الحالي: {html.escape(permissions.role_label(user_id))}\n"
        "اضغط صلاحية لتفعيلها أو إيقافها، أو اختر دورًا جاهزًا. الصلاحيات تسري في كل الجروبات المسجلة. إدارة الصلاحيات وإعدادات البوت للمالك فقط.", rows)


@router.callback_query(F.data.startswith("m:admin_access:"))
@admin_only("owner")
async def cb_admin_access(callback: CallbackQuery):
    await render_access(callback, int(callback.data.split(":")[2]))
    await callback.answer()


def _log(callback, action, *, target_id=None, details=""):
    actor = callback.from_user
    log_action(0, actor.id, actor.full_name, action, target_id=target_id, details=details)


@router.callback_query(F.data.startswith("m:perm:"))
@admin_only("owner")
async def cb_perm(callback: CallbackQuery):
    _, _, raw_id, key, value = callback.data.split(":")
    user_id = int(raw_id)
    if key not in permissions.PERMISSIONS or value not in {"0", "1"}:
        await callback.answer("اختيار غير صالح.", show_alert=True)
        return
    grants = set(permissions.get_permissions(user_id)) & set(permissions.PERMISSIONS)
    if value == "1":
        grants.add(key)
    else:
        grants.discard(key)
    if not permissions.set_permissions(user_id, grants):
        await callback.answer("الحساب غير قابل للتعديل.", show_alert=True)
        return
    _log(callback, "admin_permissions", target_id=user_id, details=f"{key}={value}")
    await render_access(callback, user_id)
    await callback.answer("تم الحفظ")


@router.callback_query(F.data.startswith("m:role:"))
@admin_only("owner")
async def cb_role(callback: CallbackQuery):
    _, _, raw_id, key = callback.data.split(":")
    user_id = int(raw_id)
    preset = permissions.PRESETS.get(key)
    if not preset or not permissions.set_permissions(user_id, preset[1]):
        await callback.answer("الدور غير متاح للحساب.", show_alert=True)
        return
    _log(callback, "admin_permissions", target_id=user_id, details=key)
    await render_access(callback, user_id)
    await callback.answer("تم تغيير الدور")


async def render_private_config(callback):
    config = private_quota.get_settings()
    count, users = private_quota.summary()
    rows = [
        [(f"{'✅' if config.enabled else '⬜'} الأسئلة الحرة", f"m:priv_set:private_enabled:{0 if config.enabled else 1}")],
        [(f"👤 حد الطالب: {config.daily_limit}/يوم", "m:priv_edit:private_daily_limit")],
        [(f"🌐 الحد العام: {config.global_limit}/يوم", "m:priv_edit:private_global_limit")],
        [(f"✍️ طول السؤال: {config.max_chars} حرف", "m:priv_edit:private_max_chars")],
        [(f"{'✅' if config.support_only else '⬜'} التركيز على دعم التطبيق", f"m:priv_set:private_support_only:{0 if config.support_only else 1}")],
        [("❓ إدارة الأسئلة الجاهزة", "m:faq_manage")],
        [("🎓 معاينة واجهة الطالب", "s:home")],
        [("« الرئيسية", "m:main")],
    ]
    text = (
        "🤖 <b>مركز دعم الطلاب والذكاء في الخاص</b>\n\n"
        f"استهلاك النهارده: <b>{count}/{config.global_limit}</b> سؤال حر\n"
        f"حسابات استخدمت الذكاء: {users}\n"
        f"المزود: {html.escape(ai_engine.AI_PROVIDER)} — {'مفتاح مضبوط' if ai_engine.API_KEY else 'لا يوجد مفتاح'}\n"
        "الحصص بتتجدد منتصف الليل بتوقيت القاهرة. الأسئلة الجاهزة مجانية دائمًا. "
        "الحد العام يشمل المالك، والحد الفردي لا يطبق عليه."
    )
    await _edit(callback, text, rows)


@router.callback_query(F.data == "m:private_config")
@admin_only("owner")
async def cb_private_config(callback: CallbackQuery):
    await render_private_config(callback)
    await callback.answer()


@router.callback_query(F.data.startswith("m:priv_set:"))
@admin_only("owner")
async def cb_priv_set(callback: CallbackQuery):
    _, _, key, raw = callback.data.split(":")
    if key not in {"private_enabled", "private_support_only"} or raw not in {"0", "1"} or not private_quota.set_setting(key, int(raw)):
        await callback.answer("إعداد غير صالح.", show_alert=True)
        return
    _log(callback, "bot_setting", details=f"{key}={raw}")
    await render_private_config(callback)
    await callback.answer("تم الحفظ")


@router.callback_query(F.data.startswith("m:priv_edit:"))
@admin_only("owner")
async def cb_priv_edit(callback: CallbackQuery):
    key = callback.data.split(":")[2]
    if key not in {"private_daily_limit", "private_global_limit", "private_max_chars"}:
        await callback.answer("إعداد غير صالح.", show_alert=True)
        return
    low, high = private_quota.RANGES[key]
    PENDING[callback.from_user.id] = {"action": "private_limit", "key": key}
    await _edit(callback, f"اكتب {private_quota.LABELS[key]} الجديد ({low}–{high}):",
                [[("« إلغاء", "m:private_config")]])
    await callback.answer()


def limit_input(message: Message) -> bool:
    return bool(message.chat.type == "private" and message.text and not message.text.startswith("/") and
                PENDING.get(message.from_user.id, {}).get("action") == "private_limit")


@router.message(limit_input)
async def private_limit_input(message: Message):
    actor = message.from_user
    pending = PENDING.get(actor.id)
    if not pending_allowed(actor.id, pending):
        PENDING.pop(actor.id, None)
        await message.answer("الصلاحية مش متاحة.")
        return
    key = pending.get("key")
    raw = message.text.strip()
    if not raw.isdecimal() or len(raw) > 5 or not private_quota.set_setting(key, int(raw)):
        low, high = private_quota.RANGES.get(key, (0, 0))
        await message.answer(f"اكتب رقم صحيح من {low} لحد {high}.")
        return
    PENDING.pop(actor.id, None)
    log_action(0, actor.id, actor.full_name, "bot_setting", details=f"{key}={raw}")
    await message.answer("✅ تم الحفظ.", reply_markup=kb([[("« إعدادات دعم الطلاب", "m:private_config")]]))


# ---------------- Manage student FAQ ----------------

from bot.handlers import student_support


@router.callback_query(F.data == "m:faq_manage")
@admin_only("owner")
async def cb_faq_manage(callback: CallbackQuery):
    rows = [[(label, f"m:faq_cat:{key}")] for key, (label, _) in student_support.CATEGORIES.items()]
    rows.append([("« إعدادات الدعم", "m:private_config")])
    await _edit(callback, "❓ <b>إدارة الأسئلة الجاهزة</b>\nالأسئلة بتظهر للطالب بدون استخدام الذكاء.", rows)
    await callback.answer()


async def render_faq_cat(callback, category):
    if category not in student_support.CATEGORIES:
        await callback.answer("القسم غير معروف.", show_alert=True)
        return
    items = student_support.catalog(category, include_disabled=True)
    rows = [[("➕ إضافة سؤال", f"m:faq_new:{category}")]] + [
        [(f"{'✅' if q.enabled else '⬜'} {q.title}", f"m:faq_item:{q.key}")] for q in items
    ]
    rows.append([("« الأقسام", "m:faq_manage")])
    await _edit(callback, f"<b>{html.escape(student_support.CATEGORIES[category][0])}</b>\nاختار سؤال للتعديل أو الإخفاء.", rows)


@router.callback_query(F.data.startswith("m:faq_cat:"))
@admin_only("owner")
async def cb_faq_cat(callback: CallbackQuery):
    await render_faq_cat(callback, callback.data.split(":")[2])
    await callback.answer()


async def render_faq_item(callback, key):
    question = student_support.find_question(key, include_disabled=True)
    if not question:
        await _edit(callback, "السؤال غير موجود.", [[("« الأقسام", "m:faq_manage")]])
        return
    rows = [
        [("✏️ تعديل السؤال والإجابة", f"m:faq_edit:{key}")],
        [("إخفاء السؤال" if question.enabled else "إظهار السؤال", f"m:faq_toggle:{key}:{0 if question.enabled else 1}")],
    ]
    if key.startswith("c_"):
        rows.append([("🗑 حذف السؤال المضاف", f"m:faq_delete:{key}")])
    rows.append([("« رجوع", f"m:faq_cat:{question.category}")])
    await _edit(callback, f"<b>{html.escape(question.title)}</b>\n\n{html.escape(question.answer)}", rows)


@router.callback_query(F.data.startswith("m:faq_item:"))
@admin_only("owner")
async def cb_faq_item(callback: CallbackQuery):
    await render_faq_item(callback, callback.data.split(":")[2])
    await callback.answer()


@router.callback_query(F.data.startswith("m:faq_toggle:"))
@admin_only("owner")
async def cb_faq_toggle(callback: CallbackQuery):
    _, _, key, value = callback.data.split(":")
    if value not in {"0", "1"} or not student_support.toggle_question(key, value == "1"):
        await callback.answer("السؤال غير متاح.", show_alert=True)
        return
    _log(callback, "faq_edit", details=f"{key}:enabled={value}")
    await render_faq_item(callback, key)
    await callback.answer("تم الحفظ")


@router.callback_query(F.data.startswith("m:faq_delete:"))
@admin_only("owner")
async def cb_faq_delete(callback: CallbackQuery):
    key = callback.data.split(":")[2]
    item = student_support.find_question(key, include_disabled=True)
    if not item or not student_support.remove_custom_question(key):
        await callback.answer("يمكن إخفاء الأسئلة الأساسية فقط.", show_alert=True)
        return
    _log(callback, "faq_edit", details=f"{key}:deleted")
    await render_faq_cat(callback, item.category)
    await callback.answer("تم الحذف")


async def ask_faq_content(callback, category, *, key=None):
    PENDING[callback.from_user.id] = {"action": "faq_edit", "category": category, "key": key}
    await _edit(callback, "اكتب السؤال والإجابة بالشكل ده:\nالسؤال | الإجابة\n(الإجابة لحد 2500 حرف).",
                [[("« إلغاء", f"m:faq_cat:{category}")]])


@router.callback_query(F.data.startswith("m:faq_new:"))
@admin_only("owner")
async def cb_faq_new(callback: CallbackQuery):
    category = callback.data.split(":")[2]
    if category not in student_support.CATEGORIES:
        await callback.answer("القسم غير معروف.", show_alert=True)
        return
    await ask_faq_content(callback, category)
    await callback.answer()


@router.callback_query(F.data.startswith("m:faq_edit:"))
@admin_only("owner")
async def cb_faq_edit(callback: CallbackQuery):
    key = callback.data.split(":")[2]
    question = student_support.find_question(key, include_disabled=True)
    if not question:
        await callback.answer("السؤال غير موجود.", show_alert=True)
        return
    await ask_faq_content(callback, question.category, key=key)
    await callback.answer()


def faq_input(message: Message) -> bool:
    return bool(message.chat.type == "private" and message.text and not message.text.startswith("/") and
                PENDING.get(message.from_user.id, {}).get("action") == "faq_edit")


@router.message(faq_input)
async def faq_input_handler(message: Message):
    actor = message.from_user
    pending = PENDING.get(actor.id)
    if not pending_allowed(actor.id, pending):
        PENDING.pop(actor.id, None)
        await message.answer("الصلاحية مش متاحة.")
        return
    title, separator, answer = message.text.partition("|")
    old = student_support.find_question(pending.get("key"), include_disabled=True) if pending.get("key") else None
    key = student_support.save_question(pending["category"], title, answer, key=pending.get("key"),
                                        enabled=old.enabled if old else True) if separator else None
    if not key:
        await message.answer("اكتب سؤال من 3–80 حرف وإجابة من 3–2500 حرف، وافصل بينهم بعلامة |. الحد 30 سؤال لكل قسم.")
        return
    PENDING.pop(actor.id, None)
    log_action(0, actor.id, actor.full_name, "faq_edit", details=f"{key}:saved")
    await message.answer("✅ السؤال اتحفظ.", reply_markup=kb([[("عرض السؤال", f"m:faq_item:{key}")],
                                                              [("« الأقسام", "m:faq_manage")]]))


@router.callback_query(F.data == "m:backup")
@admin_only("owner")
async def cb_backup(callback: CallbackQuery):
    from bot.backup import export_backup
    await callback.answer()
    await callback.message.answer_document(
        BufferedInputFile(export_backup(), filename=f"edubot-backup-{private_quota.today()}.json.gz"),
        caption="💾 نسخة احتياطية تحتوي على بيانات الأعضاء والإعدادات. احتفظ بها بشكل آمن.",
    )
