"""أوامر الردود التلقائية في الجروب، والرد نفسه."""
import html

from aiogram import Router
from aiogram.types import Message

from database import log_action
from bot import auto_replies, features
from bot.handlers.arabic_commands import is_group_admin, match_command

router = Router()

ADD_WORDS = {"اضف رد", "ضيف رد"}
DELETE_WORDS = {"مسح رد", "امسح رد", "حذف رد"}
LIST_WORDS = {"الردود"}
CLEAR_WORDS = {"مسح الردود", "امسح الردود"}
ALL_WORDS = ADD_WORDS | DELETE_WORDS | LIST_WORDS | CLEAR_WORDS


def is_reply_command(message: Message) -> bool:
    if not message.text or message.chat.type == "private":
        return False
    cmd, rest = match_command(message.text, ALL_WORDS)
    if cmd is None:
        return False
    # "الردود" و"مسح الردود" لازم يتكتبوا لوحدهم
    return not (cmd in LIST_WORDS | CLEAR_WORDS and rest)


@router.message(is_reply_command)
async def reply_command(message: Message):
    cmd, rest = match_command(message.text, ALL_WORDS)
    chat_id = message.chat.id

    if cmd in LIST_WORDS:
        items = auto_replies.list_replies(chat_id)
        body = "\n".join(f"• {html.escape(r.trigger)}" for r in items)
        await message.reply(f"💬 <b>الردود التلقائية:</b>\n{body}" if items else "مفيش ردود تلقائية لسه.")
        return

    if not await is_group_admin(message, "groups"):
        return
    actor = message.from_user

    if cmd in ADD_WORDS:
        trigger, separator, reply = rest.partition("|")
        if not separator:
            await message.reply("اكتب: اضف رد الكلمة | الرد")
            return
        error = auto_replies.add_reply(chat_id, trigger, reply)
        if error:
            await message.reply(error)
            return
        log_action(chat_id, actor.id, actor.full_name, "reply_add", details=trigger.strip())
        await message.reply("✅ تم حفظ الرد.")
    elif cmd in DELETE_WORDS:
        if not auto_replies.remove_reply(chat_id, rest):
            await message.reply("مفيش رد بالكلمة دي. اكتب \"الردود\" تشوف الموجود.")
            return
        log_action(chat_id, actor.id, actor.full_name, "reply_del", details=rest.strip())
        await message.reply("✅ تم مسح الرد.")
    else:
        count = auto_replies.clear_replies(chat_id)
        log_action(chat_id, actor.id, actor.full_name, "reply_del", details=f"مسح الكل ({count})")
        await message.reply(f"✅ اتمسح {count} رد.")


def match_auto_reply(message: Message) -> dict | bool:
    if message.chat.type == "private" or not message.text:
        return False
    if message.from_user and message.from_user.is_bot:
        return False
    if not features.is_enabled(message.chat.id, "replies"):
        return False
    reply = auto_replies.find_reply(message.chat.id, message.text)
    return {"reply_text": reply} if reply else False


@router.message(match_auto_reply)
async def send_auto_reply(message: Message, reply_text: str):
    await message.reply(html.escape(reply_text))
