import datetime
import html
from typing import Any, Awaitable, Callable, Dict
from aiogram import BaseMiddleware
from aiogram.types import Message
from database import get_session, GroupSettings, BotUser
from bot import locks
from bot.word_filter import find_banned_word
from bot.permissions import is_exempt


class GroupRegistrationMiddleware(BaseMiddleware):
    """
    بتسجل أي جروب البوت بيستقبل فيه رسالة في قاعدة البيانات فورًا (مع اسم
    الجروب الحقيقي)، وبتسجل أي مستخدم بعت للبوت رسالة (جروب أو خاص) في سجل
    المستخدمين - بغض النظر عن أي هاندلر هيرد على الرسالة دي في النهاية.
    من غيرها، لو أول رسائل يستقبلها البوت كانت كلها سلام/أسئلة بيرد عليها
    الـ AI مباشرة، الجروب أو المستخدم ما كانش بيتسجل في لوحة التحكم أبدًا.
    """

    async def __call__(
        self,
        handler: Callable[[Message, Dict[str, Any]], Awaitable[Any]],
        event: Message,
        data: Dict[str, Any],
    ) -> Any:
        session = get_session()
        try:
            if event.chat.type in ("group", "supergroup"):
                g = session.query(GroupSettings).filter_by(chat_id=event.chat.id).first()
                title = event.chat.title or ""
                if not g:
                    session.add(GroupSettings(chat_id=event.chat.id, title=title))
                    session.commit()
                elif title and g.title != title:
                    g.title = title
                    session.commit()

            if event.from_user and not event.from_user.is_bot:
                u = session.query(BotUser).filter_by(user_id=event.from_user.id).first()
                now = datetime.datetime.utcnow()
                if not u:
                    session.add(BotUser(
                        user_id=event.from_user.id,
                        name=event.from_user.full_name or "",
                        username=event.from_user.username or "",
                        first_seen=now,
                        last_seen=now,
                        message_count=1,
                    ))
                else:
                    u.last_seen = now
                    u.message_count = (u.message_count or 0) + 1
                    if event.from_user.full_name:
                        u.name = event.from_user.full_name
                    if event.from_user.username:
                        u.username = event.from_user.username
                session.commit()
        finally:
            session.close()

        return await handler(event, data)


class LockEnforcerMiddleware(BaseMiddleware):
    """
    بتطبّق أقفال الجروب على كل رسالة قبل ما توصل لأي هاندلر: لو الرسالة بتخالف قفل مفعّل
    وصاحبها مش مستثنى (مشرف/مميز/أدمن تليجرام)، بتتمسح ومابتكملش لباقي البوت.
    """

    async def __call__(self, handler, event: Message, data: Dict[str, Any]) -> Any:
        if event.chat.type in ("group", "supergroup"):
            active = locks.get_chat_locks(event.chat.id)
            if active:
                key = locks.violated_lock(event, active)
                if key and not await self._is_exempt(event):
                    try:
                        await event.bot.delete_message(event.chat.id, event.message_id)
                    except Exception:
                        pass  # البوت مش أدمن أو الرسالة اتمسحت بالفعل
                    return None

            banned = find_banned_word(event.chat.id, event.text or event.caption or "")
            if banned and not await self._is_exempt(event):
                try:
                    await event.bot.delete_message(event.chat.id, event.message_id)
                except Exception:
                    pass
                if banned.reply:
                    await event.bot.send_message(event.chat.id, html.escape(banned.reply))
                return None
        return await handler(event, data)

    @staticmethod
    async def _is_exempt(event: Message) -> bool:
        # أدمن مجهول (بيكتب باسم الجروب نفسه) بيتعامل معاه كأدمن
        if event.sender_chat and event.sender_chat.id == event.chat.id:
            return True
        if not event.from_user:
            return False
        return await is_exempt(event.bot, event.chat.id, event.from_user.id)
