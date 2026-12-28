"""تنبيه المالك في الخاص لما يحصل خطأ، من غير محتوى رسايل أو مفاتيح."""
import html
import logging
import time
import traceback

from aiogram.exceptions import TelegramAPIError

from bot.bot import OWNER_IDS

REPEAT_AFTER_SECONDS = 600
_last_sent: dict[str, float] = {}


def _location(error: BaseException) -> str:
    frames = traceback.extract_tb(error.__traceback__)
    if not frames:
        return "غير معروف"
    frame = frames[-1]
    return f"{frame.filename.rsplit('/', 1)[-1]}:{frame.lineno} ({frame.name})"


async def notify_owners(bot, error: BaseException):
    # نوع الخطأ ومكانه بس: نص الخطأ ممكن يكون فيه توكن أو كلام الأعضاء
    key = f"{type(error).__name__} @ {_location(error)}"
    now = time.monotonic()
    if now - _last_sent.get(key, -REPEAT_AFTER_SECONDS) < REPEAT_AFTER_SECONDS:
        return
    _last_sent[key] = now
    for owner_id in OWNER_IDS:
        try:
            await bot.send_message(owner_id, f"⚠️ حصل خطأ في البوت:\n<code>{html.escape(key)}</code>")
        except TelegramAPIError:
            logging.warning("could not alert owner")
