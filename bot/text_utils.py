import re

_DIACRITICS_RE = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_LETTER_VARIANTS = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ة": "ه", "ى": "ي"})


def normalize_arabic(text: str) -> str:
    """توحيد شكل النص العربي: من غير تشكيل، وبنفس شكل الألف والتاء المربوطة."""
    text = _DIACRITICS_RE.sub("", text or "").translate(_LETTER_VARIANTS)
    return re.sub(r"\s+", " ", text).strip().lower()


def contains_phrase(text: str, phrase: str) -> bool:
    """True لو العبارة موجودة ككلمة كاملة، مش جزء من كلمة تانية ("بو" مش جوه "اسبوع")."""
    needle = normalize_arabic(phrase)
    if not needle:
        return False
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", normalize_arabic(text)) is not None
