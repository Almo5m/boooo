import os
import datetime
from sqlalchemy import (
    create_engine, Column, Integer, BigInteger, String, Text, Boolean,
    DateTime, ForeignKey, UniqueConstraint
)
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./edubot.db")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()


class GroupSettings(Base):
    __tablename__ = "group_settings"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, unique=True, index=True)
    title = Column(String, default="")
    welcome_enabled = Column(Boolean, default=True)
    welcome_text = Column(Text, default="أهلاً بيك يا {name} في الجروب! 🎓\nمنور معانا في رحلة الثانوية العامة.")
    rules_text = Column(Text, default="١- الاحترام المتبادل.\n٢- ممنوع السبام والإعلانات.\n٣- الالتزام بموضوع الجروب (تعليمي فقط).")
    max_warnings = Column(Integer, default=3)
    lock_links = Column(Boolean, default=False)
    lock_forward = Column(Boolean, default=False)
    lock_stickers = Column(Boolean, default=False)


class BotUser(Base):
    __tablename__ = "bot_users"
    id = Column(Integer, primary_key=True)
    user_id = Column(BigInteger, unique=True, index=True)
    name = Column(String, default="")
    username = Column(String, default="")
    first_seen = Column(DateTime, default=datetime.datetime.utcnow)
    last_seen = Column(DateTime, default=datetime.datetime.utcnow)
    message_count = Column(Integer, default=0)


class ActivityLog(Base):
    __tablename__ = "activity_log"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, index=True)
    actor_id = Column(BigInteger)
    actor_name = Column(String, default="")
    action = Column(String)  # ban | unban | mute | unmute | kick | warn | reset_warns | pin | unpin | lock | unlock | filter_add | filter_del | note_add | note_del
    target_id = Column(BigInteger, nullable=True)
    target_name = Column(String, default="")
    details = Column(String, default="")
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class StudentPoints(Base):
    __tablename__ = "student_points"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, index=True)
    user_id = Column(BigInteger, index=True)
    name = Column(String, default="")
    points = Column(Integer, default=0)
    correct_answers = Column(Integer, default=0)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow)


class GroupLock(Base):
    """قفل مفعّل في جروب معين (روابط، صور، فويسات...). الأقفال القديمة الثلاثة لسه في GroupSettings."""
    __tablename__ = "group_locks"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, index=True)
    lock_type = Column(String)


class GroupVip(Base):
    """عضو "مميز": مستثنى من الأقفال والفلاتر في جروب معين."""
    __tablename__ = "group_vips"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, index=True)
    user_id = Column(BigInteger, index=True)
    name = Column(String, default="")


class AutoReply(Base):
    """رد تلقائي: لو الرسالة فيها الكلمة (trigger) البوت يرد بـ reply."""
    __tablename__ = "auto_replies"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, index=True)
    trigger = Column(String)
    reply = Column(Text)


class Admin(Base):
    __tablename__ = "admins"
    id = Column(Integer, primary_key=True)
    user_id = Column(BigInteger, unique=True, index=True)
    name = Column(String, default="")
    added_at = Column(DateTime, default=datetime.datetime.utcnow)


class Warning(Base):
    __tablename__ = "warnings"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, index=True)
    user_id = Column(BigInteger, index=True)
    reason = Column(String, default="")
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class FilterWord(Base):
    __tablename__ = "filter_words"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, index=True)
    trigger = Column(String)
    reply = Column(Text, default="")
    action = Column(String, default="delete")  # delete | delete_warn


class Note(Base):
    __tablename__ = "notes"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, index=True)
    keyword = Column(String, index=True)
    content = Column(Text)


class Subject(Base):
    __tablename__ = "subjects"
    id = Column(Integer, primary_key=True)
    name = Column(String, unique=True)
    questions = relationship("Question", back_populates="subject", cascade="all, delete-orphan")


class Question(Base):
    __tablename__ = "questions"
    id = Column(Integer, primary_key=True)
    subject_id = Column(Integer, ForeignKey("subjects.id"))
    text = Column(Text, nullable=False)
    options = Column(Text, nullable=False)  # JSON list as string
    correct_index = Column(Integer, nullable=False)
    explanation = Column(Text, default="")
    difficulty = Column(String, default="medium")  # easy|medium|hard
    subject = relationship("Subject", back_populates="questions")


class Exam(Base):
    __tablename__ = "exams"
    id = Column(Integer, primary_key=True)
    title = Column(String)
    subject_id = Column(Integer, ForeignKey("subjects.id"), nullable=True)
    question_ids = Column(Text, default="[]")  # JSON list
    time_per_question = Column(Integer, default=30)  # seconds
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class ExamResult(Base):
    __tablename__ = "exam_results"
    id = Column(Integer, primary_key=True)
    exam_id = Column(Integer, ForeignKey("exams.id"))
    chat_id = Column(BigInteger)
    user_id = Column(BigInteger)
    user_name = Column(String, default="")
    score = Column(Integer, default=0)
    total = Column(Integer, default=0)
    finished_at = Column(DateTime, default=datetime.datetime.utcnow)


class ScheduledMessage(Base):
    __tablename__ = "scheduled_messages"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, index=True)
    content = Column(Text)
    run_at = Column(DateTime, nullable=True)  # لمرة واحدة
    cron_expr = Column(String, nullable=True)  # لو متكررة (مثال: "0 18 * * *")
    is_active = Column(Boolean, default=True)
    pin = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


def _migrate_add_missing_columns():
    """
    ترقية بسيطة لقاعدة بيانات موجودة بالفعل: بتضيف أي عمود جديد اتضاف على
    الموديلات هنا (زي title) من غير ما تمسح أي بيانات قديمة.
    Base.metadata.create_all بيعمل الجداول الناقصة بس، مش الأعمدة الناقصة
    في جدول موجود، فالدالة دي بتغطي الفرق ده.
    """
    from sqlalchemy import inspect, text
    inspector = inspect(engine)
    for table in Base.metadata.sorted_tables:
        if table.name not in inspector.get_table_names():
            continue
        existing_cols = {c["name"] for c in inspector.get_columns(table.name)}
        for col in table.columns:
            if col.name in existing_cols:
                continue
            col_type = col.type.compile(engine.dialect)
            with engine.begin() as conn:
                conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {col.name} {col_type}'))


def init_db():
    Base.metadata.create_all(bind=engine)
    _migrate_add_missing_columns()


def get_session():
    return SessionLocal()


def log_action(chat_id, actor_id, actor_name, action, target_id=None, target_name="", details=""):
    """بتسجل أي عملية إدارية في سجل النشاط. بتفتح وتقفل الجلسة بنفسها عشان تُستخدم بسطر واحد من أي مكان."""
    session = get_session()
    try:
        session.add(ActivityLog(
            chat_id=chat_id, actor_id=actor_id, actor_name=actor_name or "",
            action=action, target_id=target_id, target_name=target_name or "", details=details or "",
        ))
        session.commit()
    finally:
        session.close()


class GroupFeature(Base):
    """ميزة اتغيّرت حالتها في جروب معين (الترحيب ليه عمود خاص في GroupSettings)."""
    __tablename__ = "group_features"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, index=True)
    name = Column(String)
    enabled = Column(Boolean, default=True)


class PendingCaptcha(Base):
    """عضو جديد لسه ماأكدش إنه مش بوت. متخزن عشان المهلة تفضل شغالة بعد إعادة التشغيل."""
    __tablename__ = "pending_captchas"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, index=True)
    user_id = Column(BigInteger, index=True)
    message_id = Column(BigInteger)
    expires_at = Column(DateTime)


class StudySession(Base):
    """جلسة مذاكرة شغالة في جروب (جلسة واحدة لكل جروب)."""
    __tablename__ = "study_sessions"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, unique=True, index=True)
    message_id = Column(BigInteger)
    starter_id = Column(BigInteger)
    phase = Column(String, default="study")  # study أو break
    ends_at = Column(DateTime)


class StudyMember(Base):
    __tablename__ = "study_members"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, index=True)
    user_id = Column(BigInteger)
    name = Column(String, default="")
    joined_at = Column(DateTime, default=datetime.datetime.utcnow)


class StudyLog(Base):
    """دقايق كل عضو في كل جلسة خلصت."""
    __tablename__ = "study_logs"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, index=True)
    user_id = Column(BigInteger)
    name = Column(String, default="")
    minutes = Column(Integer)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class ExamDate(Base):
    __tablename__ = "exam_dates"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, unique=True, index=True)
    day = Column(DateTime)


class ExamRun(Base):
    """اختبار شغال دلوقتي، متخزن عشان نتيجته ماتضيعش لو البوت أعاد التشغيل."""
    __tablename__ = "exam_runs"
    id = Column(Integer, primary_key=True)
    chat_id = Column(BigInteger, unique=True, index=True)
    exam_id = Column(Integer)
    title = Column(String)
    sent = Column(Integer, default=0)
    scores = Column(Text, default="{}")  # JSON: user_id -> {name, score}


class Mistake(Base):
    """سؤال طالب غلط فيه ولسه ماحلهوش صح. من غير مفاتيح أجنبية عشان حذف الأسئلة مايتعطلش."""
    __tablename__ = "mistakes"
    id = Column(Integer, primary_key=True)
    user_id = Column(BigInteger, index=True)
    question_id = Column(Integer)


class AdminAccess(Base):
    """Explicit delegable permissions; absent row = legacy full admin (never owner)."""
    __tablename__ = "admin_access"
    id = Column(Integer, primary_key=True)
    user_id = Column(BigInteger, unique=True, index=True, nullable=False)
    permissions = Column(Text, nullable=False, default="[]")


class BotSetting(Base):
    __tablename__ = "bot_settings"
    id = Column(Integer, primary_key=True)
    key = Column(String, unique=True, nullable=False)
    value = Column(String, nullable=False)


class PrivateUsage(Base):
    """Daily aggregate counters; user_id=0 is the total across private users."""
    __tablename__ = "private_usage"
    __table_args__ = (UniqueConstraint("day", "user_id", name="uq_private_usage_day_user"),)
    id = Column(Integer, primary_key=True)
    day = Column(String(10), index=True, nullable=False)
    user_id = Column(BigInteger, nullable=False)
    count = Column(Integer, nullable=False, default=0)


class SupportFAQ(Base):
    """Owner-edited static FAQ entries, including overrides of shipped defaults."""
    __tablename__ = "support_faq"
    id = Column(Integer, primary_key=True)
    key = Column(String, unique=True, nullable=False)
    category = Column(String, nullable=False)
    title = Column(String, nullable=False)
    answer = Column(Text, nullable=False)
    enabled = Column(Boolean, nullable=False, default=True)
