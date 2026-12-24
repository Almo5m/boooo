import html
from aiogram import Router
from aiogram.types import ChatMemberUpdated, Message
from database import get_session, GroupSettings
from bot import locks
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

    session = get_session()
    try:
        settings = get_or_create_settings(session, event.chat.id)
        if settings.welcome_enabled:
            text = settings.welcome_text.replace("{name}", html.escape(joined.full_name))
            await event.bot.send_message(event.chat.id, text)
    finally:
        session.close()
