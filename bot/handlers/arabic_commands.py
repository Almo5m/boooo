import html
from dataclasses import dataclass
from aiogram import Router
from aiogram.types import Message
from aiogram.exceptions import TelegramAPIError
from sqlalchemy import func
from database import get_session, Warning, BotUser, log_action
from bot.handlers.welcome import get_or_create_settings
from bot.permissions import is_bot_admin_id, has_permission, add_vip, remove_vip, list_vips
from bot import features, moderation

router = Router()
esc = html.escape


async def is_group_admin(message: Message, permission: str = "moderation") -> bool:
    """
    التحكم في البوت مقصور على المالك (OWNER_IDS) والمشرفين المضافين من الخاص،
    مش أي أدمن تليجرام عادي في الجروب.
    """
    return bool(message.from_user) and not message.from_user.is_bot and has_permission(message.from_user.id, permission)


def match_command(text: str, known_commands: set) -> tuple:
    """
    بيدور على أطول عبارة من known_commands تكون بداية النص (فاصلة بمسافة أو نهاية النص)،
    عشان "عدل القوانين" تتفهم صح حتى لو فيها أكتر من كلمة. بيرجع (الأمر المطابق, باقي النص).
    """
    words = text.strip().split()
    max_len = max((len(c.split()) for c in known_commands), default=1)
    for n in range(min(max_len, len(words)), 0, -1):
        candidate = " ".join(words[:n])
        if candidate in known_commands:
            rest = " ".join(words[n:])
            return candidate, rest
    return None, text


def first_word(text: str) -> str:
    return text.strip().split()[0] if text.strip() else ""


def rest_of_text(text: str) -> str:
    parts = text.strip().split(maxsplit=1)
    return parts[1] if len(parts) > 1 else ""


# ---------------- تحديد العضو المستهدف (بالرد أو بالآيدي أو باليوزر) ----------------

@dataclass
class Target:
    id: int
    full_name: str


def _known_name(user_id: int) -> str:
    session = get_session()
    try:
        u = session.query(BotUser).filter_by(user_id=user_id).first()
        return u.name if u and u.name else str(user_id)
    finally:
        session.close()


def resolve_target(message: Message, rest: str) -> tuple[Target | None, str, str | None]:
    """
    بترجع (العضو, باقي الكلام بعد تحديده, رسالة خطأ لو فشلت).
    - بالرد: العضو هو صاحب الرسالة المردود عليها، وكل الكلام بعد الأمر يفضل زي ما هو.
    - بالآيدي: أول كلمة أرقام (٥ أرقام فأكتر).
    - باليوزر: @username - بيشتغل بس مع اللي البوت شافهم قبل كده (بعتوا رسالة في أي جروب فيه).
    """
    reply = message.reply_to_message
    if reply and reply.from_user:
        return Target(reply.from_user.id, reply.from_user.full_name), rest, None

    tokens = rest.split()
    if tokens:
        first, remaining = tokens[0], " ".join(tokens[1:])
        if first.isdigit() and len(first) >= 5:
            return Target(int(first), _known_name(int(first))), remaining, None
        if first.startswith("@") and len(first) > 1:
            session = get_session()
            try:
                u = session.query(BotUser).filter(func.lower(BotUser.username) == first[1:].lower()).first()
                if u:
                    return Target(u.user_id, u.name or first), remaining, None
            finally:
                session.close()
            return None, rest, (
                f"مش لاقي {esc(first)} في سجلاتي. لازم يكون بعت رسالة في أي جروب فيه البوت، "
                "أو استخدم آيديه الرقمي (اكتب \"ايدي\" بالرد على رسالته)."
            )
    return None, rest, "لازم ترد على رسالة الشخص، أو اكتب الأمر ومعاه @اليوزر أو الآيدي 🙏"


# ---------------- الأوامر ----------------

BAN_WORDS = {"احظر", "احظره", "حظر"}
UNBAN_WORDS = {"فك الحظر", "الغاء الحظر"}
MUTE_WORDS = {"اكتم", "اكتمه", "كتم"}
UNMUTE_WORDS = {"فك الكتم", "الغاء الكتم"}
KICK_WORDS = {"اطرد", "اطرده", "طرد"}
RESTRICT_WORDS = {"تقيد", "قيد", "تقييد"}
UNRESTRICT_WORDS = {"الغاء التقييد", "فك التقييد", "الغاء تقيد"}
LIFT_WORDS = {"رفع القيود"}
WARN_WORDS = {"حذر", "حذره", "تحذير"}
WARNS_COUNT_WORDS = {"تحذيراته", "تحذيراتي"}
RESET_WARNS_WORDS = {"امسح تحذيراته", "الغاء تحذيراته"}
PIN_WORDS = {"ثبت", "ثبتها"}
UNPIN_WORDS = {"الغاء التثبيت"}
RULES_WORDS = {"القوانين", "القواعد"}
SET_RULES_WORDS = {"عدل القوانين", "غير القوانين", "تعيين القوانين"}
SET_WELCOME_WORDS = {"عدل الترحيب", "غير الترحيب", "تعيين الترحيب"}
DELETE_N_WORDS = {"مسح"}                 # مسح 10  (بيتفعّل بس لو بعده رقم)
DELETE_REPLY_WORDS = {"مسح بالرد"}
LIST_BANNED_WORDS = {"المحظورين"}
LIST_MUTED_WORDS = {"المكتومين"}
LIST_RESTRICTED_WORDS = {"المقيدين"}
CLEAR_BANNED_WORDS = {"مسح المحظورين"}
CLEAR_MUTED_WORDS = {"مسح المكتومين"}
ADD_VIP_WORDS = {"رفع مميز"}
DEL_VIP_WORDS = {"تنزيل مميز"}
LIST_VIP_WORDS = {"المميزين"}

# أوامر محتاجة عضو مستهدف
TARGET_COMMANDS = (
    BAN_WORDS | UNBAN_WORDS | MUTE_WORDS | UNMUTE_WORDS | KICK_WORDS | RESTRICT_WORDS
    | UNRESTRICT_WORDS | LIFT_WORDS | WARN_WORDS | RESET_WARNS_WORDS | ADD_VIP_WORDS | DEL_VIP_WORDS
)
# عقوبات ممنوع تتعمل على مشرف أو على البوت نفسه
PUNISH_COMMANDS = BAN_WORDS | MUTE_WORDS | KICK_WORDS | RESTRICT_WORDS | WARN_WORDS

PUBLIC_COMMANDS = WARNS_COUNT_WORDS | RULES_WORDS

ALL_COMMAND_WORDS = (
    TARGET_COMMANDS | PUBLIC_COMMANDS | PIN_WORDS | UNPIN_WORDS | SET_RULES_WORDS | SET_WELCOME_WORDS
    | DELETE_N_WORDS | DELETE_REPLY_WORDS | LIST_BANNED_WORDS | LIST_MUTED_WORDS | LIST_RESTRICTED_WORDS
    | CLEAR_BANNED_WORDS | CLEAR_MUTED_WORDS | LIST_VIP_WORDS
)


def is_arabic_admin_command(message: Message) -> bool:
    if not message.text or message.chat.type == "private":
        return False
    cmd, rest = match_command(message.text, ALL_COMMAND_WORDS)
    if cmd is None:
        return False
    if cmd in DELETE_N_WORDS and not rest.strip().isdigit():
        return False  # "مسح" لوحدها كلمة عادية، الأمر الحقيقي "مسح 10"
    return True


def _names(items: dict[int, str]) -> str:
    return "\n".join(f"{i}. {esc(name)} (<code>{uid}</code>)" for i, (uid, name) in enumerate(items.items(), 1))


@router.message(is_arabic_admin_command)
async def arabic_admin_router(message: Message):
    text = message.text.strip()
    cmd, rest = match_command(text, ALL_COMMAND_WORDS)
    chat_id = message.chat.id

    # ----- أوامر متاحة للجميع -----
    if cmd in WARNS_COUNT_WORDS:
        target, _, _ = resolve_target(message, rest)
        target = target or Target(message.from_user.id, message.from_user.full_name)
        session = get_session()
        try:
            count = session.query(Warning).filter_by(chat_id=chat_id, user_id=target.id).count()
        finally:
            session.close()
        await message.reply(f"⚠️ عدد تحذيرات {esc(target.full_name)}: {count}")
        return

    if cmd in RULES_WORDS:
        session = get_session()
        try:
            rules = get_or_create_settings(session, chat_id).rules_text
        finally:
            session.close()
        await message.reply(f"📜 <b>قوانين الجروب:</b>\n\n{esc(rules)}")
        return

    # ----- باقي الأوامر للمالك والمشرفين بس -----
    permission = "groups" if cmd in (SET_RULES_WORDS | SET_WELCOME_WORDS | ADD_VIP_WORDS | DEL_VIP_WORDS | LIST_VIP_WORDS) else "moderation"
    if not await is_group_admin(message, permission):
        return

    try:
        await _run_admin_command(message, cmd, rest, message.from_user, message.bot, chat_id)
    except TelegramAPIError as e:
        await message.reply(
            f"❌ تليجرام رفض الأمر: {esc(getattr(e, 'message', str(e)))}\n"
            "اتأكد إن البوت أدمن في الجروب وعنده الصلاحية المطلوبة."
        )


async def _run_admin_command(message: Message, cmd: str, rest: str, actor, bot, chat_id: int):
    # ----- مسح رسائل -----
    if cmd in DELETE_N_WORDS:
        deleted = await moderation.delete_recent(bot, chat_id, message.message_id, int(rest.strip()))
        log_action(chat_id, actor.id, actor.full_name, "purge", details=f"{deleted} رسالة")
        return

    if cmd in DELETE_REPLY_WORDS:
        if not message.reply_to_message:
            await message.reply("رد على الرسالة اللي عايز تمسحها واكتب: مسح بالرد")
            return
        await bot.delete_messages(chat_id, [message.reply_to_message.message_id, message.message_id])
        log_action(chat_id, actor.id, actor.full_name, "purge", details="رسالة بالرد")
        return

    # ----- قوائم -----
    if cmd in LIST_BANNED_WORDS | LIST_MUTED_WORDS | LIST_RESTRICTED_WORDS:
        state = moderation.active_punishments(chat_id)
        key, title = (
            ("banned", "🚫 المحظورين") if cmd in LIST_BANNED_WORDS
            else ("muted", "🔇 المكتومين") if cmd in LIST_MUTED_WORDS
            else ("restricted", "🚷 المقيدين")
        )
        items = state[key]
        await message.reply(
            f"<b>{title}:</b>\n{_names(items) if items else 'مفيش حد.'}\n\n<i>(القائمة من عمليات البوت نفسه)</i>"
        )
        return

    if cmd in CLEAR_BANNED_WORDS | CLEAR_MUTED_WORDS:
        state = moderation.active_punishments(chat_id)
        if cmd in CLEAR_BANNED_WORDS:
            for uid, name in state["banned"].items():
                await moderation.unban_user(bot, chat_id, actor, uid, name)
            await message.reply(f"✅ اتفك الحظر عن {len(state['banned'])} عضو.")
        else:
            for uid, name in state["muted"].items():
                await moderation.unmute_user(bot, chat_id, actor, uid, name)
            await message.reply(f"✅ اتفك الكتم عن {len(state['muted'])} عضو.")
        return

    if cmd in LIST_VIP_WORDS:
        vips = list_vips(chat_id)
        body = "\n".join(f"{i}. {esc(v.name or str(v.user_id))} (<code>{v.user_id}</code>)" for i, v in enumerate(vips, 1))
        await message.reply(f"⭐ <b>المميزين:</b>\n{body or 'مفيش حد.'}")
        return

    # ----- تثبيت -----
    if cmd in PIN_WORDS:
        if not message.reply_to_message:
            await message.reply("رد على الرسالة اللي عايز تثبتها واكتب: ثبت")
            return
        await bot.pin_chat_message(chat_id, message.reply_to_message.message_id)
        log_action(chat_id, actor.id, actor.full_name, "pin")
        await message.reply("📌 تم التثبيت.")
        return

    if cmd in UNPIN_WORDS:
        await bot.unpin_all_chat_messages(chat_id)
        log_action(chat_id, actor.id, actor.full_name, "unpin")
        await message.reply("✅ تم إلغاء تثبيت كل الرسائل.")
        return

    # ----- تعديل القوانين والترحيب -----
    if cmd in SET_RULES_WORDS | SET_WELCOME_WORDS:
        new_text = rest.strip()
        is_rules = cmd in SET_RULES_WORDS
        if not new_text:
            await message.reply(
                "اكتب: عدل القوانين ثم النص الجديد" if is_rules
                else "اكتب: عدل الترحيب ثم النص الجديد (استخدم {الاسم} لاسم العضو)"
            )
            return
        session = get_session()
        try:
            settings = get_or_create_settings(session, chat_id)
            if is_rules:
                settings.rules_text = new_text
            else:
                settings.welcome_text = new_text.replace("{الاسم}", "{name}")
            session.commit()
        finally:
            session.close()
        await message.reply("✅ تم تحديث القوانين." if is_rules else "✅ تم تحديث رسالة الترحيب.")
        return

    # ----- أوامر العضو المستهدف -----
    target, args, error = resolve_target(message, rest)
    if not target:
        await message.reply(error)
        return

    if cmd in PUNISH_COMMANDS:
        if target.id == (await bot.me()).id:
            await message.reply("مينفعش أعمل كده على نفسي 😄")
            return
        if is_bot_admin_id(target.id):
            await message.reply("مينفعش تعمل كده على مشرف أو مالك.")
            return

    name = esc(target.full_name)

    if cmd in BAN_WORDS:
        await moderation.ban_user(bot, chat_id, actor, target.id, target.full_name)
        await message.reply(f"🚫 تم حظر {name}.")
    elif cmd in UNBAN_WORDS:
        await moderation.unban_user(bot, chat_id, actor, target.id, target.full_name)
        await message.reply(f"✅ تم رفع الحظر عن {name}.")
    elif cmd in MUTE_WORDS:
        first_arg = args.split()[0] if args.split() else ""
        minutes = int(first_arg) if first_arg.isdigit() else None
        await moderation.mute_user(bot, chat_id, actor, target.id, target.full_name, minutes)
        await message.reply(f"🔇 تم كتم {name}" + (f" لمدة {minutes} دقيقة." if minutes else "."))
    elif cmd in UNMUTE_WORDS:
        await moderation.unmute_user(bot, chat_id, actor, target.id, target.full_name)
        await message.reply(f"🔊 تم فك الكتم عن {name}.")
    elif cmd in KICK_WORDS:
        await moderation.kick_user(bot, chat_id, actor, target.id, target.full_name)
        await message.reply(f"👢 تم طرد {name}.")
    elif cmd in RESTRICT_WORDS:
        await moderation.restrict_user(bot, chat_id, actor, target.id, target.full_name)
        await message.reply(f"🚷 تم تقييد {name} (يكتب نص بس، من غير صور أو ميديا).")
    elif cmd in UNRESTRICT_WORDS:
        await moderation.unmute_user(bot, chat_id, actor, target.id, target.full_name)
        await message.reply(f"✅ تم إلغاء تقييد {name}.")
    elif cmd in LIFT_WORDS:
        await moderation.lift_restrictions(bot, chat_id, actor, target.id, target.full_name)
        await message.reply(f"✅ اتشالت كل القيود عن {name} (حظر/كتم/تقييد).")
    elif cmd in ADD_VIP_WORDS:
        added = add_vip(chat_id, target.id, target.full_name)
        await message.reply(f"⭐ {name} بقى مميز." if added else f"{name} مميز أصلًا.")
    elif cmd in DEL_VIP_WORDS:
        removed = remove_vip(chat_id, target.id)
        await message.reply(f"✅ {name} مبقاش مميز." if removed else f"{name} مش مميز أصلًا.")
    elif cmd in WARN_WORDS:
        if not features.is_enabled(chat_id, "warnings"):
            await message.reply("التحذير متعطل. اكتب: تفعيل التحذير")
            return
        await _warn(message, actor, bot, chat_id, target, args.strip() or "بدون سبب محدد")
    elif cmd in RESET_WARNS_WORDS:
        session = get_session()
        try:
            session.query(Warning).filter_by(chat_id=chat_id, user_id=target.id).delete()
            session.commit()
        finally:
            session.close()
        log_action(chat_id, actor.id, actor.full_name, "reset_warns", target.id, target.full_name)
        await message.reply(f"✅ تم مسح تحذيرات {name}.")


async def _warn(message: Message, actor, bot, chat_id: int, target: Target, reason: str):
    session = get_session()
    try:
        max_warnings = get_or_create_settings(session, chat_id).max_warnings
        session.add(Warning(chat_id=chat_id, user_id=target.id, reason=reason))
        session.commit()
        count = session.query(Warning).filter_by(chat_id=chat_id, user_id=target.id).count()
        if count >= max_warnings:
            session.query(Warning).filter_by(chat_id=chat_id, user_id=target.id).delete()
            session.commit()
    finally:
        session.close()

    name = esc(target.full_name)
    if count >= max_warnings:
        await moderation.ban_user(bot, chat_id, actor, target.id, target.full_name, details="تلقائي بعد اكتمال التحذيرات")
        await message.reply(f"⛔️ {name} وصل لحد التحذيرات ({max_warnings}) وتم حظره تلقائيًا.")
    else:
        log_action(chat_id, actor.id, actor.full_name, "warn", target.id, target.full_name, details=reason)
        await message.reply(f"⚠️ تحذير لـ {name} ({count}/{max_warnings})\nالسبب: {esc(reason)}")
