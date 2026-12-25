"""اختبارات من غير تليجرام: python -m unittest discover tests"""
import asyncio
import datetime
import os
import tempfile
import unittest

_DB = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ.update(BOT_TOKEN="123456:dummy", OWNER_IDS="1", DATABASE_URL=f"sqlite:///{_DB}")

from aiogram.client.session.base import BaseSession
from aiogram.types import (
    CallbackQuery, Chat, ChatInviteLink, Message, MessageOriginHiddenUser, MessageOriginUser, Update, User,
)

import main
from database import init_db, get_session, BotUser
from bot import locks, auto_replies
from bot.handlers import ai_chat, dm_control
from bot.handlers.dm_common import PENDING
from bot.permissions import list_vips, add_vip

GROUP = Chat(id=-1001, type="supergroup", title="ثانوية <3>")
PRIVATE = Chat(id=1, type="private")
OWNER = User(id=1, is_bot=False, first_name="Moaz")
MEMBER = User(id=50000, is_bot=False, first_name="<Ali>")
BOT_USER = User(id=123456, is_bot=True, first_name="Bo", username="bo_bot")


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []

    async def make_request(self, bot, method, timeout=None):
        name = type(method).__name__
        self.calls.append((name, method))
        if name == "GetMe":
            return BOT_USER
        if name == "GetChatAdministrators":
            return []
        if name == "GetChatMemberCount":
            return 42
        if name == "CreateChatInviteLink":
            return ChatInviteLink(invite_link="https://t.me/+abc", creator=BOT_USER, creates_join_request=False,
                                  is_primary=False, is_revoked=False)
        return True

    async def close(self):
        pass

    async def stream_content(self, *args, **kwargs):
        yield b""


init_db()
main.bot.session = FakeSession()
_counter = 0


def _message(text, user, chat, **extra):
    global _counter
    _counter += 1
    return Message(message_id=_counter, date=datetime.datetime.now(), chat=chat, from_user=user, text=text, **extra)


class Batch2Test(unittest.TestCase):
    def setUp(self):
        self.ai_calls = []

        async def fake_ai(chat_id, name, text, **context):
            self.ai_calls.append(text)
            return "رد الذكاء"

        ai_chat.get_ai_reply = fake_ai
        main.bot.session.calls.clear()
        PENDING.clear()

    def feed(self, **update):
        global _counter
        _counter += 1
        main.bot.session.calls.clear()
        asyncio.run(main.dp.feed_update(main.bot, Update(update_id=_counter, **update)))
        return main.bot.session.calls

    def send(self, text, user=MEMBER, chat=GROUP, **extra):
        return self.feed(message=_message(text, user, chat, **extra))

    def press(self, data):
        return self.feed(callback_query=CallbackQuery(
            id="1", from_user=OWNER, chat_instance="1", data=data, message=_message("لوحة", BOT_USER, PRIVATE)))

    def texts(self, calls):
        return " ".join(getattr(m, "text", None) or "" for _, m in calls)

    def names(self, calls):
        return [n for n, _ in calls]

    def test_info_commands(self):
        self.assertIn("50000", self.texts(self.send("ايدي")))
        self.assertIn("&lt;Ali&gt;", self.texts(self.send("معلوماتي")))
        self.assertIn("توقيت القاهرة", self.texts(self.send("الساعة")))
        self.assertIn("📅", self.texts(self.send("التاريخ", chat=PRIVATE)))
        self.assertIn("ثانوية &lt;3&gt;", self.texts(self.send("المجموعة")))
        self.assertIn("حالة الأقفال", self.texts(self.send("الأقفال")))
        self.assertIn("المشرفين", self.texts(self.send("المشرفين")))
        self.assertEqual(self.ai_calls, [])

    def test_invite_link_is_for_bot_admins_only(self):
        self.assertNotIn("CreateChatInviteLink", self.names(self.send("الرابط")))
        self.assertIn("t.me/+abc", self.texts(self.send("الرابط", user=OWNER)))

    def test_auto_reply_lifecycle(self):
        self.send("اضف رد مواعيد | الخميس <6>")
        self.assertEqual(auto_replies.list_replies(GROUP.id), [])
        self.send("اضف رد مواعيد | الخميس <6>", user=OWNER)
        self.assertIn("الخميس &lt;6&gt;", self.texts(self.send("فين مواعيد الامتحان؟")))
        self.assertEqual(self.ai_calls, [])
        self.assertIn("مواعيد", self.texts(self.send("الردود")))
        self.send("مسح رد مواعيد", user=OWNER)
        self.assertEqual(auto_replies.list_replies(GROUP.id), [])

    def test_auto_reply_does_not_swallow_commands(self):
        auto_replies.add_reply(GROUP.id, "الصور", "رد")
        self.send("اقفل الصور", user=OWNER)
        self.assertTrue(locks.is_locked(GROUP.id, "photos"))
        self.send("افتح الصور", user=OWNER)
        self.assertFalse(locks.is_locked(GROUP.id, "photos"))
        auto_replies.clear_replies(GROUP.id)

    def test_persona_and_greetings_match_whole_words_only(self):
        self.send("الأسبوع الجاي صعب")
        self.send("نهاية الدرس")
        self.assertEqual(self.ai_calls, [])
        self.send("يا بو ساعدني")
        self.assertEqual(len(self.ai_calls), 1)

    def test_banned_word_is_deleted_even_inside_a_question(self):
        self.send("اضف كلمة ممنوعة اعلان ممنوع", user=OWNER)
        calls = self.send("ده اعلان؟")
        self.assertIn("DeleteMessage", self.names(calls))
        self.assertEqual(self.ai_calls, [])
        self.send("احذف كلمة ممنوعة اعلان", user=OWNER)

    def test_private_panel_locks_vips_replies(self):
        self.press(f"m:lock_t:voice:{GROUP.id}")
        self.assertTrue(locks.is_locked(GROUP.id, "voice"))
        self.press(f"m:lock_t:voice:{GROUP.id}")
        self.assertFalse(locks.is_locked(GROUP.id, "voice"))

        self.press(f"m:vip_add:{GROUP.id}")
        origin = MessageOriginUser(date=datetime.datetime.now(), sender_user=MEMBER)
        self.send("أي كلام", user=OWNER, chat=PRIVATE, forward_origin=origin)
        self.assertEqual([v.user_id for v in list_vips(GROUP.id)], [MEMBER.id])
        self.press(f"m:vip_del:{GROUP.id}:{MEMBER.id}")
        self.assertEqual(list_vips(GROUP.id), [])

        self.press(f"m:reply_add:{GROUP.id}")
        self.send("كتاب | في المكتبة", user=OWNER, chat=PRIVATE)
        item = auto_replies.list_replies(GROUP.id)[0]
        self.press(f"m:reply_del:{item.id}:{GROUP.id}")
        self.assertEqual(auto_replies.list_replies(GROUP.id), [])

    def test_hidden_forward_is_never_read_as_an_id(self):
        self.press(f"m:vip_add:{GROUP.id}")
        origin = MessageOriginHiddenUser(date=datetime.datetime.now(), sender_user_name="x")
        self.send("999999", user=OWNER, chat=PRIVATE, forward_origin=origin)
        self.assertEqual(list_vips(GROUP.id), [])

    def test_cancel_really_cancels_broadcast(self):
        self.press(f"m:broadcast_group:{GROUP.id}")
        self.press("m:broadcast")
        calls = self.send("كلام خاص", user=OWNER, chat=PRIVATE)
        self.assertNotIn(GROUP.id, [getattr(m, "chat_id", None) for _, m in calls])

    def test_every_panel_screen_escapes_names(self):
        self.send("اهلا")
        for data in ("m:users", "m:activity", f"m:group_settings:{GROUP.id}", "m:admins"):
            self.assertNotIn("<Ali>", self.texts(self.press(data)))
        self.assertIn("لوحة تحكم", self.texts(self.send("لوحة", user=OWNER, chat=PRIVATE)))


if __name__ == "__main__":
    unittest.main()
