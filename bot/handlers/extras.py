"""التحقق بالزرار، تفريغ الفويسات، تفعيل/تعطيل الميزات، والنسخة الاحتياطية."""
import datetime
import html
import time

from aiogram import Router, F
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from database import log_action
from bot import captcha, features, transcribe, private_quota
from bot.backup import export_backup
from bot.bot import is_owner
from bot.handlers.arabic_commands import is_group_admin, match_command
from bot.handlers.welcome import send_welcome
from bot.text_utils import normalize_arabic

router = Router()

ENABLE_WORDS = {"تفعيل"}
DISABLE_WORDS = {"تعطيل"}
TRANSCRIBE_PHRASES = {"وش يقول", "وش بيقول", "بيقول ايه", "فرغ", "فرغه"}
BACKUP_PHRASE = "نسخه احتياطيه"

MAX_SECONDS = 300
MAX_BYTES = 20 * 1024 * 1024  # أقصى حجم البوت يقدر ينزله من تليجرام
COOLDOWN_SECONDS = 30
_last_use: dict[int, float] = {}


# ---------------- التحقق ----------------

@router.callback_query(F.data.startswith(captcha.CALLBACK_PREFIX))
async def captcha_button(callback: CallbackQuery):
    user = callback.from_user
    if callback.data != f"{captcha.CALLBACK_PREFIX}{user.id}":
        await callback.answer("الزرار ده مش ليك 🙂", show_alert=True)
        return
    chat_id = callback.message.chat.id
    if not await captcha.passed(callback.bot, chat_id, user.id):
        await callback.answer("المهلة خلصت.", show_alert=True)
        return
    await callback.answer("تمام، أهلًا بيك ✅")
    await send_welcome(callback.bot, chat_id, user)


# ---------------- تفعيل / تعطيل ----------------

def is_feature_command(message: Message) -> bool:
    if not message.text or message.chat.type == "private":
        return False
    cmd, rest = match_command(message.text, ENABLE_WORDS | DISABLE_WORDS)
    return cmd is not None and features.find_feature(rest) is not None


@router.message(is_feature_command)
async def toggle_feature(message: Message):
    if not await is_group_admin(message, "groups"):
        return
    cmd, rest = match_command(message.text, ENABLE_WORDS | DISABLE_WORDS)
    key, enabled = features.find_feature(rest), cmd in ENABLE_WORDS
    features.set_enabled(message.chat.id, key, enabled)
    name = features.FEATURES[key][0]
    log_action(message.chat.id, message.from_user.id, message.from_user.full_name,
               "feature_on" if enabled else "feature_off", details=name)
    await message.reply(f"{'✅ تم تفعيل' if enabled else '⛔️ تم تعطيل'}: {name}")


# ---------------- تفريغ الفويس ----------------

def is_transcribe_command(message: Message) -> bool:
    if not message.text:
        return False
    return normalize_arabic(message.text).rstrip("؟? ") in TRANSCRIBE_PHRASES and bool(message.reply_to_message)


def _audio_of(message: Message):
    """(الملف، اسمه) أو (None, "") لو الرسالة مفيهاش صوت."""
    if message.voice:
        return message.voice, "voice.ogg"
    if message.video_note:
        return message.video_note, "note.mp4"
    if message.audio:
        extension = "m4a" if "mp4" in (message.audio.mime_type or "") else "mp3"
        return message.audio, f"audio.{extension}"
    return None, ""


@router.message(is_transcribe_command)
async def transcribe_reply(message: Message):
    media, filename = _audio_of(message.reply_to_message)
    if not media:
        await message.reply("رد على فويس أو مقطع صوتي.")
        return
    if message.chat.type != "private" and not features.is_enabled(message.chat.id, "voice"):
        await message.reply("تفريغ الفويسات متعطل في الجروب ده.")
        return
    if not transcribe.is_configured():
        await message.reply("تفريغ الفويسات محتاج GROQ_API_KEY.")
        return
    if media.duration > MAX_SECONDS or (media.file_size or 0) > MAX_BYTES:
        await message.reply("المقطع طويل أوي. أقصى مدة ٥ دقايق.")
        return

    user_id, now = message.from_user.id, time.monotonic()
    if now - _last_use.get(user_id, -COOLDOWN_SECONDS) < COOLDOWN_SECONDS:
        await message.reply("استنى شوية قبل ما تطلب تفريغ تاني.")
        return
    if message.chat.type == "private":
        verdict = private_quota.reserve(user_id, personal_exempt=is_owner(user_id))
        if verdict != "ok":
            await message.reply("الأسئلة الحرة أو رصيد الخاص مش متاح دلوقتي. اكتب /menu للأسئلة الجاهزة.")
            return
    _last_use[user_id] = now

    file = await message.bot.get_file(media.file_id)
    content = await message.bot.download_file(file.file_path)
    result = await transcribe.transcribe(content.read(), filename)
    if not result:
        await message.reply("مقدرتش أفرغ المقطع، جرب تاني.")
        return
    await message.reply(f"🗣 {html.escape(result[:3500])}")


# ---------------- النسخة الاحتياطية (المالك بس، في الخاص) ----------------

def is_backup_command(message: Message) -> bool:
    return (
        message.chat.type == "private" and bool(message.text)
        and normalize_arabic(message.text) == BACKUP_PHRASE and is_owner(message.from_user.id)
    )


@router.message(is_backup_command)
async def send_backup(message: Message):
    name = f"edubot-backup-{datetime.date.today():%Y-%m-%d}.json.gz"
    await message.answer_document(
        BufferedInputFile(export_backup(), filename=name),
        caption="💾 فيها بيانات الأعضاء، ماتبعتهاش لحد.",
    )
