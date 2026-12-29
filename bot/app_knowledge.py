"""Grounding محلي لمساعد طالب علم.

مصدر المعرفة: مرجع المستخدم 3.2.1، ومقاطع مختارة فقط في الاستدعاء.
البيانات الثابتة لا تشمل حالة الحساب أو الخدمة المباشرة. لا يتطلب embeddings/API.
"""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import logging
import re

from bot.text_utils import normalize_arabic

VERSION = "3.2.1 (بناء 7)، 29 ديسمبر 2026"
SOURCE = Path(__file__).with_name("knowledge_data") / "taleb_elm_v3.2.1.md"
MAX_CONTEXT_CHARS = 6000
MAX_TOPICS = 3

# Strong aliases are app-specific or fit an identifiable support topic.
# Weak aliases alone require an explicit app mention.
TOPICS = {
    "2": (("خريطة التطبيق", "مميزات التطبيق", "ايه التطبيق", "شرح التطبيق", "ازاي استخدم التطبيق"), ("اليوم", "المزيد", "واجهة")),
    "3": (("تسجيل الدخول", "تسجيل حساب", "نسيت كلمة المرور", "الباسورد", "كلمة السر", "تأكيد الايميل", "تغيير الشعبة", "تغيير الصف", "علمي لادبي", "بدون حساب", "حذف الحساب"), ("حساب", "ايميل", "بريد", "صف", "شعبة", "تسجيل", "دخول", "خروج")),
    "4": (("سجل المهام", "مهام اليوم", "اختصارات", "خطط مذاكرة جاهزة", "اضافة مهمة", "مهمة جديدة", "تذكير المهمة"), ("مهام", "مهمة", "تاسك", "تاسكات", "النهارده", "تمت")),
    "5": (("منهج جاهز", "اضافة مادة", "حذف مادة", "بانر الدروس", "استرجع المنهج", "اعادة المنهج", "تقدم الدروس", "دروس خاصة", "ضيف المنهج", "نظم المنهج", "غلاف المادة"), ("درس", "دروس", "منهج", "مادة", "مواد", "وحدة", "فروع")),
    "6": (("مواعيد المحاضرات", "ميعاد المحاضرة", "مواعيد الاونلاين", "مشاهدة المحاضرة", "فيديوهات المدرسين", "موعد ثابت للمحاضرة", "تأكيد المشاهدة"), ("محاضرة", "محاضرات", "اونلاين", "سنتر", "فيديوهات")),
    "7": (("جلسة مذاكرة مخططة", "موعد مهم", "جلسة في الجدول", "الجدول بيتحسب", "اضافة موعد"), ("جدول", "تقويم", "موعد", "جلسة")),
    "8": (("بومودورو", "بومودرو", "عداد مفتوح", "مؤقت المذاكرة", "سجل جلسات المذاكرة", "وقت المذاكرة بيتحسب", "خلفيات المؤقت", "تجاهل الجلسة"), ("عداد", "مؤقت", "تايمر", "جلسة", "خلفيات")),
    "9": (("تراكماتي", "تراكمات", "مراكم", "متراكم", "ورقة اللحاق", "احسب ورقتي", "مش هلحق", "تراكمات الدروس"), ("تراكم", "لحاق", "متراكمات", "متراكمة", "متراكمه")),
    "9.1": (("تراكمات المحاضرات", "مراكم محاضرات", "محاضرات متراكمة", "ورقة اللحاق", "احسب ورقتي", "سعة المحاضرات"), ("محاضرات", "محاضرة", "قديم", "اولويات", "توزيع", "اونلاين")),
    "9.2": (("تراكمات الواجبات", "مراكم واجبات", "واجبات متراكمة", "احسب واجباتي"), ("واجب", "واجبات", "تسليم", "قديم", "درجة")),
    "10": (("ميعاد التسليم الثابت", "تسجيل درجة", "درجة الواجب", "درجة الامتحان", "تسجيل الواجب", "اضافة واجب", "واجب جديد", "مش ظاهر انه متسلم", "سجل الواجبات", "سجل الامتحانات"), ("واجب", "واجبات", "درجات", "درجة", "امتحانات", "امتحان", "تسليم")),
    "11": (("ملخصاتنا", "ملخصات شخصية", "كانفا", "السبورة", "ارسم ملخص", "مفيش ملخصات", "ملخصات في مادة", "تصدير ملخص", "ملاحظات", "ملفات pdf", "ملفات محلية", "اقلام"), ("ملخص", "ملخصات", "ملاحظة", "ملفات", "رسم", "صور", "صوت")),
    "12": (("الستريك", "streak", "سماحية الستريك", "لوحة التصنيف", "الاحصائيات", "ساعات المذاكرة", "الانجازات", "وعي الطالب"), ("ترتيب", "تصنيف", "احصائيات", "انجاز", "انجازات", "وقت")),
    "13": (("منتدى الطلاب", "المنتدى", "منشور جديد", "سؤال منهج", "افضل اجابة", "تعليقات المنتدى"), ("منشور", "بوست", "تعليقات", "ابلاغ", "حظر")),
    "14": (("غرف المذاكرة", "رومات المذاكرة", "روم", "رومات", "غرفك", "اكتشف غرف", "ادخل بالكود", "دعواتي", "كود الغرفة", "كود الروم", "كود صاحبي", "كود الدعوة", "اكواد دعوة", "انشاء روم", "انضم للتجربة", "كود الوصول"), ("غرفة", "غرف", "دعوة", "دعوات", "اكواد", "كود", "مقعد", "تذاكر", "تجربة", "اشتراك", "سعر")),
    "15": (("صالة المذاكرة", "ادخل الصالة", "ارجع للصالة", "اخرج من الصالة", "عداد الروم", "وقت الصالة"), ("الصالة", "الحضور", "الخلفية", "جلسة", "وقت", "عداد", "بيقف", "قفلت", "قفل")),
    "16": (("مهامي اليومية", "مهام الغرفة", "مهام الروم", "تاسكات الروم", "مواعيد الغرفة"), ("مهام", "مهامي", "هدف", "مواعيد", "تاسكات")),
    "17": (("ترتيب الغرفة", "ترتيب الروم", "سجل مساهمتي", "تحديات الروم", "تحدي الغرفة", "تحديات", "الشارات", "ابطال الاسبوع"), ("تحدي", "مساهمة", "ترتيب", "شارات", "نقاط")),
    "18": (("محادثة الروم", "محادثة الغرفة", "دردشة الروم", "رسائل الروم", "ابلاغ عن رسالة", "مغادرة الروم"), ("محادثة", "اعلانات", "مثبتات", "ابلاغ", "حظر")),
    "19": (("الركن الديني", "اذكار", "أذكار الصباح", "سبحة الكترونية", "تسبيح"), ("ادعية", "سبحة", "دعاء")),
    "20": (("اشعارات", "تنبيهات دقيقة", "رفيق المذاكرة", "جرّب إشعار", "اشعار مش بيجي", "مش بتوصل الاشعارات", "رسايل تحفيزية", "اشعارات التحفيز", "سامسونج", "بطارية بدون قيود"), ("تنبيه", "تذكير", "اشعار", "بطارية", "هواوي", "هونر", "شاومي", "اوبو", "سامسونج")),
    "21": (("نسخة احتياطية", "نسخ احتياطي", "استعادة البيانات", "استعادة من نسخة", "نقل البيانات", "جهاز جديد", "موبايل جديد", "التابلت والموبايل", "مزامنة البيانات", "مش متزامن", "التطبيق ليس مثبتا", "تحديث التطبيق", "لازم احدث", "لازم تحديث", "مسح بيانات التطبيق", "حذف التطبيق", "الغاء التثبيت", "فورمات"), ("مزامنة", "استعادة", "تصدير", "استيراد", "json", "تابلت", "تحديث", "تحميل", "نسخة", "بيانات")),
    "22": (("شات بو", "بو داخل التطبيق", "خلصت الرسائل", "رصيد الرسائل", "كارت بو", "عدد رسايل بو", "حد الرسائل", "شخصية بو", "سجل المحادثات"), ("شات", "رصيد", "محادثات", "ذكاء")),
    "23": (("تواصل معنا", "موقع طالب علم", "رابط التطبيق", "لينك التطبيق", "تحميل تطبيق طالب علم", "شارك التطبيق", "الدعم الفني", "مشكلة في التطبيق", "سياسة الخصوصية"), ("الدعم", "رابط", "لينك", "تحميل", "مشكلة", "مساعدة")),
}
APP_MARKERS = ("طالب علم", "taleb elm", "taleb_elm", "الابلكيشن", "ابليكيشن", "التطبيق ده", "في الابليكشن")
APP_WORDS = {"التطبيق", "بالتطبيق", "للتطبيق", "والتطبيق", "تطبيقك", "تطبيقكم"}
ROOM_TOPICS = {"14", "15", "16", "17", "18"}
APP_FEATURES = ("تراكماتي", "ملخصاتنا", "مهامي اليومية", "صالة المذاكرة", "غرف المذاكرة",
                "رفيق المذاكرة", "النسخ الاحتياطي المحلي", "الستريك", "ورقة اللحاق", "كارت بو")


def _tokens(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"\w+", normalize_arabic(text)))


@lru_cache(maxsize=4096)
def _variants(token: str) -> frozenset[str]:
    result = {token}
    # يطابق «المحاضرات» و«بالمحاضرات» مع «محاضرات» دون تطابق أجزاء الكلمات.
    for prefix in ("بال", "وال", "فال", "كال", "لل", "ال"):
        if token.startswith(prefix) and len(token) - len(prefix) >= 3:
            result.add(token[len(prefix):])
    if len(token) >= 4 and token[0] in "وفب":
        core = token[1:]
        result.add(core)
        if core.startswith("ال") and len(core) >= 5:
            result.add(core[2:])
    return frozenset(result)


def _contains(tokens: tuple[str, ...], phrase: str) -> bool:
    wanted = _tokens(phrase)
    if not wanted or len(wanted) > len(tokens):
        return False
    variants = [_variants(word) for word in wanted]
    return any(all(_variants(tokens[i+j]) & word for j, word in enumerate(variants))
               for i in range(len(tokens) - len(wanted) + 1))


def _any(tokens: tuple[str, ...], phrases: tuple[str, ...]) -> bool:
    return any(_contains(tokens, phrase) for phrase in phrases)


def explicit_app_question(text: str) -> bool:
    tokens = _tokens(text)
    return bool(set(tokens) & APP_WORDS) or _any(tokens, APP_MARKERS)


def app_support_scope(text: str) -> bool:
    """App-specific features are not commands for the Telegram group."""
    return explicit_app_question(text) or _any(_tokens(text), APP_FEATURES)


@dataclass(frozen=True)
class Section:
    title: str
    body: str


@lru_cache(maxsize=1)
def _sections() -> dict[str, Section]:
    """Read only numbered student-facing sections; never developer appendix."""
    try:
        raw = SOURCE.read_text(encoding="utf-8")
    except OSError:
        logging.warning("Taleb Elm knowledge file unavailable")
        return {}
    # Defensive stop even if a maintainer accidentally appends internal notes.
    raw = re.split(r"^# ملحق", raw, maxsplit=1, flags=re.M)[0]
    heading = re.compile(r"^#{2,3}\s+(\d+(?:\.\d+)?)\.?\s+([^\n]+)$", re.M)
    matches = list(heading.finditer(raw))
    sections = {}
    for i, match in enumerate(matches):
        key = match.group(1)
        if key not in TOPICS:
            continue
        end = matches[i+1].start() if i+1 < len(matches) else len(raw)
        sections[key] = Section(match.group(2).strip(), raw[match.end():end].strip())
    return sections


def _rank(tokens: tuple[str, ...], *, explicit: bool) -> list[tuple[str, int]]:
    scores = {}
    for key, (strong, weak) in TOPICS.items():
        strong_hits = sum(_contains(tokens, term) for term in strong)
        weak_hits = sum(_contains(tokens, term) for term in weak)
        score = min(strong_hits * 5, 15) + min(weak_hits * 2, 6)
        if score >= (2 if explicit else 5):
            scores[key] = score
    # Distinguish sections sharing generic vocabulary (app room vs. personal).
    room = "14" in scores and scores["14"] >= 5
    if room:
        for key in ROOM_TOPICS - {"14"}:
            if key in scores:
                scores[key] += 3
            elif any(_contains(tokens, term) for term in TOPICS[key][1]):
                scores[key] = 5
    else:
        for key in ROOM_TOPICS - {"14"}:
            if scores.get(key, 0) < 5:
                scores.pop(key, None)
    backlog = any(scores.get(key, 0) >= 5 for key in ("9", "9.1", "9.2"))
    if not backlog:
        for key in ("9", "9.1", "9.2"):
            scores.pop(key, None)
    else:
        if _any(tokens, ("محاضرات", "محاضرة", "ورقة اللحاق")):
            scores["9.1"] = scores.get("9.1", 0) + 7
        if _any(tokens, ("واجبات", "واجب", "احسب واجباتي")):
            scores["9.2"] = scores.get("9.2", 0) + 7
        scores.setdefault("9", 5)
    return sorted(scores.items(), key=lambda pair: -pair[1])


@dataclass(frozen=True)
class Knowledge:
    topic_ids: tuple[str, ...] = ()
    context: str = ""


def select_knowledge(question: str, *, quoted: str = "", previous: str = "") -> Knowledge:
    current = _tokens(question[:1500])
    explicit = explicit_app_question(question)
    ranked = _rank(current, explicit=explicit)
    # Combine section aliases with structured FAQ intents so colloquial wording
    # can still find the exact section, without treating a fallback as authorized.
    known_scores = dict(ranked)
    for faq in _matching_faqs(question, for_retrieval=True):
        for key in FAQ_TOPICS.get(faq.key, ()):
            known_scores[key] = max(known_scores.get(key, 0), 12)
    ranked = sorted(known_scores.items(), key=lambda pair: -pair[1])
    # Previous user text/quote is used for retrieval only for a brief ambiguous follow-up.
    # Never put student-provided text into the system knowledge.
    followup = len(current) <= 12 and _any(current, ("فين", "ازاي", "طب", "دي", "ده", "كده", "مش فاهم", "وبعدين", "يعني ايه", "اعمل ايه"))
    if not ranked and followup:
        for context in (quoted, previous):
            if context:
                ranked = _rank(_tokens(context[:1500]), explicit=explicit_app_question(context))
                if ranked:
                    break
    if not ranked and explicit:
        ranked = [("2", 5)]
    if not ranked:
        return Knowledge()
    sections = _sections()
    selected, excerpts, size = [], [], 0
    for key, score in ranked:
        if key not in sections or len(selected) >= MAX_TOPICS:
            continue
        if selected and score < max(2, ranked[0][1] // 3):
            continue
        section = sections[key]
        excerpt = f"## {section.title}\n{section.body}"
        if size + len(excerpt) + 2 > MAX_CONTEXT_CHARS:
            continue
        selected.append(key)
        excerpts.append(excerpt)
        size += len(excerpt) + 2
    return Knowledge(tuple(selected), "\n\n".join(excerpts))


# Direct offline answers for well-defined intents, based only on documented behavior.
# Each entry requires all groups (any phrase within each group).
@dataclass(frozen=True)
class FAQ:
    key: str
    groups: tuple[tuple[str, ...], ...]
    answer: str
    explicit: bool = False


FAQS = (
    FAQ("room_payment", (("روم", "رومات", "غرفة", "غرف المذاكرة"), ("سعر", "بكام", "اشتراك", "ادفع", "دفع", "شراء")),
        "سعر الروم وإتاحته وطرق الانضمام بتتغير حسب حالة الخدمة. افتح المزيد ← غرف المذاكرة وشوف الخيارات اللي ظاهرة لحسابك، أو المزيد ← تواصل معنا. ماقدرش أؤكد سعر أو طريقة دفع مش ظاهرة رسميًا."),
    FAQ("room_code", (("روم", "رومات", "غرفة", "غرف المذاكرة", "كود صاحبي", "كود الدعوة", "اكواد دعوة", "دعواتي"), ("كود", "اكواد", "دعوة", "دعوات", "ادخل بالكود")),
        "في طالب علم كود فتح قسم الغرف مختلف عن كود الانضمام لروم معين، والكود لشخص واحد ومرة واحدة. افتح المزيد ← غرف المذاكرة ← ادخل بالكود. لو فتح القسم بس، اختار روم متاح من اكتشف غرف. لو الكود مرفوض اتأكد من صحته وحالته وتواصل مع الإدارة لو المشكلة مستمرة. ماتنشرش الكود في الجروب."),
    FAQ("room_timer", (("روم", "رومات", "غرفة", "صالة المذاكرة"), ("عداد", "وقت", "خلفية", "الصالة", "قفل", "بيوقف")),
        "وقت صالة المذاكرة في الروم محسوب أثناء وجودك في الصالة والتطبيق مفتوح. لو خرجت أو قفلت التطبيق الوقت بيقف؛ لما ترجع اضغط ارجع للصالة أو ادخل الصالة. ده مختلف عن المؤقت الشخصي اللي ممكن يستمر في الخلفية حسب إعدادات الجهاز."),
    FAQ("room_tasks", (("روم", "رومات", "غرفة"), ("مهام", "مهامي", "تاسكات", "مهامي اليومية")),
        "افتح الروم ← المهام ← مهامي اليومية، واكتب أهدافك وعدّلها أو علّمها تم. زملاؤك بيشوفوا عدد المهام المنجزة مش عناوين مهامك الشخصية. مهام الغرفة منفصلة عن مهامك اليومية وعن مهام تاب اليوم."),
    FAQ("room_challenge", (("روم", "رومات", "غرفة", "تحدي الغرفة"), ("تحديات", "تحدي", "مساهمتي", "مساهمة")),
        "تحديات الروم هدف جماعي مش مطلوب من كل طالب ينفّذ العدد كله. افتح الترتيب ← التحدي ← سجّل مساهمتي، وسجّل اللي عملته فعلًا. حالة التحدي والهدف والمدة بتتحدد حسب الغرفة."),
    FAQ("restore", (("استعادة", "استرجاع", "ارجع بياناتي"), ("نسخة", "احتياطي", "json", "بيانات")),
        "من المزيد ← نسخ احتياطي محلي ← استعادة من نسخة احتياطية، واختار ملف JSON. مهم: الاستعادة بتستبدل بيانات الجهاز المستهدف مش بتدمجها، فاعمل نسخة من بياناته الحالية الأول. الصور والـPDF والتسجيلات الصوتية احفظها بشكل منفصل."),
    FAQ("transfer", (("مزامنة", "نقل البيانات", "نسخة احتياطية", "نسخ احتياطي", "جهاز جديد", "موبايل جديد", "تابلت", "التابلت والموبايل", "مش متزامن"),),
        "تسجيل الدخول مش بيزامن كل بيانات المذاكرة. من المزيد ← نسخ احتياطي محلي ← تصدير نسخة احتياطية، احفظ ملف JSON في مكان آمن. انقله للجهاز التاني واستعده بعد ما تحفظ بيانات الجهاز المستهدف؛ الاستعادة بتستبدلها. الصور والملفات والصوت محتاجين نقل منفصل.",
        explicit=True),
    FAQ("update", (("التطبيق ليس مثبتا", "مش راضي يتثبت", "تحديث التطبيق", "لازم احدث", "احذف التطبيق", "فورمات", "الغاء التثبيت"),),
        "ماتحذفش طالب علم أو تمسح بياناته قبل عمل نسخة احتياطية من المزيد ← نسخ احتياطي محلي، وحفظ الصور والملفات منفصلة. حدّث من نفس المصدر الرسمي اللي ثبت منه التطبيق. لو المشكلة مستمرة ابعت للدعم نوع الموبايل والإصدار ورسالة الخطأ من المزيد ← تواصل معنا."),
    FAQ("backlog_homework", (("تراكماتي", "تراكمات", "مراكم", "متراكم", "متراكمة", "احسب واجباتي"), ("واجبات", "واجب")),
        "من المزيد ← تراكماتي ← تراكمات الواجبات، اكتب عدد الواجبات القديمة لكل مادة، ومواعيد التسليم الثابتة لو موجودة، وعدد الواجبات الواقعي لكل يوم. اضغط احسب واجباتي. لما تسلّم الواجب سجّل درجتك الحقيقية والدرجة الكلية علشان يتأكد التسليم."),
    FAQ("backlog_lectures", (("تراكماتي", "تراكمات", "مراكم", "متراكم", "متراكمة", "ورقة اللحاق"), ("محاضرات", "محاضرة", "ورقة اللحاق")),
        "ابدأ من المواد واضبط مواعيد المحاضرات الأونلاين. بعد كده المزيد ← تراكماتي ← تراكمات المحاضرات، سجّل عدد المتراكم القديم لكل مادة، الأولويات وعدد المحاضرات المناسب لكل يوم، واضغط احسب ورقتي. لو الجديد أسبوعيًا أكتر من قدرتك، المتراكم مش هيخلص بالمعدل ده؛ عدّل الخطة بشكل واقعي."),
    FAQ("grade", (("واجب", "واجبات"), ("درجة", "متسلم", "تسليم", "خلصت", "حليت")),
        "في النسخة المرجعية تسجيل الدرجة الحقيقية والدرجة الكلية هو تأكيد تسليم الواجب. افتح المواد ← المادة ← الواجبات، واختار الواجب وسجّل الدرجة. لو مش عارف الدرجة لسه استنى، ماتسجلش درجة تخمينية.", explicit=True),
    FAQ("fixed_homework", (("واجب", "واجبات"), ("ثابت", "اسبوعي", "ميعاد ثابت", "ميعاد التسليم الثابت")),
        "المواد ← اختار المادة ← الواجبات ← ميعاد التسليم الثابت ← إضافة ميعاد. اختار يوم وساعة التسليم الأسبوعي؛ التطبيق ينشئ واجبًا وتذكيرًا بتسجيل الدرجة."),
    FAQ("curriculum", (("منهج", "دروس"), ("تقدم", "قديم", "يضيع", "استرجع", "اعادة المنهج", "ضيف", "نظم", "يمسح")),
        "من صفحة المادة اضغط بانر الدروس. استخدم ضيف أو نظّم أو استرجع لتحديث المنهج المناسب من غير ما تبدأ من الصفر. خلي بالك: إعادة المنهج من الأول بتمسح التقدم والمحتوى الخاص في النطاق المختار؛ اعمل نسخة احتياطية قبل أي إجراء مؤثر.", explicit=True),
    FAQ("notifications", (("اشعارات", "اشعار", "تنبيه", "رسالة تحفيزية", "رسايل تحفيزية"), ("مش بتوصل", "مش بيجي", "مش بيجيل", "مش شغالة", "التطبيق مقفول", "مش بتجي", "سامسونج", "هونر", "موبايل", "مشكلة")),
        "اتأكد من المزيد ← إعدادات الإشعارات إن التذكير شغال ووقته مضبوط، واضغط جرّب إشعار دلوقتي. من إعدادات الموبايل ← التطبيقات ← طالب علم: اسمح بالإشعارات، والتنبيهات الدقيقة لو مطلوبة، واختار البطارية غير مقيّدة لو الجهاز بيأخر الإشعارات. في سامسونج راجع تطبيقات النوم. أسماء الإعدادات بتختلف حسب الجهاز."),
    FAQ("password", (("نسيت كلمة المرور", "نسيت الباسورد", "نسيت كلمة السر", "استعادة كلمة المرور"),),
        "من شاشة الدخول اضغط نسيت كلمة المرور؟ واكتب إيميل حسابك، وافتح رابط الاستعادة اللي هيوصلك. لو مش ظاهر شوف البريد غير المرغوب. ماتشاركش كلمة السر أو كود التحقق مع أي حد.", explicit=True),
    FAQ("grade_change", (("صف", "شعبة", "علمي", "ادبي", "نظام"), ("تغيير", "اغير", "اغيّر", "حول", "غلط", "تعديل")),
        "الصف والنظام والشعبة بيتحددوا وقت الإعداد الأول، وتغييرهم في الحساب بيتم عن طريق الإدارة. من المزيد ← تواصل معنا، وضّح الطلب. تعديل المواد الشخصية لوحده مش بيغيّر صفك في المجتمع.", explicit=True),
    FAQ("summary", (("ملخصاتنا",), ("مش ظاهرة", "مفيش", "فين", "ازاي", "افتح", "مادة")),
        "ملخصاتنا هي محتوى فريق طالب علم، مش الملخصات الشخصية. افتح المواد ← المادة المرتبطة بالمنهج ← ملخصاتنا، واتأكد من الحساب والاتصال. توفر الشرح والملفات بيعتمد على اللي الفريق نشره لكل مادة."),
    FAQ("limits", (("شات بو", "رصيد الرسائل", "خلصت الرسائل", "حد الرسائل", "رسايل بو"),),
        "شات بو داخل التطبيق محتاج حساب وإنترنت وتفعيل، وحد الرسائل بيتغير حسب الحساب وحالة الخدمة. راجع الرصيد والسبب الظاهر في التطبيق؛ ماقدرش أعرف رصيدك الحالي أو أوعدك برقم ثابت. لو المشكلة مستمرة، المزيد ← تواصل معنا."),
    FAQ("support", (("تواصل معنا", "الدعم الفني", "موقع طالب علم", "رابط التطبيق", "لينك التطبيق"),),
        "من المزيد ← تواصل معنا هتلاقي قنوات الدعم الرسمية المتاحة. ولتحميل التطبيق استخدم الرابط الرسمي من المزيد ← شارك التطبيق أو موقع طالب علم: https://almo5m.github.io/taleb-elm-site/ ."),
)


FAQ_TOPICS = {
    "room_payment": ("14",), "room_code": ("14",), "room_timer": ("15",),
    "room_tasks": ("16",), "room_challenge": ("17",), "restore": ("21",),
    "transfer": ("21",), "update": ("21",), "backlog_homework": ("9.2",),
    "backlog_lectures": ("9.1",), "grade": ("10",), "fixed_homework": ("10",),
    "curriculum": ("5",), "notifications": ("20",), "password": ("3",),
    "grade_change": ("3",), "summary": ("11",), "limits": ("22",), "support": ("23",),
}


def _matching_faqs(question: str, *, for_retrieval: bool = False) -> list[FAQ]:
    tokens = _tokens(question[:1500])
    explicit = explicit_app_question(question)
    if not explicit and _any(tokens, ("تليجرام", "telegram", "بوت تليجرام", "البوت في الجروب")):
        return []
    return [faq for faq in FAQS if (for_retrieval or explicit or not faq.explicit) and
            all(_any(tokens, terms) for terms in faq.groups)]


def offline_answer(question: str) -> str | None:
    """Only match current user text; never use a quoted/historical request as an intent."""
    matches = _matching_faqs(question)
    if not matches:
        return None
    # Specific deadline queries must beat generic homework completion rules.
    priority = {"fixed_homework": 1, "restore": 1, "backlog_homework": 1, "backlog_lectures": 1}
    best = max(matches, key=lambda item: (len(item.groups), priority.get(item.key, 0), -FAQS.index(item)))
    return best.answer
