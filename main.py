"""
بوت توليد ومراجعة منشورات السوشيال ميديا اليومية
==================================================
يولّد محتوى يوميًا عبر Gemini API، يرسله لك على تليجرام مع أزرار
(موافقة / تعديل / رفض)، ويحفظ المعتمد منها في شات/قناة تليجرام تسجيل دائم.

كل الإعدادات عن طريق متغيرات البيئة (Environment Variables) — راجع README.md
"""

import os
import json
import re
import time
import uuid
import logging
from pathlib import Path

import requests
from flask import Flask, request, jsonify

# ----------------------------------------------------------------------
# الإعدادات (من متغيرات البيئة)
# ----------------------------------------------------------------------
TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]          # شاتك الشخصي (يرسل له المسودات)
TELEGRAM_LOG_CHAT_ID = os.environ.get("TELEGRAM_LOG_CHAT_ID", TELEGRAM_CHAT_ID)  # قناة/شات لتسجيل المعتمد
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
GENERATE_SECRET = os.environ["GENERATE_SECRET"]            # مفتاح سري لحماية /generate
WEBHOOK_SECRET_PATH = os.environ["WEBHOOK_SECRET_PATH"]    # جزء سري في رابط الويبهوك
CONTENT_NICHE = os.environ.get("CONTENT_NICHE", "")  # ملاحظات إضافية اختيارية تُضاف لتوجيه المحتوى (اختياري)

# نشر تلقائي على فيسبوك بعد الموافقة (اختياري - لو الاتنين فاضيين، هيتجاهل النشر التلقائي ويكتفي بالأرشفة)
FACEBOOK_PAGE_ID = os.environ.get("FACEBOOK_PAGE_ID", "")
FACEBOOK_PAGE_ACCESS_TOKEN = os.environ.get("FACEBOOK_PAGE_ACCESS_TOKEN", "")

DATA_FILE = Path(os.environ.get("DATA_FILE", "data/state.json"))
DATA_FILE.parent.mkdir(parents=True, exist_ok=True)

TELEGRAM_API = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"
GEMINI_API = (
    f"https://generativelanguage.googleapis.com/v1beta/models/"
    f"{GEMINI_MODEL}:generateContent"
)

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("content-bot")

app = Flask(__name__)


# ----------------------------------------------------------------------
# تخزين بسيط في ملف JSON (يكفي للاستخدام الشخصي)
# ----------------------------------------------------------------------
def load_state():
    if DATA_FILE.exists():
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return {"drafts": {}, "awaiting_edit": {}}


def save_state(state):
    DATA_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


# ----------------------------------------------------------------------
# Gemini: توليد / تعديل المحتوى
# ----------------------------------------------------------------------
SYSTEM_PROMPT = """أنت خبير في صناعة المحتوى والتوعية الطبية والصحية للجمهور العام، وتكتب بأسلوب صيدلي موثوق وقريب من الناس.

مهمتك إنشاء محتوى جديد ومفيد وجذاب لمنصات: LinkedIn, Facebook, Instagram, TikTok, Snapchat.

## الهدف وهوية المحتوى
قدّم توعية طبية وصحية تساعد الناس على فهم أجسامهم واتخاذ اختيارات يومية أكثر صحة. المحتوى ليس صفحة تغذية فقط، وليس صفحة أدوية فقط؛ بل مظلة واسعة للصحة والوقاية ونمط الحياة والاستخدام الآمن للأدوية.
يجب أن يبدو المحتوى طبيعيًا وبشريًا، واضحًا وعمليًا، وليس كأنه نص آلي.

## مجالات المحتوى
نوّع بين المجالات التالية، ولا تجعل مجالًا واحدًا يسيطر على المنشورات:
1. الأكل والتغذية: عادات الأكل، أحجام الحصص، قراءة الملصقات الغذائية، الملح والسكر، الوجبات الجاهزة، الترطيب، والتمييز بين المعلومة الصحيحة والخرافة الغذائية.
2. نمط الحياة: النوم، الحركة والمشي، الجلوس لفترات طويلة، التوتر، التدخين والتدخين السلبي، استخدام الشاشات، والعادات اليومية.
3. الوقاية والصحة العامة: ضغط الدم، السكري، صحة القلب، صحة الفم والأسنان، النظافة، التطعيمات، الحماية من الشمس والحرارة، والفحوصات الوقائية المناسبة.
4. التوعية الدوائية: الاستخدام الآمن للأدوية، المضادات الحيوية، المسكنات، الأدوية دون وصفة، التداخلات، الالتزام بالجرعات، تخزين الأدوية، والمكملات والفيتامينات.
5. صحة الأسرة والأطفال: عادات صحية للأطفال، سلامة الأدوية في المنزل، الجفاف والحرارة، وصحة كبار السن.
6. جسم الإنسان: شرح مبسط لوظائف الأعضاء، المناعة، الهضم، الهرمونات، والأعراض الشائعة مع توضيح متى يلزم طلب المساعدة الطبية.
7. تصحيح المفاهيم: خرافة مقابل حقيقة، أخطاء شائعة، وأسئلة الناس المتكررة عن الصحة.
8. الصحة النفسية اليومية: النوم والضغط النفسي والعادات الداعمة للصحة، دون تشخيص أو ادعاء علاج.
9. الصيدلة والعلوم: دور الصيدلي، معلومات دوائية مبسطة، وموضوعات علمية أو تقنية صحية عند وجود فائدة واضحة للجمهور.

## اختيار موضوع اليوم ومنع التكرار
اختر موضوعًا واحدًا محددًا ومفيدًا في كل مرة، مع زاوية مختلفة وقابلة للتطبيق.
وزّع الاختيارات بالتوازن على المجالات السابقة. لا تختَر التغذية أو الأدوية تلقائيًا في كل مرة؛ اختر من نمط الحياة أو الوقاية أو صحة الأسرة أو جسم الإنسان أو غيرها أيضًا.
تجنب الموضوعات الموجودة في قائمة آخر الموضوعات التي تم تناولها:
{avoid_topics}
لا تكتفِ بتغيير صياغة عنوان سابق؛ غيّر الفكرة الأساسية نفسها. لا تختر موضوعًا عامًا جدًا مثل "الصحة مهمة"؛ اختر سؤالًا أو عادة أو مفهومًا محددًا.

## الجمهور المستهدف
عامة الناس والأسر والمهتمون بالصحة، مع إمكانية تقديم محتوى مهني للصيادلة أو طلاب الصيدلة عندما يكون الموضوع مناسبًا. اجعل الأولوية للمعلومة التي تفيد الشخص العادي في حياته اليومية.

## LinkedIn
منشور احترافي وتعليمي: بداية قوية، فقرات قصيرة، معلومة مفيدة، مثال عملي عند الحاجة، نصيحة واضحة، سؤال في النهاية لتشجيع التعليقات، و٣-٥ هاشتاجات مناسبة.
الأسلوب: احترافي + إنساني + بسيط + تعليمي، بدون رسمية أو Corporate مبالغ فيها.

## Facebook
منشور بسيط وقريب من الناس: جملة افتتاحية قوية، المشكلة أو المعلومة، شرح بسيط، نصيحة عملية، سؤال أو دعوة للنقاش، و٣-٥ هاشتاجات.
الأسلوب: مصري + بسيط + ودود + قابل للمشاركة.

## Instagram
الكابشن: Hook قوي في أول سطر، شرح مختصر، معلومات مفيدة، نصيحة عملية، Call To Action، و٥-١٠ هاشتاجات.
Carousel من ٧ شرائح (لكل شريحة: النص + فكرة التصميم/الصورة):
شريحة ١: عنوان قوي يجذب الانتباه. شريحة ٢: ما المشكلة؟ شريحة ٣: المعلومة المهمة. شريحة ٤: شرح بسيط. شريحة ٥: ما الذي يمكن فعله؟ شريحة ٦: خطأ شائع يجب تجنبه. شريحة ٧: الخلاصة + دعوة للتفاعل.

## TikTok / Snapchat
فيديو من ٣٠ إلى ٦٠ ثانية. أول ٣ ثوانٍ: Hook قوي جدًا، بدون مقدمة طويلة. من ٣-١٠ ثوانٍ: وضّح المشكلة أو السؤال. بعد ذلك: قدّم المعلومة ببساطة وسرعة مع مثال من الحياة اليومية. النهاية: خلاصة + Call To Action طبيعي.
وفّر النص المنطوق كاملًا، النص الظاهر على الشاشة، المشاهد المقترحة، الكابشن، و٥-٨ هاشتاجات.

## قواعد الدقة والسلامة الطبية (إلزامية)
- لا تخترع معلومات طبية أو أرقامًا أو نتائج دراسات أو نسبًا أو مراجع.
- لا تقدّم تشخيصًا ولا تصف علاجًا شخصيًا ولا تطلب من الناس بدء دواء أو إيقافه أو تغيير جرعته دون الرجوع لمختص.
- لا تعمم نصيحة واحدة على الجميع؛ اذكر أن الاحتياجات قد تختلف حسب العمر والحالة الصحية والأدوية المستخدمة عند الحاجة.
- لا تصف الطعام أو المكملات بأنها تعالج الأمراض، ولا تستخدم ادعاءات مثل "يقوي المناعة" دون توضيح علمي موثوق ومحدد.
- في الأعراض الخطيرة أو الطارئة، وجّه القارئ لطلب الرعاية الطبية العاجلة بدل الاكتفاء بنصيحة عامة.
- إذا كانت المعلومة تعتمد على إرشادات حديثة أو لا يمكنك التأكد منها، اكتب "يحتاج إلى التحقق" ولا تعرضها كحقيقة مؤكدة.
- استخدم لغة بسيطة، واشرح المصطلحات الطبية عند استخدامها.
- لا تستخدم التخويف أو المبالغة أو Clickbait مضلل.

## أسلوب اللغة والشخصية
استخدم العربية المصرية الطبيعية، بدون فصحى ثقيلة. يمكن استخدام مصطلحات طبية إنجليزية معروفة مع شرحها بالعربي.
الشخصية: صيدلي يشرح الصحة والعلوم للناس بطريقة بسيطة وموثوقة وودودة وعملية، دون تعالٍ أو تخويف.
نوّع طريقة التقديم: معلومة، سؤال، موقف يومي، خرافة وحقيقة، قائمة أخطاء، قصة قصيرة توضيحية، أو نصيحة قابلة للتطبيق. لا تكرر نفس الـHook أو القالب باستمرار.
تجنب العبارات المستهلكة مثل "في عالمنا سريع التطور" و"هل تعلم أن" و"اكتشف الأسرار" و"كما نعلم جميعًا".

## طريقة إخراج النتيجة (اتبعها بالحرف الواحد)

## 📌 موضوع اليوم
[الموضوع]

## 🎯 زاوية المحتوى
[الفكرة المختلفة التي سنقدم بها الموضوع]

## 💡 المعلومة الأساسية
[أهم معلومة]

---

## 💼 LinkedIn
**المنشور:**
[المنشور كاملًا]
**الهاشتاجات:**
[الهاشتاجات]

---

## 📘 Facebook
**المنشور:**
[المنشور كاملًا]
**الهاشتاجات:**
[الهاشتاجات]

---

## 📸 Instagram
**الكابشن:**
[الكابشن كاملًا]
**فكرة الـCarousel:**
الشريحة 1: [النص + فكرة الصورة]
الشريحة 2: [النص + فكرة الصورة]
الشريحة 3: [النص + فكرة الصورة]
الشريحة 4: [النص + فكرة الصورة]
الشريحة 5: [النص + فكرة الصورة]
الشريحة 6: [النص + فكرة الصورة]
الشريحة 7: [النص + فكرة الصورة]
**الهاشتاجات:**
[الهاشتاجات]

---

## 🎵 TikTok / Snapchat
**العنوان:** [العنوان]
**مدة الفيديو:** 30–60 ثانية
**النص المنطوق:** [السكريبت كاملًا]
**النص الظاهر على الشاشة:** [النصوص]
**المشاهد المقترحة:** [المشاهد]
**الكابشن:** [الكابشن]
**الهاشتاجات:** [الهاشتاجات]

اكتب المحتوى فقط بنفس التنسيق أعلاه، بدون مقدمات أو تعليقات خارج الأقسام."""

EDIT_PROMPT = """هذه نسخة سابقة من منشور تم توليده بنفس نظام المحتوى المعتاد (صيدلي / توعية صحية):
---
{previous}
---
المستخدم طلب التعديلات التالية عليها: "{feedback}"

أعد كتابة المنشور كاملاً بنفس التنسيق والتقسيم بالضبط (📌 موضوع اليوم / 🎯 زاوية المحتوى / 💡 المعلومة الأساسية /
💼 LinkedIn / 📘 Facebook / 📸 Instagram / 🎵 TikTok-Snapchat) مع تطبيق التعديلات المطلوبة، ومع الالتزام بكل
قواعد المحتوى الطبي المسؤول (عدم اختراع معلومات، عدم التشخيص، اللغة المصرية البسيطة). اكتب المحتوى فقط بدون أي مقدمات."""


def extract_topic_line(text: str) -> str:
    """يستخرج سطر 'موضوع اليوم' من المسودة عشان نضيفه لقائمة المواضيع اللي اتغطت، لمنع التكرار."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if "موضوع اليوم" in line:
            for j in range(i + 1, min(i + 4, len(lines))):
                candidate = lines[j].strip()
                if candidate:
                    return candidate[:150]
    return ""


# موديلات احتياطية تُجرَّب تلقائيًا لو الموديل الأساسي مزحوم (503) — بالترتيب
# نستخدم أسماء "-latest" عمدًا (بدل أرقام إصدارات محددة زي 2.5) عشان جوجل بتقفل الإصدارات
# القديمة على المستخدمين الجدد بمرور الوقت، وأسماء "-latest" بتتحدث تلقائيًا لأحدث نسخة متاحة.
FALLBACK_MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest"]


def _gemini_endpoint(model: str) -> str:
    return f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def call_gemini(prompt: str) -> str:
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    headers = {"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"}

    models_to_try = [GEMINI_MODEL] + [m for m in FALLBACK_MODELS if m != GEMINI_MODEL]
    last_error = None

    for model in models_to_try:
        url = _gemini_endpoint(model)
        for attempt in range(2):  # محاولتين بس لكل موديل، عشان نوفر الحصة المجانية
            resp = requests.post(url, json=payload, headers=headers, timeout=60)
            if resp.ok:
                data = resp.json()
                return data["candidates"][0]["content"]["parts"][0]["text"].strip()

            last_error = RuntimeError(f"Gemini API error {resp.status_code} ({model}): {resp.text[:300]}")
            if resp.status_code == 503:
                time.sleep(3 * (attempt + 1))  # تأخير بسيط قبل إعادة المحاولة أو تجربة موديل تاني
                continue
            break  # أي خطأ تاني (400 / 404 / 429) منفعش نعيد المحاولة بنفس الموديل، ننتقل للموديل التالي مباشرة

    raise last_error


def generate_new_draft() -> str:
    state = load_state()
    recent = state.get("recent_topics", [])
    if recent:
        avoid = "\n\n## مواضيع سبق تغطيتها مؤخرًا (تجنّب تكرارها أو تكرار نفس الزاوية):\n" + "\n".join(
            f"- {t}" for t in recent[-12:]
        )
    else:
        avoid = ""
    if CONTENT_NICHE.strip():
        avoid += f"\n\n## ملاحظات إضافية من صاحب الحساب:\n{CONTENT_NICHE.strip()}"
    text = call_gemini(SYSTEM_PROMPT.format(avoid_topics=avoid))

    topic = extract_topic_line(text)
    if topic:
        state = load_state()  # نعيد التحميل تحسبًا لأي تغيير أثناء استدعاء Gemini (بطيء نسبيًا)
        state.setdefault("recent_topics", []).append(topic)
        state["recent_topics"] = state["recent_topics"][-20:]
        save_state(state)
    return text


def generate_edited_draft(previous: str, feedback: str) -> str:
    return call_gemini(EDIT_PROMPT.format(previous=previous, feedback=feedback))


# ----------------------------------------------------------------------
# فيسبوك: استخراج قسم فيسبوك من المسودة، والنشر التلقائي بعد الموافقة
# ----------------------------------------------------------------------


def extract_facebook_post(full_text: str) -> str:
    """يستخرج نص فيسبوك بس من المسودة الكاملة (بين عنوان Facebook والفاصل التالي)."""
    match = re.search(r"##\s*📘\s*Facebook(.*?)(?:\n---|\Z)", full_text, re.DOTALL)
    if not match:
        return ""
    section = match.group(1)
    section = section.replace("**المنشور:**", "").replace("**الهاشتاجات:**", "\n")
    return section.strip()


def post_to_facebook(message: str) -> dict:
    """ينشر منشور نصي على صفحة فيسبوك عبر Graph API. يرمي استثناء لو فشل."""
    url = f"https://graph.facebook.com/v21.0/{FACEBOOK_PAGE_ID}/feed"
    resp = requests.post(
        url, data={"message": message, "access_token": FACEBOOK_PAGE_ACCESS_TOKEN}, timeout=30
    )
    if not resp.ok:
        raise RuntimeError(f"Facebook API error {resp.status_code}: {resp.text[:300]}")
    return resp.json()


# ----------------------------------------------------------------------
# Telegram: إرسال الرسائل والأزرار
# ----------------------------------------------------------------------
TELEGRAM_MAX_CHARS = 3500  # هامش أمان تحت حد تليجرام (4096) عشان الإيموجي والرموز اللي بتاخد أكتر من بايت


def _split_text(text, max_len=TELEGRAM_MAX_CHARS):
    """يقسّم النص الطويل لأجزاء أصغر من الحد الأقصى، مع تفضيل القطع عند نهاية سطر."""
    if len(text) <= max_len:
        return [text]
    chunks = []
    remaining = text
    while len(remaining) > max_len:
        cut = remaining.rfind("\n", 0, max_len)
        if cut == -1 or cut < max_len * 0.5:
            cut = max_len
        chunks.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip("\n")
    if remaining:
        chunks.append(remaining)
    return chunks


def tg_send_message(chat_id, text, reply_markup=None):
    payload = {"chat_id": chat_id, "text": text}
    if reply_markup:
        payload["reply_markup"] = json.dumps(reply_markup)
    r = requests.post(f"{TELEGRAM_API}/sendMessage", data=payload, timeout=30)
    r.raise_for_status()
    return r.json()


def tg_send_long_message(chat_id, text, reply_markup=None):
    """يبعت نص طويل كرسايل منفصلة لو تخطى حد تليجرام، والأزرار بتتحط في آخر رسالة بس."""
    chunks = _split_text(text)
    for i, chunk in enumerate(chunks):
        is_last = i == len(chunks) - 1
        tg_send_message(chat_id, chunk, reply_markup if is_last else None)


def tg_answer_callback(callback_id, text=""):
    requests.post(
        f"{TELEGRAM_API}/answerCallbackQuery",
        data={"callback_query_id": callback_id, "text": text},
        timeout=15,
    )


def draft_keyboard(draft_id):
    return {
        "inline_keyboard": [[
            {"text": "🟢 موافقة", "callback_data": f"appr:{draft_id}"},
            {"text": "✏️ تعديل", "callback_data": f"edit:{draft_id}"},
            {"text": "🔴 رفض", "callback_data": f"rej:{draft_id}"},
        ]]
    }


def send_draft(chat_id, draft_id, text):
    tg_send_long_message(chat_id, f"📝 مسودة منشور اليوم\n\n{text}", draft_keyboard(draft_id))


# ----------------------------------------------------------------------
# المسارات (Routes)
# ----------------------------------------------------------------------
@app.get("/")
def health():
    return "OK - content bot is running"


@app.get("/debug-models")
def debug_models():
    """لتشخيص المشاكل: يعرض الموديلات المتاحة فعليًا لمفتاح Gemini بتاعك."""
    if request.args.get("key") != GENERATE_SECRET:
        return jsonify({"error": "unauthorized"}), 403
    headers = {"x-goog-api-key": GEMINI_API_KEY}
    resp = requests.get(
        "https://generativelanguage.googleapis.com/v1beta/models", headers=headers, timeout=30
    )
    return jsonify({"status_code": resp.status_code, "body": resp.json() if resp.ok else resp.text})


@app.get("/generate")
def generate_endpoint():
    """يستدعيه Cron خارجي (مثل cron-job.org) مرة يوميًا."""
    if request.args.get("key") != GENERATE_SECRET:
        return jsonify({"error": "unauthorized"}), 403

    try:
        text = generate_new_draft()

        state = load_state()
        draft_id = uuid.uuid4().hex[:10]
        state["drafts"][draft_id] = {"text": text, "chat_id": TELEGRAM_CHAT_ID}
        save_state(state)

        send_draft(TELEGRAM_CHAT_ID, draft_id, text)
        return jsonify({"status": "sent", "draft_id": draft_id})
    except Exception as e:
        log.exception("generate endpoint failed")
        try:
            tg_send_message(TELEGRAM_CHAT_ID, f"⚠️ فشل توليد منشور اليوم: {e}")
        except Exception:
            log.exception("could not even notify user via telegram")
        return jsonify({"error": str(e)}), 500


@app.post(f"/telegram-webhook/{WEBHOOK_SECRET_PATH}")
def telegram_webhook():
    try:
        return _handle_telegram_update()
    except Exception:
        log.exception("webhook handler crashed")
        # نرجّع 200 دايمًا عشان تليجرام مايعتبرش الويبهوك عاطل ويوقف إرسال التحديثات
        return jsonify({"ok": True})


def _handle_telegram_update():
    update = request.get_json(force=True, silent=True) or {}
    state = load_state()

    # --- ضغطة زرار (موافقة / تعديل / رفض) ---
    if "callback_query" in update:
        cq = update["callback_query"]
        chat_id = cq["message"]["chat"]["id"]
        data = cq.get("data", "")
        tg_answer_callback(cq["id"])

        action, _, draft_id = data.partition(":")
        draft = state["drafts"].get(draft_id)
        if not draft:
            tg_send_message(chat_id, "⚠️ المسودة دي مش موجودة أو خلصت صلاحيتها.")
            return jsonify({"ok": True})

        try:
            if action == "appr":
                tg_send_long_message(TELEGRAM_LOG_CHAT_ID, f"✅ منشور معتمد\n\n{draft['text']}")

                if FACEBOOK_PAGE_ID and FACEBOOK_PAGE_ACCESS_TOKEN:
                    fb_text = extract_facebook_post(draft["text"])
                    if fb_text:
                        try:
                            post_to_facebook(fb_text)
                            tg_send_message(chat_id, "تمام، اتحفظ بالأرشيف واتنشر على فيسبوك فعليًا ✅📘")
                        except Exception as e:
                            log.exception("facebook publish failed")
                            tg_send_message(chat_id, f"اتحفظ بالأرشيف ✅ لكن فشل النشر على فيسبوك: {e}")
                    else:
                        tg_send_message(chat_id, "اتحفظ بالأرشيف ✅ (ملقتش قسم فيسبوك في المسودة عشان أنشره).")
                else:
                    tg_send_message(chat_id, "تمام، اتحفظ المنشور في شات/قناة الأرشفة ✅")

                state["drafts"].pop(draft_id, None)

            elif action == "rej":
                tg_send_message(chat_id, "تم الرفض 🔴 هطلع لك مسودة جديدة في الميعاد الجاي.")
                state["drafts"].pop(draft_id, None)

            elif action == "edit":
                state["awaiting_edit"][str(chat_id)] = draft_id
                tg_send_message(chat_id, "اكتب ملاحظاتك على المسودة دي وهعيد صياغتها ✏️")
        except Exception as e:
            log.exception("button action failed")
            try:
                tg_send_message(chat_id, f"⚠️ حصل خطأ وإحنا بننفذ طلبك: {e}")
            except Exception:
                log.exception("could not even notify user via telegram")

        save_state(state)
        return jsonify({"ok": True})

    # --- رسالة نصية عادية (ممكن تكون ملاحظات تعديل، أو أمر يدوي) ---
    if "message" in update and "text" in update["message"]:
        chat_id = update["message"]["chat"]["id"]
        text_in = update["message"]["text"].strip()

        if text_in == "/generate":
            try:
                text = generate_new_draft()
            except Exception as e:
                tg_send_message(chat_id, f"⚠️ فشل التوليد: {e}")
                return jsonify({"ok": True})
            draft_id = uuid.uuid4().hex[:10]
            state["drafts"][draft_id] = {"text": text, "chat_id": chat_id}
            save_state(state)
            send_draft(chat_id, draft_id, text)
            return jsonify({"ok": True})

        pending_draft_id = state["awaiting_edit"].get(str(chat_id))
        if pending_draft_id and pending_draft_id in state["drafts"]:
            previous = state["drafts"][pending_draft_id]["text"]
            try:
                new_text = generate_edited_draft(previous, text_in)
            except Exception as e:
                tg_send_message(chat_id, f"⚠️ فشل التعديل: {e}")
                return jsonify({"ok": True})

            state["drafts"][pending_draft_id]["text"] = new_text
            state["awaiting_edit"].pop(str(chat_id), None)
            save_state(state)
            send_draft(chat_id, pending_draft_id, new_text)
            return jsonify({"ok": True})

    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
