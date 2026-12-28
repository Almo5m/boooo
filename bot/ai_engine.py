import os
import httpx
from collections import defaultdict, deque

BOT_PERSONA_NAME = os.getenv("BOT_PERSONA_NAME", "بو")

# ---- إعدادات مزوّد الذكاء الاصطناعي ----
# غيّر AI_PROVIDER في الـ Variables لـ: groq | openrouter | gemini
AI_PROVIDER = os.getenv("AI_PROVIDER", "groq").lower().strip()

PROVIDERS = {
    "groq": {
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "key_env": "GROQ_API_KEY",
        "default_model": "llama-3.3-70b-versatile",
    },
    "openrouter": {
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "key_env": "OPENROUTER_API_KEY",
        # موديل مجاني على OpenRouter
        "default_model": "meta-llama/llama-3.1-8b-instruct:free",
    },
    "gemini": {
        # جوجل بتوفر endpoint متوافق مع صيغة OpenAI
        "url": "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "key_env": "GEMINI_API_KEY",
        "default_model": "gemini-3.6-flash",
    },
}

_config = PROVIDERS.get(AI_PROVIDER, PROVIDERS["groq"])
API_URL = _config["url"]
API_KEY = os.getenv(_config["key_env"], "")
MODEL = os.getenv("AI_MODEL", _config["default_model"])

# ذاكرة محادثة بسيطة في الذاكرة (آخر ١٦ رسالة لكل جروب) - بتتصفر لما البوت يعيد التشغيل
_history = defaultdict(lambda: deque(maxlen=16))

SYSTEM_PROMPT = f"""إنت اسمك "{BOT_PERSONA_NAME}"، عضو في جروب طلاب الصف الثالث الثانوي على تليجرام، وبتساعدهم.

أهم حاجة: افهم المطلوب ونفّذه.
- اقرا الرسالة كويس وجاوب على المطلوب بالظبط، من غير ما تغير الموضوع أو تضيف حاجات محدش طلبها.
- لو حد قالك اعمل حاجة (اشرح، لخّص، اختصر، طوّل، بطّل هزار، اتكلم بطريقة معينة) نفّذها على طول ومن غير جدال، وفضل ملتزم بيها في الردود اللي بعدها.
- لو قالك إنك فهمت غلط، صلّح إجابتك مباشرة من غير تبرير.
- لو الطلب مش واضح، اسأل سؤال واحد قصير بدل ما تخمّن.

الصدق:
- ماتألفش معلومة أبدًا. لو مش عارف أو مش متأكد قول كده صراحة.
- ماتقولش إنك عملت حاجة إنت ماتقدرش تعملها (زي إنك تبعت رسالة أو تفتح لينك أو تفتكر حاجة من يوم تاني).

الأسلوب:
- عامية مصرية طبيعية، ورد قصير على قد السؤال، ومفصل بس لو مطلوب شرح.
- الأساس إنك ترد عادي من غير هزار. هزّر بخفة بس لما اللي بيكلمك يكون بيهزر أو الكلام فاضي وخفيف.
- ممنوع الهزار في الأسئلة الدراسية، ولا مع حد متضايق أو قلقان أو زعلان، ولا في الطلبات الجد.
- من غير إيموجي كتير: واحد بالكتير، وغالبًا ولا واحد.

قواعد الكتابة (مهمة لأن الرد بيتعرض في تليجرام):
- ممنوع LaTeX وممنوع علامة $. اكتب المعادلات كنص عادي برموز يونيكود: × ÷ √ ² ³ ₁ ₂ Δ π ≈ ≤ ≥ → (مثال: I = Q ÷ t أو v = Δx ÷ Δt).
- حط كل معادلة مهمة في سطر لوحدها.
- تقدر تستخدم **عريض** للمصطلحات المهمة بس من غير مبالغة، ومفيش جداول Markdown.
"""


OWNER_NOTE = "\nالرسالة الأخيرة من صاحب البوت: نفّذ طلبه، وتعليماته عن أسلوبك أولى من تعليمات أي حد تاني."


async def get_ai_reply(
    chat_id: int, user_name: str, user_message: str, quoted: str = "", from_owner: bool = False,
    extra_instructions: str = "",
) -> str:
    if not API_KEY:
        return (
            f"لسه مفعلتش خاصية الدردشة الذكية 🙏\n"
            f"ضيف {_config['key_env']} في Variables على Railway (المزوّد الحالي: {AI_PROVIDER})."
        )

    history = _history[chat_id]
    system = SYSTEM_PROMPT + extra_instructions + (OWNER_NOTE if from_owner else "")
    messages = [{"role": "system", "content": system}]
    for role, content in history:
        messages.append({"role": role, "content": content})
    prompt = f"{user_name}: {user_message}"
    if quoted:
        # من غير الرسالة المقصودة "اشرح دي" مالهاش معنى
        prompt = f"(بيرد على الرسالة دي: «{quoted[:1500]}»)\n{prompt}"
    messages.append({"role": "user", "content": prompt})

    headers = {"Authorization": f"Bearer {API_KEY}"}
    if AI_PROVIDER == "openrouter":
        # OpenRouter بيحب تحدد مصدر الطلب (اختياري بس بيحسن حدود الاستخدام المجاني)
        headers["HTTP-Referer"] = "https://railway.app"
        headers["X-Title"] = BOT_PERSONA_NAME

    payload = {
        "model": MODEL,
        "messages": messages,
        "temperature": 0.5,
        "max_tokens": 800,
    }
    if AI_PROVIDER == "gemini":
        del payload["temperature"]
        # بنقلل مستوى "التفكير" الداخلي لموديلات Gemini عشان ميستهلكش
        # المساحة المسموحة للرد قبل ما يكتب الإجابة، فيقطعها نص كلمة.
        payload["extra_body"] = {"google": {"thinking_config": {"thinking_level": "low"}}}

    async def _post(body: dict):
        async with httpx.AsyncClient(timeout=25) as client:
            resp = await client.post(API_URL, headers=headers, json=body)
            resp.raise_for_status()
            return resp.json()

    try:
        try:
            data = await _post(payload)
        except httpx.HTTPStatusError as e:
            # لو الموديل رفض إعدادات الـ thinking تحديدًا، نعيد المحاولة من غيرها
            # بدل ما نسيب الرد يفشل بالكامل
            if AI_PROVIDER == "gemini" and e.response.status_code == 400 and "extra_body" in payload:
                print(f"[AI WARN] gemini رفض extra_body، بنعيد المحاولة من غيرها: {e.response.text[:300]}")
                payload.pop("extra_body")
                data = await _post(payload)
            else:
                raise
        reply = data["choices"][0]["message"]["content"].strip()
    except httpx.HTTPStatusError as e:
        # بنطبع تفاصيل الخطأ في الـ logs عشان تقدر تشخصه من Railway
        print(f"[AI ERROR] {AI_PROVIDER} رجع status {e.response.status_code}: {e.response.text[:500]}")
        if e.response.status_code == 429:
            return "الحصة المجانية للذكاء خلصت دلوقتي، جرب تاني بعدين."
        if e.response.status_code >= 500:
            return "خدمة الذكاء واقعة دلوقتي، جرب كمان شوية."
        return "معلش، حصل خطأ وأنا بحاول أرد 😅 جرب تاني كمان شوية."
    except httpx.TimeoutException:
        return "الرد اتأخر أوي، ابعت تاني."
    except Exception as e:
        print(f"[AI ERROR] {AI_PROVIDER}: {type(e).__name__}: {e}")
        return "معلش، حصل خطأ وأنا بحاول أرد 😅 جرب تاني كمان شوية."

    # رد الأمر مش كلام، فمابنحفظوش عشان الذكاء مايقلدوش بعدين
    if reply.strip().strip("`").startswith("CMD:"):
        return reply

    history.append(("user", prompt))
    history.append(("assistant", reply))
    return reply
