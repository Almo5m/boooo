import datetime
import html
import json
import secrets
from aiogram import Router, F
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, Document,
)
from aiogram.filters import Command

from database import (
    get_session, Subject, Question, Exam, ScheduledMessage, GroupSettings, Admin, ExamResult, BotUser,
    ActivityLog, Warning, log_action, FilterWord, Note,
)
from bot import permissions
from bot.permissions import is_bot_admin_id, can_access_panel, has_permission
from bot.handlers.dm_common import PENDING, kb, admin_only, user_from_input, pending_allowed
from bot.excel_import import import_questions_from_excel
from bot.handlers.quiz import run_exam, is_exam_active, stop_exam, post_static_questions
from bot.points import get_leaderboard, get_badge
from bot import moderation, word_filter
from scheduler import schedule_message

router = Router()

def group_label(g: GroupSettings) -> str:
    return g.title if g.title else f"جروب {g.chat_id}"


def registered_group(chat_id: int) -> bool:
    if chat_id >= 0:
        return False
    session = get_session()
    try:
        return session.query(GroupSettings).filter_by(chat_id=chat_id).first() is not None
    finally:
        session.close()


SECTIONS = {
    "groups": ("🛡 الجروبات والحماية", (
        ("⚙️ إعدادات الجروبات", "m:settings", "groups"),
        ("👤 إدارة سريعة للأعضاء", "m:moderation", "moderation"),
    )),
    "education": ("📚 التعليم والاختبارات", (
        ("📚 المواد", "m:subjects", "education"), ("❓ بنك الأسئلة", "m:questions", "education"),
        ("📝 الاختبارات", "m:exams", "education"), ("🏆 نقاط الطلاب", "m:leaderboard", "education"),
    )),
    "publishing": ("📢 النشر والجدولة", (
        ("🗓 الرسائل المجدولة", "m:schedule", "publishing"), ("📢 إرسال فوري", "m:broadcast", "publishing"),
    )),
    "analytics": ("📊 النشاط والإحصائيات", (
        ("الإحصائيات", "m:stats", "analytics"), ("المستخدمون", "m:users", "analytics"),
        ("سجل النشاط", "m:activity", "analytics"),
    )),
}


def main_menu_kb(user_id: int) -> InlineKeyboardMarkup:
    grants = permissions.get_permissions(user_id)
    rows = []
    for key, (label, items) in SECTIONS.items():
        if any(perm in grants for _, _, perm in items):
            rows.append([(label, f"m:section:{key}")])
    if "owner" in grants:
        rows += [[("👥 المشرفون والصلاحيات", "m:admins")],
                 [("🤖 دعم الطلاب وحدود الذكاء", "m:private_config")],
                 [("💾 نسخة احتياطية", "m:backup")]]
    rows.append([("🎓 تجربة واجهة الطالب", "s:home")])
    return kb(rows)


async def show_main_menu(target):
    actor = target.from_user.id
    text = ("🎛 <b>لوحة تحكم بو — طالب علم</b>\n"
            f"صلاحيتك: {html.escape(permissions.role_label(actor))}\n\nاختار القسم اللي محتاج تتحكم فيه.")
    if isinstance(target, Message):
        await target.answer(text, reply_markup=main_menu_kb(actor))
    else:
        await target.message.edit_text(text, reply_markup=main_menu_kb(actor))


@router.callback_query(F.data.startswith("m:section:"))
@admin_only("panel")
async def cb_section(callback: CallbackQuery):
    section = SECTIONS.get(callback.data.split(":", 2)[2])
    if not section:
        await callback.answer("القسم مش متاح.", show_alert=True)
        return
    label, items = section
    grants = permissions.get_permissions(callback.from_user.id)
    rows = [[(title, data)] for title, data, perm in items if perm in grants]
    if not rows:
        await callback.answer("القسم مش ضمن صلاحياتك.", show_alert=True)
        return
    rows.append([("« الرئيسية", "m:main")])
    await callback.message.edit_text(f"<b>{html.escape(label)}</b>", reply_markup=kb(rows))
    await callback.answer()


@router.message(Command("start"))
async def dm_start(message: Message):
    if message.chat.type != "private":
        return
    if not can_access_panel(message.from_user.id):
        from bot.handlers.student_support import show_home
        await show_home(message)
        return
    PENDING.pop(message.from_user.id, None)
    await show_main_menu(message)


@router.message(Command("لوحة"))
@router.message(F.text == "لوحة", F.chat.type == "private")
async def dm_panel_cmd(message: Message):
    if message.chat.type != "private":
        return
    if not can_access_panel(message.from_user.id):
        await message.answer("لوحة الإدارة للمشرفين فقط. اكتب /menu للمساعدة.")
        return
    PENDING.pop(message.from_user.id, None)
    await show_main_menu(message)


@router.callback_query(F.data == "m:main")
@admin_only("panel")
async def cb_main(callback: CallbackQuery):
    PENDING.pop(callback.from_user.id, None)
    await show_main_menu(callback)
    await callback.answer()


# ---------------- المواد ----------------

@router.callback_query(F.data == "m:subjects")
@admin_only("education")
async def cb_subjects(callback: CallbackQuery):
    session = get_session()
    try:
        subjects = session.query(Subject).all()
        rows = [[("➕ إضافة مادة", "m:add_subject")]]
        for s in subjects:
            rows.append([(f"{s.name} ({len(s.questions)})", "m:noop"), ("🗑", f"m:del_subject:{s.id}")])
        rows.append([("« رجوع", "m:main")])
        text = "📚 <b>المواد:</b>" if subjects else "📚 <b>المواد:</b>\n\nمفيش مواد بعد."
        await callback.message.edit_text(text, reply_markup=kb(rows))
    finally:
        session.close()
    await callback.answer()


@router.callback_query(F.data == "m:noop")
async def cb_noop(callback: CallbackQuery):
    await callback.answer()


@router.callback_query(F.data.startswith("m:del_subject:"))
@admin_only("education")
async def cb_del_subject(callback: CallbackQuery):
    subject_id = int(callback.data.split(":")[2])
    session = get_session()
    try:
        s = session.query(Subject).filter_by(id=subject_id).first()
        if s:
            # الاختبارات بتفضل، بس من غير ربط بالمادة (Postgres بيرفض الحذف غير كده)
            session.query(Exam).filter_by(subject_id=subject_id).update({"subject_id": None})
            session.delete(s)
            session.commit()
    finally:
        session.close()
    await callback.answer("تم الحذف ✅ (والأسئلة اللي جواها)")
    await cb_subjects(callback)


@router.callback_query(F.data == "m:add_subject")
@admin_only("education")
async def cb_add_subject(callback: CallbackQuery):
    PENDING[callback.from_user.id] = {"action": "add_subject"}
    await callback.message.edit_text(
        "اكتب اسم المادة اللي عايز تضيفها:",
        reply_markup=kb([[("« إلغاء", "m:subjects")]]),
    )
    await callback.answer()


# ---------------- الأسئلة ----------------

@router.callback_query(F.data == "m:questions")
@admin_only("education")
async def cb_questions(callback: CallbackQuery):
    session = get_session()
    try:
        subjects = session.query(Subject).all()
        if not subjects:
            await callback.message.edit_text(
                "لازم تضيف مادة الأول قبل ما تضيف أسئلة.",
                reply_markup=kb([[("➕ إضافة مادة", "m:add_subject")], [("« رجوع", "m:main")]]),
            )
            await callback.answer()
            return
        rows = [[(f"{s.name} ({len(s.questions)})", f"m:subj_questions:{s.id}")] for s in subjects]
        rows.append([("« رجوع", "m:main")])
        await callback.message.edit_text("❓ <b>بنك الأسئلة</b>\nاختار المادة:", reply_markup=kb(rows))
    finally:
        session.close()
    await callback.answer()


async def render_subject_questions(callback: CallbackQuery, subject_id: int, page: int = 0):
    session = get_session()
    try:
        subj = session.query(Subject).filter_by(id=subject_id).first()
        if not subj:
            await callback.message.edit_text("المادة مش موجودة.", reply_markup=kb([[("« رجوع", "m:questions")]]))
            return
        rows = [
            [("📤 رفع إكسيل", f"m:upload:{subject_id}"), ("➕ سؤال يدوي", f"m:new_question:{subject_id}")],
        ]
        query = session.query(Question).filter_by(subject_id=subject_id)
        count = query.count()
        last_page = max(0, (count - 1) // 20)
        page = max(0, min(page, last_page))
        for q in query.order_by(Question.id).offset(page * 20).limit(20).all():
            rows.append([(q.text[:35], "m:noop"), ("✏️", f"m:q_edit:{q.id}"), ("🗑", f"m:q_del:{q.id}")])
        navigation = []
        if page > 0:
            navigation.append(("◀ السابق", f"m:qpage:{subject_id}:{page - 1}"))
        if page < last_page:
            navigation.append(("التالي ▶", f"m:qpage:{subject_id}:{page + 1}"))
        if navigation:
            rows.append(navigation)
        rows.append([("« رجوع", "m:questions")])
        text = f"❓ <b>أسئلة مادة {html.escape(subj.name)}</b> ({count})\nصفحة {page + 1} من {last_page + 1}"
        await callback.message.edit_text(text, reply_markup=kb(rows))
    finally:
        session.close()


@router.callback_query(F.data.startswith("m:subj_questions:"))
@admin_only("education")
async def cb_subj_questions(callback: CallbackQuery):
    subject_id = int(callback.data.split(":")[2])
    await render_subject_questions(callback, subject_id)
    await callback.answer()


@router.callback_query(F.data.startswith("m:qpage:"))
@admin_only("education")
async def cb_qpage(callback: CallbackQuery):
    _, _, subject_id, page = callback.data.split(":")
    await render_subject_questions(callback, int(subject_id), int(page))
    await callback.answer()


@router.callback_query(F.data.startswith("m:q_del:"))
@admin_only("education")
async def cb_q_del(callback: CallbackQuery):
    question_id = int(callback.data.split(":")[2])
    session = get_session()
    try:
        q = session.query(Question).filter_by(id=question_id).first()
        subject_id = q.subject_id if q else None
        if q:
            session.delete(q)
            session.commit()
    finally:
        session.close()
    await callback.answer("تم الحذف ✅")
    if subject_id:
        await render_subject_questions(callback, subject_id)
    else:
        await cb_questions(callback)


@router.callback_query(F.data.startswith("m:upload:"))
@admin_only("education")
async def cb_upload(callback: CallbackQuery):
    subject_id = int(callback.data.split(":")[2])
    PENDING[callback.from_user.id] = {"action": "upload_questions", "subject_id": subject_id}
    await callback.message.edit_text(
        "📎 ابعت ملف إكسيل (.xlsx) بالأسئلة دلوقتي.\n\n"
        "ترتيب الأعمدة:\n"
        "A: نص السؤال | B,C,D,E: الاختيارات (لغاية 4) | F: رقم الإجابة الصحيحة (0=الأول) | G: شرح (اختياري) | H: الصعوبة (اختياري)",
        reply_markup=kb([[("« إلغاء", f"m:subj_questions:{subject_id}")]]),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("m:new_question:"))
@admin_only("education")
async def cb_new_question(callback: CallbackQuery):
    subject_id = int(callback.data.split(":")[2])
    PENDING[callback.from_user.id] = {"action": "q_text", "mode": "new", "subject_id": subject_id}
    await callback.message.edit_text(
        "اكتب نص السؤال:",
        reply_markup=kb([[("« إلغاء", f"m:subj_questions:{subject_id}")]]),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("m:q_edit:"))
@admin_only("education")
async def cb_q_edit(callback: CallbackQuery):
    question_id = int(callback.data.split(":")[2])
    session = get_session()
    try:
        q = session.query(Question).filter_by(id=question_id).first()
        if not q:
            await callback.answer("السؤال مش موجود.", show_alert=True)
            return
        PENDING[callback.from_user.id] = {"action": "q_text", "mode": "edit", "question_id": question_id, "subject_id": q.subject_id}
        await callback.message.edit_text(
            f"النص الحالي: {html.escape(q.text)}\n\nاكتب نص السؤال الجديد:",
            reply_markup=kb([[("« إلغاء", f"m:subj_questions:{q.subject_id}")]]),
        )
    finally:
        session.close()
    await callback.answer()


def has_pending_upload(message: Message) -> bool:
    if message.chat.type != "private" or not message.document:
        return False
    pending = PENDING.get(message.from_user.id)
    return bool(pending) and pending.get("action") == "upload_questions" 


@router.message(has_pending_upload)
async def handle_document_upload(message: Message):
    pending = PENDING.get(message.from_user.id)
    if not pending_allowed(message.from_user.id, pending):
        PENDING.pop(message.from_user.id, None)
        await message.answer("الصلاحية مش متاحة دلوقتي.")
        return
    doc: Document = message.document
    if not (doc.file_name or "").lower().endswith(".xlsx"):
        await message.reply("لازم يكون الملف بصيغة .xlsx")
        return

    await message.reply("⏳ بحمّل الأسئلة...")
    file = await message.bot.get_file(doc.file_id)
    file_bytes = await message.bot.download_file(file.file_path)
    if not pending_allowed(message.from_user.id, pending) or PENDING.get(message.from_user.id) is not pending:
        await message.answer("العملية اتلغت أو الصلاحية اتغيرت.")
        return
    added, errors = import_questions_from_excel(file_bytes.read(), pending["subject_id"])

    PENDING.pop(message.from_user.id, None)
    result = f"✅ تم إضافة {added} سؤال بنجاح."
    if errors:
        result += f"\n\n⚠️ اتجاهلت {len(errors)} صف فيهم مشكلة:\n" + "\n".join(errors[:10])
    await message.answer(result, reply_markup=kb([[("« القائمة الرئيسية", "m:main")]]))


# ---------------- الاختبارات ----------------

@router.callback_query(F.data == "m:exams")
@admin_only("education")
async def cb_exams(callback: CallbackQuery):
    session = get_session()
    try:
        exams = session.query(Exam).order_by(Exam.id.desc()).all()
        groups = session.query(GroupSettings).all()
        active_groups = [g for g in groups if is_exam_active(g.chat_id)]

        rows = []
        if active_groups:
            for g in active_groups:
                rows.append([(f"⏹ إيقاف الاختبار في {group_label(g)}", f"m:stopexam:{g.chat_id}")])

        rows.append([("➕ اختبار جديد", "m:new_exam")])

        if not exams:
            rows.append([("« رجوع", "m:main")])
            text = "📝 <b>الاختبارات</b>\n\nمفيش اختبارات لسه، اعمل واحد من الزرار فوق."
            if active_groups:
                text = "⏹ فيه اختبار شغال دلوقتي، تقدر توقفه من تحت.\n\n" + text
            await callback.message.edit_text(text, reply_markup=kb(rows))
            await callback.answer()
            return

        for e in exams:
            rows.append([
                (f"▶️ {e.title}", f"m:startexam:{e.id}"),
                ("📄 مراجعة", f"m:staticexam:{e.id}"),
                ("✏️", f"m:exam_edit:{e.id}"),
                ("🗑", f"m:exam_del:{e.id}"),
            ])
        rows.append([("« رجوع", "m:main")])
        await callback.message.edit_text(
            "📝 <b>الاختبارات المتاحة:</b>\n"
            "▶️ يشغّل اختبار مؤقت بنقط ومنافسة\n"
            "📄 ينشر الأسئلة كمراجعة دايمة والإجابة مخفية جوه Spoiler",
            reply_markup=kb(rows),
        )
    finally:
        session.close()
    await callback.answer()


@router.callback_query(F.data.startswith("m:stopexam:"))
@admin_only("education")
async def cb_stop_exam(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    stopped = stop_exam(chat_id)
    await callback.answer("⏹ جاري الإيقاف..." if stopped else "مفيش اختبار شغال دلوقتي.", show_alert=True)
    await cb_exams(callback)


@router.callback_query(F.data.startswith("m:startexam:"))
@admin_only("education")
async def cb_start_exam_pick_group(callback: CallbackQuery):
    exam_id = int(callback.data.split(":")[2])
    session = get_session()
    try:
        groups = session.query(GroupSettings).all()
        if not groups:
            await callback.message.edit_text(
                "لسه مفيش جروب مسجل. لازم البوت يستخدم فيه أمر أول مرة عشان يتسجل.",
                reply_markup=kb([[("« رجوع", "m:exams")]]),
            )
            await callback.answer()
            return
        rows = [[(group_label(g), f"m:startexam_go:{exam_id}:{g.chat_id}")] for g in groups]
        rows.append([("« رجوع", "m:exams")])
        await callback.message.edit_text("اختار الجروب اللي هيتشغل فيه الاختبار:", reply_markup=kb(rows))
    finally:
        session.close()
    await callback.answer()


@router.callback_query(F.data.startswith("m:startexam_go:"))
@admin_only("education")
async def cb_start_exam_go(callback: CallbackQuery):
    _, _, exam_id, chat_id = callback.data.split(":")
    await callback.message.edit_text("🚀 جاري تشغيل الاختبار في الجروب...")
    await callback.answer()
    result = await run_exam(callback.bot, int(chat_id), int(exam_id))
    await callback.message.answer(result, reply_markup=kb([[("« القائمة الرئيسية", "m:main")]]))


@router.callback_query(F.data.startswith("m:staticexam:"))
@admin_only("education")
async def cb_static_exam_pick_group(callback: CallbackQuery):
    exam_id = int(callback.data.split(":")[2])
    session = get_session()
    try:
        groups = session.query(GroupSettings).all()
        if not groups:
            await callback.message.edit_text(
                "لسه مفيش جروب مسجل. لازم البوت يستخدم فيه أمر أول مرة عشان يتسجل.",
                reply_markup=kb([[("« رجوع", "m:exams")]]),
            )
            await callback.answer()
            return
        rows = [[(group_label(g), f"m:staticexam_go:{exam_id}:{g.chat_id}")] for g in groups]
        rows.append([("« رجوع", "m:exams")])
        await callback.message.edit_text("اختار الجروب اللي هتنشر فيه الأسئلة للمراجعة:", reply_markup=kb(rows))
    finally:
        session.close()
    await callback.answer()


@router.callback_query(F.data.startswith("m:staticexam_go:"))
@admin_only("education")
async def cb_static_exam_go(callback: CallbackQuery):
    _, _, exam_id, chat_id = callback.data.split(":")
    await callback.message.edit_text("📤 جاري نشر الأسئلة...")
    await callback.answer()
    result = await post_static_questions(callback.bot, int(chat_id), int(exam_id))
    await callback.message.answer(result, reply_markup=kb([[("« القائمة الرئيسية", "m:main")]]))


@router.callback_query(F.data == "m:new_exam")
@admin_only("education")
async def cb_new_exam(callback: CallbackQuery):
    session = get_session()
    try:
        subjects = session.query(Subject).all()
        rows = [[(s.name, f"m:new_exam_subj:{s.id}")] for s in subjects]
        rows.append([("🌐 كل المواد", "m:new_exam_subj:all")])
        rows.append([("« إلغاء", "m:exams")])
        await callback.message.edit_text(
            "اختار المادة عشان تختار منها الأسئلة (أو كل المواد):", reply_markup=kb(rows)
        )
    finally:
        session.close()
    await callback.answer()


@router.callback_query(F.data.startswith("m:new_exam_subj:"))
@admin_only("education")
async def cb_new_exam_subj(callback: CallbackQuery):
    raw = callback.data.split(":")[2]
    subject_id = None if raw == "all" else int(raw)
    PENDING[callback.from_user.id] = {"action": "new_exam_title", "subject_id": subject_id}
    await callback.message.edit_text("اكتب عنوان الاختبار:", reply_markup=kb([[("« إلغاء", "m:exams")]]))
    await callback.answer()


@router.callback_query(F.data.startswith("m:exam_edit:"))
@admin_only("education")
async def cb_exam_edit(callback: CallbackQuery):
    exam_id = int(callback.data.split(":")[2])
    session = get_session()
    try:
        exam = session.query(Exam).filter_by(id=exam_id).first()
        if not exam:
            await callback.answer("الاختبار مش موجود.", show_alert=True)
            return
        PENDING[callback.from_user.id] = {
            "action": "edit_exam_title",
            "exam_id": exam_id,
            "title": exam.title,
            "time": exam.time_per_question,
            "subject_id": exam.subject_id,
            "selected": json.loads(exam.question_ids),
        }
        await callback.message.edit_text(
            f"العنوان الحالي: {html.escape(exam.title)}\n\nاكتب عنوان جديد، أو ابعت - عشان تسيبه زي ما هو:",
            reply_markup=kb([[("« إلغاء", "m:exams")]]),
        )
    finally:
        session.close()
    await callback.answer()


@router.callback_query(F.data.startswith("m:exam_del:"))
@admin_only("education")
async def cb_exam_del(callback: CallbackQuery):
    exam_id = int(callback.data.split(":")[2])
    session = get_session()
    try:
        exam = session.query(Exam).filter_by(id=exam_id).first()
        if exam:
            # سجل نتايج الطلاب بيفضل حتى لو الاختبار اتمسح
            session.query(ExamResult).filter_by(exam_id=exam_id).update({"exam_id": None})
            session.delete(exam)
            session.commit()
    finally:
        session.close()
    await callback.answer("تم الحذف ✅")
    await cb_exams(callback)


PICKER_PAGE = 20


@router.callback_query(F.data.startswith("m:examq_page:"))
@admin_only("education")
async def cb_examq_page(callback: CallbackQuery):
    pending = PENDING.get(callback.from_user.id)
    if not pending or pending.get("action") != "exam_picker":
        await callback.answer("انتهت الجلسة، ابدأ تاني.", show_alert=True)
        return
    pending["page"] = int(callback.data.split(":")[2])
    text, markup = render_exam_picker(callback.from_user.id)
    await callback.message.edit_text(text, reply_markup=markup)
    await callback.answer()


def render_exam_picker(user_id: int):
    """بترجع (النص، الكيبورد) لقائمة اختيار الأسئلة وقت بناء/تعديل اختبار."""
    pending = PENDING[user_id]
    session = get_session()
    try:
        subject_id = pending.get("subject_id")
        q_query = session.query(Question)
        if subject_id:
            q_query = q_query.filter_by(subject_id=subject_id)
        total_pages = max(1, -(-q_query.count() // PICKER_PAGE))
        page = min(pending.get("page", 0), total_pages - 1)
        pending["page"] = page
        questions = q_query.order_by(Question.id.desc()).offset(page * PICKER_PAGE).limit(PICKER_PAGE).all()
        rows = []
        for q in questions:
            checked = "✅" if q.id in pending["selected"] else "⬜"
            rows.append([(f"{checked} {q.text[:40]}", f"m:examq_toggle:{q.id}")])
        if total_pages > 1:
            rows.append([
                ("◀️", f"m:examq_page:{(page - 1) % total_pages}"),
                (f"{page + 1}/{total_pages}", "m:noop"),
                ("▶️", f"m:examq_page:{(page + 1) % total_pages}"),
            ])
        rows.append([(f"💾 حفظ ({len(pending['selected'])} سؤال)", "m:examq_save")])
        rows.append([("« إلغاء", "m:exams")])
        text = (
            f"اختار الأسئلة (دوس تحدد/تشيل):\n"
            f"العنوان: {html.escape(pending['title'])} — الوقت لكل سؤال: {pending['time']} ثانية"
        )
        return text, kb(rows)
    finally:
        session.close()


@router.callback_query(F.data.startswith("m:examq_toggle:"))
@admin_only("education")
async def cb_examq_toggle(callback: CallbackQuery):
    question_id = int(callback.data.split(":")[2])
    pending = PENDING.get(callback.from_user.id)
    if not pending or pending.get("action") != "exam_picker":
        await callback.answer("انتهت الجلسة، ابدأ تاني.", show_alert=True)
        return
    if question_id in pending["selected"]:
        pending["selected"].remove(question_id)
    else:
        pending["selected"].append(question_id)
    text, markup = render_exam_picker(callback.from_user.id)
    await callback.message.edit_text(text, reply_markup=markup)
    await callback.answer()


@router.callback_query(F.data == "m:examq_save")
@admin_only("education")
async def cb_examq_save(callback: CallbackQuery):
    pending = PENDING.get(callback.from_user.id)
    if not pending or pending.get("action") != "exam_picker":
        await callback.answer("انتهت الجلسة، ابدأ تاني.", show_alert=True)
        return
    if not pending["selected"]:
        await callback.answer("لازم تختار سؤال واحد على الأقل.", show_alert=True)
        return
    q_ids = pending["selected"]  # بترتيب الاختيار
    session = get_session()
    try:
        if pending["mode"] == "new":
            session.add(Exam(
                title=pending["title"], subject_id=pending.get("subject_id"),
                question_ids=json.dumps(q_ids), time_per_question=pending["time"],
            ))
        else:
            exam = session.query(Exam).filter_by(id=pending["exam_id"]).first()
            if exam:
                exam.title = pending["title"]
                exam.question_ids = json.dumps(q_ids)
                exam.time_per_question = pending["time"]
        session.commit()
    finally:
        session.close()
    PENDING.pop(callback.from_user.id, None)
    await callback.message.edit_text(
        f"✅ تم حفظ الاختبار ({len(q_ids)} سؤال).",
        reply_markup=kb([[("« القائمة الرئيسية", "m:main")]]),
    )
    await callback.answer()


# ---------------- الجدولة ----------------

@router.callback_query(F.data == "m:schedule")
@admin_only("publishing")
async def cb_schedule(callback: CallbackQuery):
    session = get_session()
    try:
        items = session.query(ScheduledMessage).filter_by(is_active=True).order_by(ScheduledMessage.id.desc()).limit(10).all()
        text = "🗓 <b>الرسائل المجدولة النشطة:</b>"
        if not items:
            text += "\n\nمفيش رسائل مجدولة حاليًا."
        rows = [[("➕ رسالة جديدة", "m:add_schedule")]]
        for it in items:
            when = it.cron_expr or str(it.run_at)
            rows.append([(f"#{it.id} — {when} — {it.content[:25]}", "m:noop"), ("🗑", f"m:sched_del:{it.id}")])
        rows.append([("« رجوع", "m:main")])
        await callback.message.edit_text(text, reply_markup=kb(rows))
    finally:
        session.close()
    await callback.answer()


@router.callback_query(F.data == "m:add_schedule")
@admin_only("publishing")
async def cb_add_schedule(callback: CallbackQuery):
    session = get_session()
    try:
        groups = session.query(GroupSettings).all()
        if not groups:
            await callback.message.edit_text(
                "لسه مفيش جروب مسجل. لازم البوت يستخدم فيه أمر أول مرة عشان يتسجل.",
                reply_markup=kb([[("« رجوع", "m:schedule")]]),
            )
            await callback.answer()
            return
        rows = [[(group_label(g), f"m:sched_group:{g.chat_id}")] for g in groups]
        rows.append([("« إلغاء", "m:schedule")])
        await callback.message.edit_text("لأي جروب؟", reply_markup=kb(rows))
    finally:
        session.close()
    await callback.answer()


@router.callback_query(F.data.startswith("m:sched_group:"))
@admin_only("publishing")
async def cb_sched_group(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    if not registered_group(chat_id):
        await callback.answer("الجروب مش مسجل في البوت.", show_alert=True)
        return
    PENDING[callback.from_user.id] = {"action": "schedule_content", "chat_id": chat_id}
    await callback.message.edit_text(
        "اكتب محتوى الرسالة اللي عايز تجدولها:",
        reply_markup=kb([[("« إلغاء", "m:schedule")]]),
    )
    await callback.answer()


TIMING_OPTIONS = [
    ("بعد ١٠ دقايق", 10), ("بعد ساعة", 60), ("بعد ٦ ساعات", 360), ("بكرة الميعاد ده", 1440),
]


@router.callback_query(F.data.startswith("m:sched_when:"))
@admin_only("publishing")
async def cb_sched_when(callback: CallbackQuery):
    minutes = int(callback.data.split(":")[2])
    pending = PENDING.get(callback.from_user.id)
    if not pending or pending.get("action") != "schedule_confirm":
        await callback.answer("انتهت الجلسة، ابدأ تاني.", show_alert=True)
        return

    run_at = datetime.datetime.utcnow() + datetime.timedelta(minutes=minutes)
    session = get_session()
    try:
        msg = ScheduledMessage(chat_id=pending["chat_id"], content=pending["content"], run_at=run_at, is_active=True)
        session.add(msg)
        session.commit()
        schedule_message(callback.bot, msg)
    finally:
        session.close()

    PENDING.pop(callback.from_user.id, None)
    await callback.message.edit_text(
        f"✅ اتجدولت الرسالة، هتتبعت بعد {minutes} دقيقة.",
        reply_markup=kb([[("« القائمة الرئيسية", "m:main")]]),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("m:sched_del:"))
@admin_only("publishing")
async def cb_sched_del(callback: CallbackQuery):
    msg_id = int(callback.data.split(":")[2])
    session = get_session()
    try:
        m = session.query(ScheduledMessage).filter_by(id=msg_id).first()
        if m:
            m.is_active = False
            session.commit()
    finally:
        session.close()
    await callback.answer("تم الإلغاء ✅")
    await cb_schedule(callback)


# ---------------- إرسال فوري (Broadcast) ----------------

@router.callback_query(F.data == "m:broadcast")
@admin_only("publishing")
async def cb_broadcast(callback: CallbackQuery):
    session = get_session()
    try:
        groups = session.query(GroupSettings).all()
        if not groups:
            await callback.message.edit_text(
                "لسه مفيش جروب مسجل.",
                reply_markup=kb([[("« رجوع", "m:main")]]),
            )
            await callback.answer()
            return
        rows = [[(group_label(g), f"m:broadcast_group:{g.chat_id}")] for g in groups]
        rows.append([("« رجوع", "m:main")])
        await callback.message.edit_text("📢 ابعت فورًا لأي جروب؟", reply_markup=kb(rows))
    finally:
        session.close()
    await callback.answer()


@router.callback_query(F.data.startswith("m:broadcast_group:"))
@admin_only("publishing")
async def cb_broadcast_group(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    if not registered_group(chat_id):
        await callback.answer("الجروب مش مسجل في البوت.", show_alert=True)
        return
    PENDING[callback.from_user.id] = {"action": "broadcast_content", "chat_id": chat_id}
    await callback.message.edit_text(
        "اكتب محتوى الرسالة اللي عايز تبعتها فورًا:",
        reply_markup=kb([[("« إلغاء", "m:broadcast")]]),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("m:broadcast_send:"))
@admin_only("publishing")
async def cb_broadcast_send(callback: CallbackQuery):
    actor = callback.from_user
    pending = PENDING.get(actor.id)
    if not pending or pending.get("action") != "broadcast_confirm" or pending.get("nonce") != callback.data.split(":")[2]:
        await callback.answer("المعاينة انتهت، ابدأ من جديد.", show_alert=True)
        return
    PENDING.pop(actor.id, None)
    if not registered_group(pending["chat_id"]):
        await callback.answer("الجروب مش مسجل في البوت.", show_alert=True)
        return
    await callback.bot.send_message(pending["chat_id"], pending["content"], parse_mode=None)
    log_action(pending["chat_id"], actor.id, actor.full_name, "broadcast", details="إرسال من لوحة الإدارة")
    await callback.message.edit_text("✅ اتبعتت الرسالة.", reply_markup=kb([[("« النشر", "m:broadcast")]]))
    await callback.answer()


# ---------------- المشرفين ----------------

@router.callback_query(F.data == "m:admins")
@admin_only("owner")
async def cb_admins(callback: CallbackQuery):
    from bot.bot import OWNER_IDS
    session = get_session()
    try:
        admins = session.query(Admin).all()
        lines = ["👥 <b>المشرفين الحاليين:</b>\n"]
        lines.append(f"👑 المالك: {', '.join(str(x) for x in OWNER_IDS)}")
        for a in admins:
            lines.append(f"• {html.escape(a.name or str(a.user_id))} — {html.escape(permissions.role_label(a.user_id))} (ID: {a.user_id})")
        rows = [[("➕ إضافة مشرف", "m:add_admin")]]
        for a in admins:
            rows.append([(f"⚙️ {a.name or a.user_id}", f"m:admin_access:{a.user_id}"), ("🗑 إزالة", f"m:del_admin:{a.user_id}")])
        rows.append([("« رجوع", "m:main")])
        await callback.message.edit_text("\n".join(lines), reply_markup=kb(rows))
    finally:
        session.close()
    await callback.answer()


@router.callback_query(F.data == "m:add_admin")
@admin_only("owner")
async def cb_add_admin(callback: CallbackQuery):
    PENDING[callback.from_user.id] = {"action": "add_admin"}
    await callback.message.edit_text(
        "ابعتلي فوروارد (Forward) لأي رسالة من الشخص اللي عايز تضيفه كمشرف،\n"
        "أو ابعت آيدي التليجرام بتاعه مباشرة (رقم) لو عارفه.",
        reply_markup=kb([[("« إلغاء", "m:admins")]]),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("m:del_admin:"))
@admin_only("owner")
async def cb_del_admin(callback: CallbackQuery):
    user_id = int(callback.data.split(":")[2])
    removed = permissions.remove_admin(user_id)
    PENDING.pop(user_id, None)
    if removed:
        log_action(0, callback.from_user.id, callback.from_user.full_name, "admin_remove", target_id=user_id)
    await callback.answer("تم الحذف ✅" if removed else "المشرف غير موجود أو مالك.")
    await cb_admins(callback)


# ---------------- إعدادات الجروبات ----------------

@router.callback_query(F.data == "m:settings")
@admin_only("groups")
async def cb_settings(callback: CallbackQuery):
    session = get_session()
    try:
        groups = session.query(GroupSettings).all()
        if not groups:
            await callback.message.edit_text(
                "لسه مفيش جروب مسجل.",
                reply_markup=kb([[("« رجوع", "m:main")]]),
            )
            await callback.answer()
            return
        rows = [[(group_label(g), f"m:group_settings:{g.chat_id}")] for g in groups]
        rows.append([("« رجوع", "m:main")])
        await callback.message.edit_text("⚙️ اختار الجروب:", reply_markup=kb(rows))
    finally:
        session.close()
    await callback.answer()


async def render_group_settings(callback: CallbackQuery, chat_id: int):
    session = get_session()
    try:
        g = session.query(GroupSettings).filter_by(chat_id=chat_id).first()
        if not g:
            await callback.message.edit_text("الجروب مش موجود.", reply_markup=kb([[("« رجوع", "m:settings")]]))
            return
        text = (
            f"⚙️ <b>إعدادات {html.escape(group_label(g))}</b>\n\n"
            f"📜 القوانين:\n{html.escape((g.rules_text or "")[:200])}\n\n"
            f"👋 الترحيب:\n{html.escape((g.welcome_text or "")[:200])}\n\n"
            f"⚠️ حد التحذيرات: {g.max_warnings}"
        )
        rows = [
            [("✏️ تعديل القوانين", f"m:edit_rules:{chat_id}")],
            [("✏️ تعديل الترحيب", f"m:edit_welcome:{chat_id}")],
            [("🔒 الأقفال", f"m:locks:{chat_id}"), ("⭐ المميزين", f"m:vips:{chat_id}")],
            [("💬 الردود التلقائية", f"m:replies:{chat_id}"), ("🧩 الميزات", f"m:features:{chat_id}")],
            [("🚫 الكلمات الممنوعة", f"m:filters:{chat_id}"), ("🗒 الملاحظات", f"m:notes:{chat_id}")],
            [("⚠️ حد التحذيرات", f"m:warning_limit:{chat_id}")],
        ]
        if has_permission(callback.from_user.id, "moderation"):
            rows.append([("⚠️ تحذيرات الطلاب", f"m:warnings:{chat_id}")])
        rows += [
            [("« رجوع", "m:settings")],
        ]
        await callback.message.edit_text(text, reply_markup=kb(rows))
    finally:
        session.close()


@router.callback_query(F.data.startswith("m:group_settings:"))
@admin_only("groups")
async def cb_group_settings(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    await render_group_settings(callback, chat_id)
    await callback.answer()


@router.callback_query(F.data.startswith("m:edit_rules:"))
@admin_only("groups")
async def cb_edit_rules(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    PENDING[callback.from_user.id] = {"action": "edit_rules", "chat_id": chat_id}
    await callback.message.edit_text("اكتب نص القوانين الجديد:", reply_markup=kb([[("« إلغاء", f"m:group_settings:{chat_id}")]]))
    await callback.answer()


@router.callback_query(F.data.startswith("m:edit_welcome:"))
@admin_only("groups")
async def cb_edit_welcome(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    PENDING[callback.from_user.id] = {"action": "edit_welcome", "chat_id": chat_id}
    await callback.message.edit_text(
        "اكتب رسالة الترحيب الجديدة (استخدم {name} لاسم العضو):",
        reply_markup=kb([[("« إلغاء", f"m:group_settings:{chat_id}")]]),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("m:warning_limit:"))
@admin_only("groups")
async def cb_warning_limit(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    PENDING[callback.from_user.id] = {"action": "edit_warning_limit", "chat_id": chat_id}
    await callback.message.edit_text("اكتب الحد الجديد للتحذيرات (1 إلى 20):",
        reply_markup=kb([[("« إلغاء", f"m:group_settings:{chat_id}")]]))
    await callback.answer()


# ---------------- الكلمات الممنوعة ----------------

async def render_filters(callback: CallbackQuery, chat_id: int):
    session = get_session()
    try:
        items = session.query(FilterWord).filter_by(chat_id=chat_id).all()
        rows = [[("➕ إضافة", f"m:filter_add:{chat_id}")]]
        for f in items:
            label = f.trigger or "(فلتر فارغ)"
            if not word_filter.valid_trigger(f.trigger):
                label = "⚠️ متوقف: " + label
            rows.append([(label[:100], "m:noop"), ("🗑", f"m:filter_del:{f.id}:{chat_id}")])
        rows.append([("« رجوع", f"m:group_settings:{chat_id}")])
        text = "🚫 <b>الكلمات الممنوعة</b>" if items else "🚫 <b>الكلمات الممنوعة</b>\n\nمفيش كلمات ممنوعة لسه."
        await callback.message.edit_text(text, reply_markup=kb(rows))
    finally:
        session.close()


@router.callback_query(F.data.startswith("m:filters:"))
@admin_only("groups")
async def cb_filters(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    await render_filters(callback, chat_id)
    await callback.answer()


@router.callback_query(F.data.startswith("m:filter_add:"))
@admin_only("groups")
async def cb_filter_add(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    PENDING[callback.from_user.id] = {"action": "add_filter_word", "chat_id": chat_id}
    await callback.message.edit_text(
        "اكتب الكلمة والرد (اختياري) بالشكل ده:\nالكلمة | الرد\n\nمثال:\nسبام | ممنوع السبام هنا",
        reply_markup=kb([[("« إلغاء", f"m:filters:{chat_id}")]]),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("m:filter_del:"))
@admin_only("groups")
async def cb_filter_del(callback: CallbackQuery):
    _, _, filter_id, chat_id = callback.data.split(":")
    session = get_session()
    try:
        f = session.query(FilterWord).filter_by(id=int(filter_id), chat_id=int(chat_id)).first()
        if f:
            session.delete(f)
            session.commit()
            log_action(int(chat_id), callback.from_user.id, callback.from_user.full_name, "filter_del", details="من لوحة الخاص")
    finally:
        session.close()
    await callback.answer("تم الحذف ✅")
    await render_filters(callback, int(chat_id))


# ---------------- الملاحظات ----------------

async def render_notes(callback: CallbackQuery, chat_id: int):
    session = get_session()
    try:
        items = session.query(Note).filter_by(chat_id=chat_id).all()
        rows = [[("➕ إضافة", f"m:note_add:{chat_id}")]]
        for n in items:
            rows.append([(f"#{n.keyword}", "m:noop"), ("🗑", f"m:note_del:{n.id}:{chat_id}")])
        rows.append([("« رجوع", f"m:group_settings:{chat_id}")])
        text = "🗒 <b>الملاحظات المحفوظة</b>" if items else "🗒 <b>الملاحظات المحفوظة</b>\n\nمفيش ملاحظات لسه."
        await callback.message.edit_text(text, reply_markup=kb(rows))
    finally:
        session.close()


@router.callback_query(F.data.startswith("m:notes:"))
@admin_only("groups")
async def cb_notes_list(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    await render_notes(callback, chat_id)
    await callback.answer()


@router.callback_query(F.data.startswith("m:note_add:"))
@admin_only("groups")
async def cb_note_add(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    PENDING[callback.from_user.id] = {"action": "add_note", "chat_id": chat_id}
    await callback.message.edit_text(
        "اكتب الكلمة المفتاحية والمحتوى بالشكل ده:\nالكلمة | المحتوى\n\nمثال:\nمواعيد | الاختبار يوم الخميس الساعة ٦",
        reply_markup=kb([[("« إلغاء", f"m:notes:{chat_id}")]]),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("m:note_del:"))
@admin_only("groups")
async def cb_note_del(callback: CallbackQuery):
    _, _, note_id, chat_id = callback.data.split(":")
    session = get_session()
    try:
        n = session.query(Note).filter_by(id=int(note_id), chat_id=int(chat_id)).first()
        if n:
            session.delete(n)
            session.commit()
            log_action(int(chat_id), callback.from_user.id, callback.from_user.full_name, "note_del", details="من لوحة الخاص")
    finally:
        session.close()
    await callback.answer("تم الحذف ✅")
    await render_notes(callback, int(chat_id))


# ---------------- تحذيرات الطلاب ----------------

async def render_warnings(callback: CallbackQuery, chat_id: int):
    session = get_session()
    try:
        rows_data = session.query(Warning.user_id).filter_by(chat_id=chat_id).all()
        counts = {}
        for (user_id,) in rows_data:
            counts[user_id] = counts.get(user_id, 0) + 1
        rows = []
        for user_id, count in counts.items():
            rows.append([(f"{user_id} ({count} تحذير)", "m:noop"), ("🧹 مسح", f"m:warn_reset:{chat_id}:{user_id}")])
        rows.append([("« رجوع", f"m:group_settings:{chat_id}" if has_permission(callback.from_user.id, "groups") else f"m:mod_group:{chat_id}")])
        text = "⚠️ <b>تحذيرات الطلاب</b>" if counts else "⚠️ <b>تحذيرات الطلاب</b>\n\nمحدش عنده تحذيرات دلوقتي 🎉"
        await callback.message.edit_text(text, reply_markup=kb(rows))
    finally:
        session.close()


@router.callback_query(F.data.startswith("m:warnings:"))
@admin_only("moderation")
async def cb_warnings(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    await render_warnings(callback, chat_id)
    await callback.answer()


@router.callback_query(F.data.startswith("m:warn_reset:"))
@admin_only("moderation")
async def cb_warn_reset(callback: CallbackQuery):
    _, _, chat_id, user_id = callback.data.split(":")
    session = get_session()
    try:
        session.query(Warning).filter_by(chat_id=int(chat_id), user_id=int(user_id)).delete()
        session.commit()
        log_action(int(chat_id), callback.from_user.id, callback.from_user.full_name, "reset_warns", int(user_id), details="من لوحة الخاص")
    finally:
        session.close()
    await callback.answer("تم المسح ✅")
    await render_warnings(callback, int(chat_id))


# ---------------- الإحصائيات ----------------

@router.callback_query(F.data == "m:stats")
@admin_only("analytics")
async def cb_stats(callback: CallbackQuery):
    session = get_session()
    try:
        text = (
            "📊 <b>إحصائيات سريعة</b>\n\n"
            f"📚 المواد: {session.query(Subject).count()}\n"
            f"❓ الأسئلة: {session.query(Question).count()}\n"
            f"📝 الاختبارات: {session.query(Exam).count()}\n"
            f"🏆 النتائج المسجلة: {session.query(ExamResult).count()}\n"
            f"🗓 الرسائل المجدولة النشطة: {session.query(ScheduledMessage).filter_by(is_active=True).count()}\n"
            f"👥 الجروبات المسجلة: {session.query(GroupSettings).count()}"
        )
        await callback.message.edit_text(text, reply_markup=kb([[("« رجوع", "m:main")]]))
    finally:
        session.close()
    await callback.answer()


# ---------------- المستخدمين ----------------

@router.callback_query(F.data == "m:users")
@admin_only("analytics")
async def cb_users(callback: CallbackQuery):
    session = get_session()
    try:
        total = session.query(BotUser).count()
        recent = session.query(BotUser).order_by(BotUser.last_seen.desc()).limit(20).all()
        lines = [f"👤 <b>إجمالي المستخدمين اللي جربوا البوت: {total}</b>\n"]
        lines.append("آخر ٢٠ نشاط:")
        for u in recent:
            uname = f"@{u.username}" if u.username else ""
            lines.append(f"• {html.escape(u.name or '')} {uname} — {u.message_count} رسالة".strip())
        if not recent:
            lines.append("لسه محدش استخدم البوت.")
        await callback.message.edit_text("\n".join(lines), reply_markup=kb([[("« رجوع", "m:main")]]))
    finally:
        session.close()
    await callback.answer()


# ---------------- نقاط الطلاب ----------------

@router.callback_query(F.data == "m:leaderboard")
@admin_only("education")
async def cb_leaderboard_pick_group(callback: CallbackQuery):
    session = get_session()
    try:
        groups = session.query(GroupSettings).all()
        if not groups:
            await callback.message.edit_text(
                "لسه مفيش جروب مسجل.",
                reply_markup=kb([[("« رجوع", "m:main")]]),
            )
            await callback.answer()
            return
        rows = [[(group_label(g), f"m:leaderboard_show:{g.chat_id}")] for g in groups]
        rows.append([("« رجوع", "m:main")])
        await callback.message.edit_text("🏆 اختار الجروب:", reply_markup=kb(rows))
    finally:
        session.close()
    await callback.answer()


@router.callback_query(F.data.startswith("m:leaderboard_show:"))
@admin_only("education")
async def cb_leaderboard_show(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    board = get_leaderboard(chat_id, limit=15)
    lines = ["🏆 <b>لوحة الصدارة</b>\n"]
    medals = ["🥇", "🥈", "🥉"]
    for i, row in enumerate(board):
        medal = medals[i] if i < 3 else f"{i + 1}."
        emoji, _ = get_badge(row.points)
        lines.append(f"{medal} {html.escape(row.name or '')} {emoji} — {row.points} نقطة")
    if not board:
        lines.append("لسه محدش كسب نقاط في الجروب ده.")
    await callback.message.edit_text("\n".join(lines), reply_markup=kb([[("« رجوع", "m:leaderboard")]]))
    await callback.answer()


# ---------------- سجل النشاط ----------------

ACTION_LABELS = {
    "admin_add": "👥 إضافة مشرف", "admin_remove": "👥 إزالة مشرف", "admin_permissions": "🔐 تعديل صلاحيات",
    "bot_setting": "⚙️ إعداد البوت", "faq_edit": "❓ تعديل سؤال جاهز", "warning_limit": "⚠️ حد التحذيرات",
    "auto_delete": "🛡 حذف تلقائي", "ban": "🚫 حظر", "unban": "✅ رفع حظر", "mute": "🔇 كتم", "unmute": "🔊 فك كتم",
    "kick": "👢 طرد", "warn": "⚠️ تحذير", "reset_warns": "🧹 مسح تحذيرات",
    "pin": "📌 تثبيت", "unpin": "📍 إلغاء تثبيت", "lock": "🔒 قفل", "unlock": "🔓 فتح",
    "filter_add": "🚫➕ إضافة كلمة ممنوعة", "filter_del": "🚫➖ حذف كلمة ممنوعة",
    "note_add": "🗒➕ إضافة ملاحظة", "note_del": "🗒➖ حذف ملاحظة", "broadcast": "📢 إرسال فوري",
    "restrict": "🚷 تقييد", "vip_add": "⭐➕ إضافة مميز", "vip_del": "⭐➖ حذف مميز",
    "exam_date": "📅 ميعاد الامتحان", "feature_on": "🧩 تفعيل ميزة", "feature_off": "🧩 تعطيل ميزة", "reply_add": "💬➕ إضافة رد", "reply_del": "💬➖ حذف رد", "lift": "🧹 رفع القيود", "purge": "🗑 مسح رسائل",
}


@router.callback_query(F.data == "m:activity")
@admin_only("analytics")
async def cb_activity(callback: CallbackQuery):
    session = get_session()
    try:
        logs = session.query(ActivityLog).order_by(ActivityLog.id.desc()).limit(20).all()
        lines = ["📋 <b>آخر ٢٠ عملية إدارية:</b>\n"]
        for log in logs:
            label = ACTION_LABELS.get(log.action, log.action)
            when = log.created_at.strftime("%m-%d %H:%M")
            line = f"{when} — {label} — {html.escape(log.actor_name or '')}"
            if log.action == "auto_delete":
                line += f" [جروب {log.chat_id}]"
            if log.target_name:
                line += f" ← {html.escape(log.target_name)}"
            if log.details:
                line += f" ({html.escape(log.details)})"
            lines.append(line)
        if not logs:
            lines.append("لسه مفيش أي نشاط مسجل.")
        await callback.message.edit_text("\n".join(lines), reply_markup=kb([[("« رجوع", "m:main")]]))
    finally:
        session.close()
    await callback.answer()


# ---------------- إدارة سريعة من الخاص (بدون الدخول للجروب) ----------------

@router.callback_query(F.data == "m:moderation")
@admin_only("moderation")
async def cb_moderation(callback: CallbackQuery):
    session = get_session()
    try:
        groups = session.query(GroupSettings).all()
        if not groups:
            await callback.message.edit_text(
                "لسه مفيش جروب مسجل.",
                reply_markup=kb([[("« رجوع", "m:main")]]),
            )
            await callback.answer()
            return
        rows = [[(group_label(g), f"m:mod_group:{g.chat_id}")] for g in groups]
        rows.append([("« رجوع", "m:main")])
        await callback.message.edit_text("🛡 اختار الجروب اللي عايز تدير فيه عضو:", reply_markup=kb(rows))
    finally:
        session.close()
    await callback.answer()


@router.callback_query(F.data.startswith("m:mod_group:"))
@admin_only("moderation")
async def cb_mod_group(callback: CallbackQuery):
    chat_id = int(callback.data.split(":")[2])
    rows = [
        [("🚫 حظر عضو", f"m:mod_action:ban:{chat_id}")],
        [("✅ رفع حظر عن عضو", f"m:mod_action:unban:{chat_id}")],
        [("🔇 كتم عضو", f"m:mod_action:mute:{chat_id}")],
        [("🔊 فك كتم عضو", f"m:mod_action:unmute:{chat_id}")],
        [("⚠️ تحذيرات الطلاب", f"m:warnings:{chat_id}")],
        [("« رجوع", "m:moderation")],
    ]
    await callback.message.edit_text(
        "اختار العملية، وبعدين ابعتلي فوروارد لرسالة من العضو أو آيدي التليجرام بتاعه:",
        reply_markup=kb(rows),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("m:mod_action:"))
@admin_only("moderation")
async def cb_mod_action(callback: CallbackQuery):
    _, _, action, chat_id = callback.data.split(":")
    PENDING[callback.from_user.id] = {"action": "moderate", "mod_action": action, "chat_id": int(chat_id)}
    action_ar = {"ban": "حظر", "unban": "رفع حظر عن", "mute": "كتم", "unmute": "فك كتم عن"}[action]
    await callback.message.edit_text(
        f"ابعتلي فوروارد لرسالة من العضو اللي عايز {action_ar}ه، أو ابعت آيدي التليجرام بتاعه مباشرة:",
        reply_markup=kb([[("« إلغاء", f"m:mod_group:{chat_id}")]]),
    )
    await callback.answer()


# ---------------- استقبال الردود النصية للعمليات المعلقة ----------------

def has_pending_action(message: Message) -> bool:
    if message.chat.type != "private" or not message.text:
        return False
    pending = PENDING.get(message.from_user.id)
    return bool(pending) and not message.text.startswith("/")


@router.message(has_pending_action)
async def handle_pending_text(message: Message):
    pending = PENDING.get(message.from_user.id)
    if not pending_allowed(message.from_user.id, pending):
        PENDING.pop(message.from_user.id, None)
        await message.answer("العملية اتلغت لأن الصلاحية مش متاحة.")
        return
    action = pending["action"]
    if action in {"broadcast_confirm", "schedule_confirm", "exam_picker"}:
        await message.answer("استخدم أزرار الرسالة السابقة لإكمال العملية أو إلغائها.")
        return

    if action == "new_exam_title":
        PENDING[message.from_user.id] = {**pending, "action": "new_exam_time", "title": message.text.strip()}
        await message.answer("اكتب الوقت المسموح لكل سؤال بالثواني (مثال: 30):")
        return

    if action == "new_exam_time":
        if not message.text.strip().isdigit():
            await message.answer("اكتب رقم صحيح بالثواني.")
            return
        PENDING[message.from_user.id] = {
            **pending, "action": "exam_picker", "mode": "new",
            "time": int(message.text.strip()), "selected": [],
        }
        text, markup = render_exam_picker(message.from_user.id)
        await message.answer(text, reply_markup=markup)
        return

    if action == "edit_exam_title":
        new_title = pending["title"] if message.text.strip() == "-" else message.text.strip()
        PENDING[message.from_user.id] = {**pending, "action": "edit_exam_time", "title": new_title}
        await message.answer(f"الوقت الحالي: {pending['time']} ثانية\n\nاكتب وقت جديد بالثواني، أو ابعت - عشان تسيبه زي ما هو:")
        return

    if action == "edit_exam_time":
        if message.text.strip() == "-":
            new_time = pending["time"]
        elif message.text.strip().isdigit():
            new_time = int(message.text.strip())
        else:
            await message.answer("اكتب رقم صحيح أو -.")
            return
        PENDING[message.from_user.id] = {**pending, "action": "exam_picker", "mode": "edit", "time": new_time}
        text, markup = render_exam_picker(message.from_user.id)
        await message.answer(text, reply_markup=markup)
        return

    if action == "q_text":
        PENDING[message.from_user.id] = {**pending, "action": "q_options", "text": message.text.strip()}
        await message.answer("اكتب الاختيارات، كل اختيار في سطر لوحده (اختيارين على الأقل):")
        return

    if action == "q_options":
        options = [line.strip() for line in message.text.split("\n") if line.strip()]
        if len(options) < 2:
            await message.answer("لازم اختيارين على الأقل، كل واحد في سطر.")
            return
        PENDING[message.from_user.id] = {**pending, "action": "q_correct", "options": options}
        opts_list = "\n".join(f"{i}) {o}" for i, o in enumerate(options))
        await message.answer(f"{opts_list}\n\nاكتب رقم الإجابة الصحيحة (0 = الأول):")
        return

    if action == "q_correct":
        if not message.text.strip().isdigit() or int(message.text.strip()) >= len(pending["options"]):
            await message.answer(f"اكتب رقم من 0 لـ {len(pending['options']) - 1}.")
            return
        PENDING[message.from_user.id] = {**pending, "action": "q_explanation", "correct_index": int(message.text.strip())}
        await message.answer("اكتب شرح الإجابة (أو ابعت - لتجاهله):")
        return

    if action == "q_explanation":
        explanation = "" if message.text.strip() == "-" else message.text.strip()
        PENDING[message.from_user.id] = {**pending, "action": "q_difficulty", "explanation": explanation}
        await message.answer("اكتب مستوى الصعوبة (easy / medium / hard)، أو ابعت - للمتوسط:")
        return

    if action == "q_difficulty":
        raw = message.text.strip().lower()
        difficulty = raw if raw in ("easy", "medium", "hard") else "medium"
        session = get_session()
        try:
            if pending["mode"] == "new":
                session.add(Question(
                    subject_id=pending["subject_id"], text=pending["text"],
                    options=json.dumps(pending["options"], ensure_ascii=False),
                    correct_index=pending["correct_index"], explanation=pending["explanation"],
                    difficulty=difficulty,
                ))
            else:
                q = session.query(Question).filter_by(id=pending["question_id"]).first()
                if q:
                    q.text = pending["text"]
                    q.options = json.dumps(pending["options"], ensure_ascii=False)
                    q.correct_index = pending["correct_index"]
                    q.explanation = pending["explanation"]
                    q.difficulty = difficulty
            session.commit()
        finally:
            session.close()
        PENDING.pop(message.from_user.id, None)
        await message.answer("✅ تم حفظ السؤال.", reply_markup=kb([[("« القائمة الرئيسية", "m:main")]]))
        return

    if action == "add_filter_word":
        parts = message.text.split("|", maxsplit=1)
        trigger = parts[0].strip().lower()
        reply = parts[1].strip() if len(parts) > 1 else ""
        error = word_filter.add_word(pending["chat_id"], trigger, reply)
        if error:
            await message.answer(error)
            return
        log_action(pending["chat_id"], message.from_user.id, message.from_user.full_name, "filter_add", details=trigger)
        PENDING.pop(message.from_user.id, None)
        await message.answer(f"✅ تمت إضافة الكلمة الممنوعة: {html.escape(trigger)}", reply_markup=kb([[("« القائمة الرئيسية", "m:main")]]))
        return

    if action == "add_note":
        parts = message.text.split("|", maxsplit=1)
        if len(parts) < 2 or not parts[0].strip():
            await message.answer("اكتب بالشكل: الكلمة | المحتوى")
            return
        keyword, content = parts[0].strip().lower(), parts[1].strip()
        session = get_session()
        try:
            session.query(Note).filter_by(chat_id=pending["chat_id"], keyword=keyword).delete()
            session.add(Note(chat_id=pending["chat_id"], keyword=keyword, content=content))
            session.commit()
            log_action(pending["chat_id"], message.from_user.id, message.from_user.full_name, "note_add", details=keyword)
        finally:
            session.close()
        PENDING.pop(message.from_user.id, None)
        await message.answer(f"✅ تم حفظ الملاحظة: #{keyword}", reply_markup=kb([[("« القائمة الرئيسية", "m:main")]]))
        return

    if action == "broadcast_content":
        nonce = secrets.token_hex(5)
        PENDING[message.from_user.id] = {**pending, "action": "broadcast_confirm", "content": message.text, "nonce": nonce}
        await message.answer("📢 <b>معاينة الإرسال الفوري</b>\n" + html.escape(message.text[:3000]),
            reply_markup=kb([[("✅ إرسال الآن", f"m:broadcast_send:{nonce}")], [("إلغاء", "m:broadcast")]]))
        return

    if action == "add_subject":
        session = get_session()
        try:
            name = message.text.strip()
            if not session.query(Subject).filter_by(name=name).first():
                session.add(Subject(name=name))
                session.commit()
                await message.answer(f"✅ تمت إضافة مادة: {html.escape(name)}", reply_markup=kb([[("« القائمة الرئيسية", "m:main")]]))
            else:
                await message.answer("المادة دي موجودة أصلاً.")
        finally:
            session.close()
        PENDING.pop(message.from_user.id, None)
        return

    if action == "schedule_content":
        PENDING[message.from_user.id] = {
            "action": "schedule_confirm",
            "chat_id": pending["chat_id"],
            "content": message.text,
        }
        rows = [[(t, f"m:sched_when:{m}")] for t, m in TIMING_OPTIONS]
        rows.append([("« إلغاء", "m:schedule")])
        await message.answer("تتبعت إمتى؟", reply_markup=kb(rows))
        return

    if action == "edit_warning_limit":
        raw = message.text.strip()
        if not raw.isdecimal() or len(raw) > 2 or not 1 <= int(raw) <= 20:
            await message.answer("اكتب رقم صحيح من 1 لحد 20.")
            return
        session = get_session()
        try:
            group = session.query(GroupSettings).filter_by(chat_id=pending["chat_id"]).first()
            if not group:
                await message.answer("الجروب مش موجود.")
            else:
                group.max_warnings = int(raw)
                session.commit()
                log_action(group.chat_id, message.from_user.id, message.from_user.full_name, "warning_limit", details=raw)
                await message.answer("✅ تم تحديث الحد.", reply_markup=kb([[("« إعدادات الجروب", f"m:group_settings:{group.chat_id}")]]))
        finally:
            session.close()
        PENDING.pop(message.from_user.id, None)
        return

    if action == "edit_rules":
        session = get_session()
        try:
            g = session.query(GroupSettings).filter_by(chat_id=pending["chat_id"]).first()
            if g:
                g.rules_text = message.text
                session.commit()
                await message.answer("✅ اتحدثت القوانين.", reply_markup=kb([[("« القائمة الرئيسية", "m:main")]]))
        finally:
            session.close()
        PENDING.pop(message.from_user.id, None)
        return

    if action == "edit_welcome":
        session = get_session()
        try:
            g = session.query(GroupSettings).filter_by(chat_id=pending["chat_id"]).first()
            if g:
                g.welcome_text = message.text
                session.commit()
                await message.answer("✅ اتحدثت رسالة الترحيب.", reply_markup=kb([[("« القائمة الرئيسية", "m:main")]]))
        finally:
            session.close()
        PENDING.pop(message.from_user.id, None)
        return

    if action == "add_admin":
        target_id = None
        target_name = ""
        target_id, target_name = user_from_input(message)
        if not target_id:
            await message.answer("محتاج فوروارد لرسالة من الشخص أو آيدي رقمي.")
            return

        added = permissions.register_admin(target_id, target_name)
        PENDING.pop(message.from_user.id, None)
        if added:
            log_action(0, message.from_user.id, message.from_user.full_name, "admin_add", target_id=target_id, target_name=target_name)
        if permissions.is_bot_admin_id(target_id) and not has_permission(target_id, "owner"):
            await message.answer(
                f"✅ {html.escape(target_name or str(target_id))}" + (" اتضاف بدون صلاحيات. اختار صلاحياته دلوقتي." if added else " موجود بالفعل."),
                reply_markup=kb([[("⚙️ تحديد الصلاحيات", f"m:admin_access:{target_id}")], [("« المشرفين", "m:admins")]]))
        else:
            await message.answer("الآيدي غير صالح أو الحساب مالك بالفعل.")
        return

    if action == "moderate":
        target_id, target_name = user_from_input(message)
        if not target_id:
            await message.answer("محتاج فوروارد لرسالة من الشخص أو آيدي رقمي.")
            return

        chat_id = pending["chat_id"]
        mod_action = pending["mod_action"]
        actor = message.from_user
        shown = html.escape(target_name or str(target_id))
        if target_id == message.bot.id or is_bot_admin_id(target_id):
            PENDING.pop(actor.id, None)
            await message.answer("ماينفعش تعاقب البوت أو أحد المشرفين من هنا.")
            return
        try:
            if mod_action == "ban":
                await moderation.ban_user(message.bot, chat_id, actor, target_id, target_name, details="من لوحة الخاص")
                result_text = f"🚫 تم حظر {shown}."
            elif mod_action == "unban":
                await moderation.unban_user(message.bot, chat_id, actor, target_id, target_name)
                result_text = f"✅ تم رفع الحظر عن {shown}."
            elif mod_action == "mute":
                await moderation.mute_user(message.bot, chat_id, actor, target_id, target_name, details_suffix=" (من لوحة الخاص)")
                result_text = f"🔇 تم كتم {shown}."
            else:  # unmute
                await moderation.unmute_user(message.bot, chat_id, actor, target_id, target_name)
                result_text = f"🔊 تم فك الكتم عن {shown}."

            await message.answer(result_text, reply_markup=kb([[("« القائمة الرئيسية", "m:main")]]))
        except Exception as e:
            await message.answer("❌ مقدرتش أنفذ العملية.\nتأكد إن البوت أدمن في الجروب ده وإن الآيدي صحيح.")
        PENDING.pop(message.from_user.id, None)
        return
