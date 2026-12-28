"""تحويل سؤال الاختبار (Poll) لنص يقدر الذكاء يقراه."""
from aiogram.types import Poll


def describe(poll: Poll) -> str:
    lines = [f"سؤال اختيارات: {poll.question}"]
    lines += [f"{number}) {option.text}" for number, option in enumerate(poll.options, 1)]
    if poll.correct_option_id is not None:
        lines.append(f"الإجابة المسجلة: {poll.correct_option_id + 1}) {poll.options[poll.correct_option_id].text}")
    if poll.explanation:
        lines.append(f"شرح السؤال: {poll.explanation}")
    return "\n".join(lines)
