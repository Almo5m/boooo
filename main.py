import asyncio
from dotenv import load_dotenv

from database import init_db
from bot.bot import bot, dp
from bot.handlers import (
    general, welcome, dm_group_features, dm_control, arabic_commands, info, quiz, schedule_cmds,
    filters, extras, study, auto_replies, ai_chat, guard,
)
from bot.middlewares import GroupRegistrationMiddleware, LockEnforcerMiddleware
from bot.captcha import load_pending
from bot.study import load_sessions
from scheduler import scheduler, load_all_scheduled

load_dotenv()

# بتسجل أي جروب فورًا في قاعدة البيانات قبل أي هاندلر تاني - عشان يظهر في قوائم لوحة الخاص
# حتى لو أول رسالة كانت سلام أو سؤال اتلقطت من الذكاء الاصطناعي مباشرة
dp.message.outer_middleware(GroupRegistrationMiddleware())

# بتطبّق أقفال الجروب (روابط، صور، تكرار...) على كل رسالة قبل أي هاندلر. لازم تيجي بعد التسجيل.
dp.message.outer_middleware(LockEnforcerMiddleware())

# الترتيب مهم: أول هاندلر فلتره ينجح بياخد الرسالة.
# أوامر الخاص والجروب الأول، بعدها الردود التلقائية، وبعدها الذكاء الاصطناعي لأنه بيمسك أي سؤال أو سلام.
for module in (
    general, welcome, dm_group_features, dm_control, arabic_commands, info, quiz,
    schedule_cmds, filters, extras, study, auto_replies, ai_chat, guard,
):
    dp.include_router(module.router)


async def main():
    init_db()
    load_all_scheduled(bot)
    load_pending(bot)
    load_sessions(bot)
    scheduler.start()

    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
