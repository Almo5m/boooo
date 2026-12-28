"""حالة الاختبار الشغال ونشر نتيجته."""
import html
import json
import logging

from aiogram.exceptions import TelegramAPIError

from database import get_session, Exam, ExamResult, ExamRun

MAX_RESULT_ROWS = 50


def start_run(chat_id: int, exam_id: int, title: str):
    session = get_session()
    try:
        session.query(ExamRun).filter_by(chat_id=chat_id).delete()
        session.add(ExamRun(chat_id=chat_id, exam_id=exam_id, title=title))
        session.commit()
    finally:
        session.close()


def update_run(chat_id: int, **values):
    session = get_session()
    try:
        session.query(ExamRun).filter_by(chat_id=chat_id).update(values)
        session.commit()
    finally:
        session.close()


def save_scores(chat_id: int, scores: dict):
    update_run(chat_id, scores=json.dumps(scores, ensure_ascii=False))


async def publish_results(bot, chat_id: int) -> bool:
    """بتسجل نتيجة الاختبار وتنشرها وتقفله. بترجع False لو محدش جاوب."""
    session = get_session()
    try:
        run = session.query(ExamRun).filter_by(chat_id=chat_id).first()
        if not run:
            return False
        ranked = sorted(json.loads(run.scores).items(), key=lambda item: -item[1]["score"])
        title, total = run.title, run.sent
        # الاختبار ممكن يكون اتمسح وهو شغال
        exam_id = run.exam_id if session.query(Exam).filter_by(id=run.exam_id).first() else None
        for user_id, row in ranked:
            session.add(ExamResult(
                exam_id=exam_id, chat_id=chat_id, user_id=int(user_id),
                user_name=row["name"], score=row["score"], total=total,
            ))
        session.delete(run)
        session.commit()
    finally:
        session.close()

    if not ranked:
        await bot.send_message(chat_id, "محدش جاوب على أي سؤال 😅")
        return False
    lines = [
        f"{i}. {html.escape(row['name'])}: {row['score']}/{total}"
        for i, (_, row) in enumerate(ranked[:MAX_RESULT_ROWS], 1)
    ]
    await bot.send_message(chat_id, f"🏆 <b>نتائج اختبار: {html.escape(title)}</b>\n\n" + "\n".join(lines))
    return True


async def recover_runs(bot):
    """اختبارات اتقطعت بإعادة تشغيل: ننشر اللي اتجاوب ونقفلها."""
    session = get_session()
    try:
        chat_ids = [run.chat_id for run in session.query(ExamRun).all()]
    finally:
        session.close()
    for chat_id in chat_ids:
        try:
            await bot.send_message(chat_id, "⚠️ الاختبار اتقطع عشان البوت أعاد التشغيل. دي نتيجة اللي اتجاوب:")
            await publish_results(bot, chat_id)
        except TelegramAPIError as error:
            logging.warning("exam recovery failed in %s: %s", chat_id, error)
