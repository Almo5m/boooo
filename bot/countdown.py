"""عداد الأيام الباقية على الامتحانات."""
import datetime
import re
from zoneinfo import ZoneInfo

from database import get_session, ExamDate

CAIRO = ZoneInfo("Africa/Cairo")


def parse_date(text: str) -> datetime.date | None:
    """بيقبل 2027-06-12 أو 12/6/2027."""
    text = text.strip()
    iso = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    local = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if not iso and not local:
        return None
    year, month, day = map(int, iso.groups() if iso else reversed(local.groups()))
    try:
        return datetime.date(year, month, day)
    except ValueError:
        return None


def today() -> datetime.date:
    return datetime.datetime.now(CAIRO).date()


def set_date(chat_id: int, day: datetime.date):
    session = get_session()
    try:
        row = session.query(ExamDate).filter_by(chat_id=chat_id).first()
        if not row:
            row = ExamDate(chat_id=chat_id)
            session.add(row)
        row.day = datetime.datetime.combine(day, datetime.time())
        session.commit()
    finally:
        session.close()


def status_text(chat_id: int) -> str:
    session = get_session()
    try:
        row = session.query(ExamDate).filter_by(chat_id=chat_id).first()
        day = row.day.date() if row else None
    finally:
        session.close()
    if not day:
        return "ميعاد الامتحان لسه ماتحددش. المشرف يكتب: ميعاد الامتحان 12/6/2027"
    left = (day - today()).days
    if left < 0:
        return "الميعاد المتسجل عدّى. المشرف يحدّثه بـ: ميعاد الامتحان"
    if left == 0:
        return "📝 الامتحان النهارده. بالتوفيق يا أبطال!"
    return f"📅 فاضل <b>{left}</b> يوم على الامتحان ({day.day}/{day.month}/{day.year})."
