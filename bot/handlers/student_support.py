"""واجهة طالب علم في الخاص: أسئلة جاهزة بلا ذكاء + سؤال حر محدود."""
import html
import secrets
from dataclasses import dataclass
from database import SupportFAQ, get_session

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message

from bot import private_quota
from bot.app_knowledge import FAQS
from bot.bot import is_owner
from bot.permissions import can_access_panel
from bot.handlers.dm_common import kb, PENDING
from bot.text_utils import normalize_arabic

router = Router()
FAQ_ANSWERS = {item.key: item.answer for item in FAQS}
FAQ_ANSWERS.update({
    "overview": "طالب علم تطبيق أندرويد لتنظيم مذاكرة طلاب الثانوية المصرية: مهام، مواد ومنهج، جدول، مؤقت، تراكمات، إحصائيات، ومجتمع طلابي. أدوات الدراسة الشخصية الأساسية مجانية، وبعض الخدمات تحتاج حساب وإنترنت وتفعيل. التطبيق مش بديل لمدرسك أو مصدر رسمي للوزارة.",
    "download": "تقدر توصل للموقع الرسمي من https://almo5m.github.io/taleb-elm-site/ . استخدم رابط التحميل الرسمي المتاح، ومتثبتش نسخ مجهولة. لو التطبيق عندك بالفعل حدّث من نفس المصدر بعد حفظ بياناتك.",
    "account": "تقدر تستخدم أدوات الدراسة المحلية بدون حساب. المنتدى والرومات وشات بو ولوحة التصنيف وملخصاتنا تحتاج حسابًا واتصالًا بالإنترنت حسب إتاحتها. تسجيل الدخول مش معناه مزامنة كل بيانات المذاكرة.",
    "tasks": "من تاب اليوم اضغط اختصار «مهمة»، واكتب العنوان وحدد اليوم والتذكير لو محتاجه، وبعدها احفظ. لما تخلصها علّمها «تمت». سجل المهام فيه فلاتر للأيام وحالة الإنجاز، وتقدر تتراجع عن التعليم بالغلط.",
    "timer": "من اليوم ← بومودورو أو عداد مفتوح واختار المادة. البومودورو بمدة مذاكرة وراحة، والعداد المفتوح لوقت غير محدد؛ اضغط خلصت لحفظ الوقت الفعلي. عمل المؤقت بالخلفية بيعتمد على إعدادات الجهاز.",
    "forum": "من المزيد ← منتدى الطلاب، سجل حسابك ووافق على الشروط. اعمل منشور سؤال منهج أو سؤال عام أو نقاش أو نصيحة، واكتب عنوان وتفاصيل واضحة. سؤال المنهج يحتاج اختيار المادة. ماتنشرش بيانات شخصية.",
})
CATEGORIES = {
    "intro": ("عن التطبيق والحساب", (
        ("overview", "طالب علم بيعمل إيه؟"), ("download", "أحمّل التطبيق منين؟"),
        ("account", "هل لازم أعمل حساب؟"), ("password", "نسيت كلمة المرور"),
        ("grade_change", "أغيّر الصف أو الشعبة إزاي؟"), ("limits", "رصيد شات بو خلص"),
    )),
    "study": ("المذاكرة والتراكمات", (
        ("tasks", "أضيف مهمة إزاي؟"), ("timer", "أستخدم المؤقت إزاي؟"),
        ("backlog_lectures", "عندي تراكمات محاضرات"), ("backlog_homework", "عندي تراكمات واجبات"),
        ("fixed_homework", "أحدد ميعاد تسليم ثابت"), ("grade", "الواجب مش ظاهر متسلم"),
        ("curriculum", "أحدّث المنهج بدون فقد التقدم"), ("summary", "ملخصاتنا مش ظاهرة"),
    )),
    "community": ("الرومات والمنتدى", (
        ("forum", "أستخدم المنتدى إزاي؟"), ("room_code", "كود الروم مش شغال"),
        ("room_timer", "وقت الروم بيقف"), ("room_tasks", "أضيف مهامي في الروم"),
        ("room_challenge", "إزاي أسجّل في التحدي؟"), ("room_payment", "أسعار وإتاحة الرومات"),
    )),
    "support": ("الدعم والإشعارات والبيانات", (
        ("notifications", "الإشعارات مش بتوصل"), ("transfer", "أنقل بياناتي لجهاز تاني"),
        ("restore", "أستعيد نسخة احتياطية"), ("update", "التطبيق مش بيتثبت أو يتحدث"),
        ("support", "أتواصل مع الدعم إزاي؟"),
    )),
}
QUESTIONS = {key: (title, cat) for cat, (_, items) in CATEGORIES.items() for key, title in items}



@dataclass(frozen=True)
class ReadyQuestion:
    key: str
    category: str
    title: str
    answer: str
    enabled: bool


def catalog(category: str | None = None, *, include_disabled: bool = False) -> list[ReadyQuestion]:
    entries = {key: ReadyQuestion(key, cat, title, FAQ_ANSWERS[key], True)
               for key, (title, cat) in QUESTIONS.items()}
    session = get_session()
    try:
        for row in session.query(SupportFAQ).order_by(SupportFAQ.id).all():
            if row.category in CATEGORIES:
                entries[row.key] = ReadyQuestion(row.key, row.category, row.title, row.answer, row.enabled)
    finally:
        session.close()
    return [q for q in entries.values() if (category is None or q.category == category) and (include_disabled or q.enabled)]


def find_question(key: str, *, include_disabled: bool = False) -> ReadyQuestion | None:
    return next((q for q in catalog(include_disabled=include_disabled) if q.key == key), None)


def save_question(category: str, title: str, answer: str, *, key: str | None = None,
                  enabled: bool = True) -> str | None:
    title, answer = title.strip(), answer.strip()
    if category not in CATEGORIES or not 3 <= len(title) <= 80 or not 3 <= len(answer) <= 2500:
        return None
    old = find_question(key, include_disabled=True) if key else None
    if key and (not old or old.category != category):
        return None
    if not key and len(catalog(category, include_disabled=True)) >= 30:
        return None
    key = key or "c_" + secrets.token_hex(6)
    session = get_session()
    try:
        row = session.query(SupportFAQ).filter_by(key=key).first()
        if row:
            row.title, row.answer, row.enabled = title, answer, enabled
        else:
            session.add(SupportFAQ(key=key, category=category, title=title, answer=answer, enabled=enabled))
        session.commit()
        return key
    finally:
        session.close()


def toggle_question(key: str, enabled: bool) -> bool:
    q = find_question(key, include_disabled=True)
    return bool(q and save_question(q.category, q.title, q.answer, key=key, enabled=enabled))


def remove_custom_question(key: str) -> bool:
    if not key.startswith("c_"):
        return False
    session = get_session()
    try:
        removed = session.query(SupportFAQ).filter_by(key=key).delete()
        session.commit()
        return bool(removed)
    finally:
        session.close()

def quota_text(user_id: int) -> str:
    info = private_quota.get_usage(user_id, personal_exempt=is_owner(user_id))
    if not info.enabled:
        return "الأسئلة الحرة متوقفة مؤقتًا، والأسئلة الجاهزة متاحة."
    if info.personal_exempt:
        return f"حساب المالك: الحد العام المتبقي {info.remaining} سؤال."
    if info.global_count >= info.global_limit:
        return "الحد العام للخاص خلص النهارده. الأسئلة الجاهزة مازالت متاحة."
    return f"الأسئلة الحرة المتبقية النهارده: <b>{info.remaining}</b> من {info.daily_limit}."


def home_rows(user_id: int) -> list:
    rows = [[("❓ أسئلة جاهزة", "s:faq"), ("✍️ اسأل بو", "s:ask")],
            [("📊 رصيدي اليوم", "s:quota")]]
    if can_access_panel(user_id):
        rows.append([("⚙️ لوحة الإدارة", "m:main")])
    return rows


async def show_home(message: Message):
    PENDING.pop(message.from_user.id, None)
    await message.answer(
        "👋 <b>أهلاً بيك، أنا بو — مساعد طالب علم</b>\n"
        "اختار سؤال جاهز مجانًا، أو اسألني عن حاجة في التطبيق بكلامك.\n\n"
        + quota_text(message.from_user.id),
        reply_markup=kb(home_rows(message.from_user.id)))


def student_menu_text(message: Message) -> bool:
    return bool(message.chat.type == "private" and message.text and normalize_arabic(message.text) in {
        "القائمه", "اسئله جاهزه", "الاسئله الجاهزه", "مساعد طالب علم", "الرجوع للقائمه"
    })


@router.message(Command("menu"), F.chat.type == "private")
@router.message(student_menu_text)
async def menu_cmd(message: Message):
    await show_home(message)


@router.callback_query(F.data.startswith("s:"))
async def student_callback(callback: CallbackQuery):
    chat = getattr(callback.message, "chat", None)
    uid = callback.from_user.id
    if not chat or chat.type != "private" or chat.id != uid:
        await callback.answer("افتح البوت في الخاص أولًا.", show_alert=True)
        return
    PENDING.pop(uid, None)
    data = callback.data
    if data == "s:home":
        text = "👋 <b>بو — مساعد طالب علم</b>\nاختار سؤال جاهز أو اكتب سؤالك.\n\n" + quota_text(uid)
        rows = home_rows(uid)
    elif data == "s:faq":
        text = "❓ <b>الأسئلة الجاهزة</b>\nاختار القسم اللي محتاج مساعدة فيه.\nالأسئلة دي مش بتستهلك رصيد الذكاء."
        rows = [[(label, f"s:cat:{key}")] for key, (label, _) in CATEGORIES.items()]
        rows.append([("« القائمة", "s:home")])
    elif data.startswith("s:cat:") and data[6:] in CATEGORIES:
        cat = data[6:]
        label = CATEGORIES[cat][0]
        items = catalog(cat)
        text = f"❓ <b>{html.escape(label)}</b>\nاختار سؤالك:" if items else "مفيش أسئلة في القسم ده دلوقتي."
        rows = [[(item.title, f"s:q:{item.key}")] for item in items]
        rows.append([("« الأقسام", "s:faq")])
    elif data.startswith("s:q:"):
        question = find_question(data[4:])
        if not question:
            await callback.answer("السؤال مش متاح دلوقتي.", show_alert=True)
            return
        text = f"<b>{html.escape(question.title)}</b>\n\n{html.escape(question.answer)}"
        rows = [[("✍️ سؤال تاني لبو", "s:ask")], [("« الأسئلة", f"s:cat:{question.category}"), ("⌂ القائمة", "s:home")]]
    elif data == "s:ask":
        text = "✍️ <b>اكتب سؤالك عن طالب علم</b>\nمثال: التراكمات مش بتتحسب، أعمل إيه؟\nتجنب كتابة كلمة السر أو بيانات حسابك.\n\n" + quota_text(uid)
        rows = [[("❓ الأسئلة الجاهزة", "s:faq")], [("« القائمة", "s:home")]]
    elif data == "s:quota":
        text = "📊 <b>رصيدك اليوم</b>\n" + quota_text(uid) + "\nبيتجدد كل يوم عند منتصف الليل بتوقيت القاهرة. الأسئلة الجاهزة بدون خصم."
        rows = [[("❓ أسئلة جاهزة", "s:faq"), ("« القائمة", "s:home")]]
    else:
        await callback.answer("السؤال أو القائمة غير متاحة.", show_alert=True)
        return
    try:
        await callback.message.edit_text(text, reply_markup=kb(rows))
    except TelegramBadRequest as error:
        if "message is not modified" not in str(error):
            raise
    await callback.answer()
