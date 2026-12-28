"""مراجعة الأخطاء في الخاص: الأسئلة اللي الطالب غلط فيها، سؤال ورا سؤال."""
from aiogram import Router, Bot
from aiogram.types import Message, PollAnswer

from database import get_session, Question
from bot import question_bank
from bot.text_utils import normalize_arabic

router = Router()

REVIEW_SIZE = 10
_queues: dict[int, list[int]] = {}
_polls: dict[str, dict] = {}


def is_review_command(message: Message) -> bool:
    return bool(message.text) and normalize_arabic(message.text) == "اخطائي"


async def send_next(bot: Bot, user_id: int):
    queue = _queues.get(user_id, [])
    while queue:
        question_id = queue.pop(0)
        session = get_session()
        try:
            question = session.query(Question).filter_by(id=question_id).first()
            if not question:
                continue
            options, correct = question_bank.shuffled_options(question)
            text, explanation = question.text, question.explanation or ""
        finally:
            session.close()
        sent = await bot.send_poll(
            chat_id=user_id, question=text[:290], options=[o[:100] for o in options], type="quiz",
            correct_option_id=correct, is_anonymous=False, explanation=explanation[:190],
        )
        _polls[sent.poll.id] = {"user_id": user_id, "question_id": question_id, "correct": correct}
        return
    _queues.pop(user_id, None)
    left = len(question_bank.mistake_ids(user_id, 1000))
    await bot.send_message(
        user_id, f"خلصت المراجعة 👏 لسه عندك {left} سؤال، اكتب أخطائي تاني." if left else "خلصت كل أخطائك 👏"
    )


@router.message(is_review_command)
async def start_review(message: Message):
    if message.chat.type != "private":
        await message.reply("ابعتلي \"أخطائي\" في الخاص عشان تراجعها براحتك.")
        return
    user_id = message.from_user.id
    ids = question_bank.mistake_ids(user_id, REVIEW_SIZE)
    if not ids:
        await message.answer("مفيش أخطاء متسجلة عندك 👌")
        return
    for poll_id in [key for key, info in _polls.items() if info["user_id"] == user_id]:
        del _polls[poll_id]
    _queues[user_id] = ids
    await send_next(message.bot, user_id)


@router.poll_answer(lambda answer: answer.poll_id in _polls)
async def review_answer(answer: PollAnswer):
    info = _polls.pop(answer.poll_id)
    correct = bool(answer.option_ids) and answer.option_ids[0] == info["correct"]
    question_bank.record_answer(info["user_id"], info["question_id"], correct)
    await send_next(answer.bot, info["user_id"])
