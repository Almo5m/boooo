"""اختيار الأسئلة وخلطها، وتسجيل أخطاء كل طالب."""
import json
import random

from database import get_session, Mistake, Question, Subject
from bot.text_utils import normalize_arabic

# اختيارات معناها مربوط بمكانها، فمابنخلطش السؤال اللي فيه واحد منها
_ORDER_DEPENDENT = ("ما سبق", "الاجابتين", "الاختيارين", "أ و ب", "ا و ب", "a و b")


def shuffled_options(question: Question) -> tuple[list[str], int]:
    """(الاختيارات بترتيب عشوائي، مكان الإجابة الصح الجديد)."""
    options = json.loads(question.options)
    order = list(range(len(options)))
    if not any(marker in normalize_arabic(option) for option in options for marker in map(normalize_arabic, _ORDER_DEPENDENT)):
        random.shuffle(order)
    return [options[i] for i in order], order.index(question.correct_index)


def find_subject(session, name: str) -> Subject | None:
    wanted = normalize_arabic(name)
    return next((s for s in session.query(Subject).all() if normalize_arabic(s.name) == wanted), None)


def random_questions(session, subject_id: int, count: int) -> list[Question]:
    questions = session.query(Question).filter_by(subject_id=subject_id).all()
    return random.sample(questions, min(count, len(questions)))


def record_answer(user_id: int, question_id: int, correct: bool):
    session = get_session()
    try:
        rows = session.query(Mistake).filter_by(user_id=user_id, question_id=question_id)
        if correct:
            rows.delete()
        elif not rows.first():
            session.add(Mistake(user_id=user_id, question_id=question_id))
        session.commit()
    finally:
        session.close()


def mistake_ids(user_id: int, limit: int) -> list[int]:
    """أرقام الأسئلة اللي لسه موجودة في البنك، الأقدم الأول."""
    session = get_session()
    try:
        rows = (
            session.query(Mistake.question_id)
            .join(Question, Question.id == Mistake.question_id)
            .filter(Mistake.user_id == user_id)
            .order_by(Mistake.id).limit(limit).all()
        )
        return [row.question_id for row in rows]
    finally:
        session.close()
