import html
from aiogram import Router
from aiogram.types import ChatMemberUpdated, User
from database import get_session, GroupSettings
from bot import captcha, features, locks
from bot.permissions import is_exempt

router = Router()


def get_or_create_settings(session, chat_id: int) -> GroupSettings:
    s = session.query(GroupSettings).filter_by(chat_id=chat_id).first()
    if not s:
        s = GroupSettings(chat_id=chat_id)
        session.add(s)
        session.commit()
        session.refresh(s)
    return s


@router.chat_member()
async def on_member_join(event: ChatMemberUpdated):
    old = event.old_chat_member.status
    new = event.new_chat_member.status
    if not (old in ("left", "kicked") and new in ("member",)):
        return

    joined = event.new_chat_member.user

    # قفل البوتات: أي بوت يتضاف من عضو عادي بيتطرد فورًا
    if joined.is_bot and locks.is_locked(event.chat.id, "bots"):
        adder = event.from_user
        if adder and adder.id != joined.id and not await is_exempt(event.bot, event.chat.id, adder.id):
            try:
                await event.bot.ban_chat_member(event.chat.id, joined.id)
            except Exception:
                pass
            return

    if not joined.is_bot and features.is_enabled(event.chat.id, "captcha"):
        adder = event.from_user
        added_by_admin = bool(adder) and adder.id != joined.id and await is_exempt(event.bot, event.chat.id, adder.id)
        # الترحيب بيتبعت بعد ما يعدّي التحقق
        if not added_by_admin and await captcha.start(event.bot, event.chat.id, joined):
            return

    await send_welcome(event.bot, event.chat.id, joined)


async def send_welcome(bot, chat_id: int, user: User):
    session = get_session()
    try:
        settings = get_or_create_settings(session, chat_id)
        if not settings.welcome_enabled:
            return
        text = settings.welcome_text
        for placeholder in ("{name}", "{الاسم}"):
            text = text.replace(placeholder, html.escape(user.full_name))
    finally:
        session.close()
    await bot.send_message(chat_id, text)
