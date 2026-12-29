"""Durable daily private-AI quotas in SQLite/PostgreSQL (Cairo calendar day)."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from database import BotSetting, PrivateUsage, get_session

CAIRO = ZoneInfo("Africa/Cairo")
DEFAULTS = {
    "private_enabled": 1, "private_daily_limit": 5, "private_global_limit": 200,
    "private_max_chars": 1000, "private_support_only": 1,
}
RANGES = {
    "private_enabled": (0, 1), "private_daily_limit": (1, 100),
    "private_global_limit": (1, 10000), "private_max_chars": (100, 2000),
    "private_support_only": (0, 1),
}
LABELS = {
    "private_enabled": "الأسئلة الحرة",
    "private_daily_limit": "حد الأسئلة لكل طالب يوميًا",
    "private_global_limit": "الحد اليومي العام للخاص",
    "private_max_chars": "الحد الأقصى لطول السؤال",
    "private_support_only": "التركيز على دعم التطبيق",
}


def today() -> str:
    return datetime.now(CAIRO).date().isoformat()


@dataclass(frozen=True)
class Settings:
    enabled: bool
    daily_limit: int
    global_limit: int
    max_chars: int
    support_only: bool


def get_settings() -> Settings:
    session = get_session()
    try:
        values = dict(DEFAULTS)
        for row in session.query(BotSetting).filter(BotSetting.key.in_(DEFAULTS)).all():
            try:
                value = int(row.value)
                low, high = RANGES[row.key]
                if low <= value <= high:
                    values[row.key] = value
            except (ValueError, TypeError):
                continue
        return Settings(bool(values["private_enabled"]), values["private_daily_limit"],
                        values["private_global_limit"], values["private_max_chars"],
                        bool(values["private_support_only"]))
    finally:
        session.close()


def set_setting(key: str, value: int) -> bool:
    if key not in RANGES or not isinstance(value, int) or isinstance(value, bool):
        return False
    low, high = RANGES[key]
    if not low <= value <= high:
        return False
    session = get_session()
    try:
        row = session.query(BotSetting).filter_by(key=key).first()
        if row:
            row.value = str(value)
        else:
            session.add(BotSetting(key=key, value=str(value)))
        session.commit()
        return True
    finally:
        session.close()


@dataclass(frozen=True)
class Usage:
    user_count: int
    global_count: int
    daily_limit: int
    global_limit: int
    personal_exempt: bool
    enabled: bool

    @property
    def remaining(self) -> int:
        global_left = max(0, self.global_limit - self.global_count)
        if self.personal_exempt:
            return global_left
        return min(global_left, max(0, self.daily_limit - self.user_count))


def get_usage(user_id: int, *, personal_exempt: bool = False) -> Usage:
    settings = get_settings()
    session = get_session()
    try:
        rows = session.query(PrivateUsage).filter(
            PrivateUsage.day == today(), PrivateUsage.user_id.in_((0, user_id))).all()
        counts = {r.user_id: r.count for r in rows}
        return Usage(counts.get(user_id, 0), counts.get(0, 0), settings.daily_limit,
                     settings.global_limit, personal_exempt, settings.enabled)
    finally:
        session.close()


def summary() -> tuple[int, int]:
    session = get_session()
    try:
        day = today()
        global_row = session.query(PrivateUsage).filter_by(day=day, user_id=0).first()
        users = session.query(PrivateUsage).filter(PrivateUsage.day == day, PrivateUsage.user_id != 0,
                                                  PrivateUsage.count > 0).count()
        return global_row.count if global_row else 0, users
    finally:
        session.close()


def reserve(user_id: int, *, personal_exempt: bool = False) -> str:
    """Reserve before calling AI. Non-OK leaves both counters unchanged.
    Global row first makes concurrent requests serialize on the hard shared cap.
    """
    if user_id <= 0:
        return "invalid"
    settings = get_settings()
    if not settings.enabled:
        return "disabled"
    session = get_session()
    day = today()
    try:
        dialect = session.get_bind().dialect.name
        insert = sqlite_insert if dialect == "sqlite" else postgres_insert if dialect == "postgresql" else None
        if insert is None:
            return "unavailable"  # fail closed; supported deployment DBs have an atomic upsert
        for uid in (0, user_id):
            statement = insert(PrivateUsage).values(day=day, user_id=uid, count=0)
            session.execute(statement.on_conflict_do_nothing(index_elements=["day", "user_id"]))
        global_update = session.execute(update(PrivateUsage).where(
            PrivateUsage.day == day, PrivateUsage.user_id == 0,
            PrivateUsage.count < settings.global_limit
        ).values(count=PrivateUsage.count + 1))
        if global_update.rowcount != 1:
            session.rollback()
            return "global"
        conditions = [PrivateUsage.day == day, PrivateUsage.user_id == user_id]
        if not personal_exempt:
            conditions.append(PrivateUsage.count < settings.daily_limit)
        user_update = session.execute(update(PrivateUsage).where(*conditions).values(count=PrivateUsage.count + 1))
        if user_update.rowcount != 1:
            session.rollback()
            return "user"
        session.commit()
        return "ok"
    except Exception:
        session.rollback()
        return "unavailable"
    finally:
        session.close()


def prune_old_usage():
    cutoff = (datetime.now(CAIRO).date() - timedelta(days=35)).isoformat()
    session = get_session()
    try:
        session.query(PrivateUsage).filter(PrivateUsage.day < cutoff).delete(synchronize_session=False)
        session.commit()
    finally:
        session.close()
