"""Turn a question into beats, then into the whiteboard scene model.

Scene model (matches the reference client):
  item = {id, bounds:[x,y,w,h], marks:[mark]}
  mark = {kind: TEXT|STROKE|FILL, color, opacity?, path?, width?,
          runs?:[{text, at:[x,y], width, size, font}], rules?:[{from,to,width}],
          characters?, direction?, hasHalo?}
"""
import hashlib, json, os, re, time, traceback, urllib.error, urllib.request

# World units are scaled so one box is 594 wide: the reference camera class
# assumes a 600-wide frame and zooms by viewport_width/(600+36), so a 594-wide box
# fills a phone screen at that zoom with the same margins their app leaves.
W = 594                     # box width
PAD = 30
FS = 32                     # font size
CHAR_W = 15.0               # rough advance at FS, used only to size the box
LINE_H = 50
GAP = 84
COL_X = 162
TOP_Y = 144
TINTS = {"yellow": "#fff3bf", "green": "#d8f3dc", "blue": "#dbe9ff", "pink": "#ffe0ec", "none": None}

GROQ_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GEMINI_KEY = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
GROQ_MODEL = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")
GROQ_BASE = os.environ.get("GROQ_BASE", "https://api.groq.com/openai/v1").rstrip("/")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
# Google retires model names for new keys ("no longer available to new users"), so the
# text model is a short list tried in order rather than one hard-coded name.
TEXT_MODELS = [m.strip() for m in os.environ.get(
    "GEMINI_TEXT_MODEL", "gemini-flash-latest,gemini-3.5-flash,gemini-3.1-flash-lite,gemini-2.5-flash-lite"
).split(",") if m.strip()]
POLLINATIONS = os.environ.get("POLLINATIONS", "1") != "0"
POLL_BASE = os.environ.get("POLLINATIONS_BASE", "https://text.pollinations.ai").rstrip("/")
# the aliases rotate and a retired one answers 400 "Invalid model or alias", so a
# short list is tried in order rather than one hard-coded name
POLL_MODELS = [m.strip() for m in os.environ.get(
    "POLLINATIONS_MODEL", "gemini,openai-fast,mistral").split(",") if m.strip()] or ["gemini"]
OFFLINE = os.environ.get("OFFLINE_OUTLINE", "") == "1"
LAST_BACKEND = None      # who actually answered the last plan, for START/DONE
LAST_WHY = ""            # why every backend failed, so the board can say it


class PlannerError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def backend():
    try:
        import tts as _tts
        if _tts.KEY_POOL:
            return "gemini-pool:" + (TEXT_MODELS[0] if TEXT_MODELS else "gemini")
    except Exception:
        pass
    if GROQ_KEY:
        return "groq:" + GROQ_MODEL
    if GEMINI_KEY:
        return "gemini:" + GEMINI_MODEL
    if POLLINATIONS:
        return "pollinations:openai"
    if OFFLINE:
        return "offline"
    return "none"


SYSTEM = (
    "انت مدرّس مصري بيشرح على سبورة بيضا. بترد بـ JSON صحيح واحد بس، من غير أي كلام حواليه.\n"
    "الشكل المطلوب:\n"
    '{"title":"عنوان قصير", "beats":[{"say":"جملة واحدة تتقال بصوت عالي بالمصري", '
    '"boxes":[{"text":"نص قصير على السبورة، ممكن سطرين بـ \\\\n", "tint":"none|yellow|green|blue|pink", '
    '"highlight":false, "arrow_from":null}]}]}\n'
    "قواعد: من 4 لـ 6 beats. كل beat جملة واحدة قصيرة. الصندوق نصه قصير (أقل من 90 حرف). "
    "arrow_from رقم الصندوق اللي السهم يطلع منه (0 أول صندوق في الدرس) أو null. "
    "أول beat فيه صندوق العنوان. اتكلم مصري بسيط واشرح بمثال."
)


USER_AGENT = "mohamed-salah-board/1.0 (+https://github.com/salah83478/mohamed-salah-board)"


def _http_json(url, payload, headers, timeout=45):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", USER_AGENT)   # Cloudflare rejects the default urllib agent
    for k, v in headers.items():
        req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as f:
        raw = f.read()
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        raise PlannerError("bad_model_output", "رد الموديل مش JSON: " + raw[:120].decode("utf-8", "replace"))


def _parse_json(text):
    """The first complete JSON object in the model's answer, and nothing after it.

    A greedy \{.*\} swallowed two objects back to back and produced
    "Extra data: line 1 column 904", which reached the student as a failure.
    raw_decode stops at the end of the first real object instead.
    """
    if not text:
        raise PlannerError("bad_model_output", "الموديل رجع رد فاضي")
    txt = str(text).strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```[a-zA-Z]*\s*|```$", "", txt).strip()
    dec = json.JSONDecoder()
    for m in re.finditer(r"[\{\[]", txt):
        try:
            obj, _end = dec.raw_decode(txt[m.start():])
        except ValueError:
            continue
        if isinstance(obj, (dict, list)):
            return obj
    raise PlannerError("bad_model_output", "مفيش جيسون سليم في رد الموديل")


def _ask_groq(question, system=None):
    body = {
        "model": GROQ_MODEL,
        "temperature": 0.5,
        "max_tokens": 1400,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system or SYSTEM},
                     {"role": "user", "content": "الموضوع: " + question}],
    }
    try:
        out = _http_json(GROQ_BASE + "/chat/completions", body,
                         {"Authorization": "Bearer " + GROQ_KEY})
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode("utf-8", "replace")
        code = "rate_limited" if e.code == 429 else "model_error"
        raise PlannerError(code, "Groq رد %s: %s" % (e.code, detail))
    except (urllib.error.URLError, TimeoutError) as e:
        raise PlannerError("model_unreachable", "مش قادر أوصل لـ Groq: %s" % e)
    return out["choices"][0]["message"]["content"]


def _ask_gemini(question, system=None):
    url = ("https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent?key=%s"
           % (GEMINI_MODEL, GEMINI_KEY))
    body = {
        "system_instruction": {"parts": [{"text": system or SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": "الموضوع: " + question}]}],
        "generationConfig": {"temperature": 0.5, "maxOutputTokens": 2048,
                             "responseMimeType": "application/json"},
    }
    try:
        out = _http_json(url, body, {})
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode("utf-8", "replace")
        code = "rate_limited" if e.code == 429 else "model_error"
        raise PlannerError(code, "Gemini رد %s: %s" % (e.code, detail))
    except (urllib.error.URLError, TimeoutError) as e:
        raise PlannerError("model_unreachable", "مش قادر أوصل لـ Gemini: %s" % e)
    try:
        return out["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError):
        raise PlannerError("bad_model_output", "رد Gemini مفيهوش نص")


def _ask_gemini_pool(question, system=None, max_tokens=None, timeout=90):
    """Gemini 2.5 Flash through the same key pool the voice uses.

    Each project has its own free daily quota for text as well as for voice, and the
    text quota is far larger than Groq's 100 a day. A key whose text quota is gone is
    marked for text only, so it keeps voicing lessons.
    """
    import tts as _tts                       # the pool lives with the voice
    keys = _tts.usable_keys('text')
    if not keys:
        raise PlannerError("rate_limited", "خلص الحد اليومي للنص على كل المفاتيح")
    last = None
    for _i, key in keys:
      for _mi, model in enumerate(TEXT_MODELS):
        url = ("https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"
               % model)
        body = {
            "system_instruction": {"parts": [{"text": system or SYSTEM}]},
            "contents": [{"role": "user", "parts": [{"text": "الموضوع: " + question}]}],
            "generationConfig": {"temperature": 0.55,
                                 "maxOutputTokens": max_tokens or 8192,
                                 "responseMimeType": "application/json",
                                 "thinkingConfig": {"thinkingBudget": 0}},
        }
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", USER_AGENT)
        req.add_header("x-goog-api-key", key)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as f:
                raw = f.read()
            try:
                out = json.loads(raw.decode("utf-8"))
            except ValueError:
                raise PlannerError("bad_model_output", "رد Gemini مش JSON")
        except urllib.error.HTTPError as e:
            try:
                raw = e.read()
            except Exception:
                raw = b""
            e._body_read = raw
            if e.code == 429 and (b'per day limit' in raw or b'RESOURCE_EXHAUSTED' in raw):
                _tts.spend_key(key, _tts._reset_after(e), 'text')
                last = e
                break                       # this key is out for text today: next key
            if e.code == 404:
                continue                    # retired model name: try the next one
            detail = raw[:200].decode("utf-8", "replace")
            code = "rate_limited" if e.code == 429 else "model_error"
            raise PlannerError(code, "Gemini رد %s: %s" % (e.code, detail))
        except (urllib.error.URLError, TimeoutError) as e:
            raise PlannerError("model_unreachable", "مش قادر أوصل لـ Gemini: %s" % e)
        try:
            return out["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError):
            raise PlannerError("bad_model_output", "رد Gemini مفيهوش نص")
    raise PlannerError("rate_limited", "خلص الحد اليومي للنص على كل المفاتيح (%s)" % (last,))


def _ask_pollinations(question, system=None, max_tokens=1400, timeout=45, attempts=3):
    """No-key free endpoint (community, no SLA). Keeps the tutor usable with zero setup."""
    body = {
        "model": POLL_MODELS[0], "temperature": 0.5, "max_tokens": max_tokens,
        "messages": [{"role": "system", "content": system or SYSTEM},
                     {"role": "user", "content": "الموضوع: " + question}],
    }
    last = None
    for attempt in range(max(1, attempts)):
        try:
            out = _http_json(POLL_BASE + "/openai", body,
                             {"Referer": "https://mohamed-salah-board.onrender.com/"},
                             timeout=timeout)
            last = None
            break
        except urllib.error.HTTPError as e:
            detail = e.read()[:160].decode("utf-8", "replace")
            last = PlannerError("rate_limited" if e.code in (402, 429) else "model_error",
                                "الموديل المجاني مشغول (%s). جرّب تاني بعد شوية أو استخدم الدرس التجريبي." % e.code)
            if e.code == 404 and len(POLL_MODELS) > 1:
                POLL_MODELS.append(POLL_MODELS.pop(0))
                body["model"] = POLL_MODELS[0]
                continue
            if e.code == 400 and b"Invalid model" in detail.encode("utf-8", "replace"):
                # a retired alias: move to the next name in the list and try again
                if len(POLL_MODELS) > 1:
                    POLL_MODELS.append(POLL_MODELS.pop(0))
                    body["model"] = POLL_MODELS[0]
                    continue
            if e.code == 400 and max_tokens > 4000:
                max_tokens = 4000       # the free model refuses a big token cap
                continue
            if e.code == 402:
                # one reply per 45s per network, shared by everyone on the host: fail
                # fast so the chain moves on instead of making the student wait
                raise last
            if e.code not in (429, 503, 502, 500):
                raise last
        except (urllib.error.URLError, TimeoutError) as e:
            last = PlannerError("model_unreachable", "مش قادر أوصل للموديل: %s" % e)
        if attempt < max(1, attempts) - 1:
            import time as _t
            _t.sleep(2 + attempt * 2)
    if last:
        raise last
    try:
        return out["choices"][0]["message"]["content"]
    except (KeyError, IndexError):
        raise PlannerError("bad_model_output", "رد الموديل مفيهوش نص")


SAMPLE = {
    "title": "الخلية",
    "beats": [
        {"say": "النهاردة هنتكلم عن الخلية، وهي أصغر وحدة في الكائن الحي.",
         "boxes": [{"text": "الخلية\nأصغر وحدة بناء في الكائن الحي", "tint": "blue",
                    "highlight": False, "arrow_from": None}]},
        {"say": "الخلية فيها نواة، والنواة دي اللي شايلة المادة الوراثية الـ DNA.",
         "boxes": [{"text": "النواة\nفيها المادة الوراثية DNA", "tint": "none",
                    "highlight": False, "arrow_from": 0}]},
        {"say": "وحوالين النواة فيه سيتوبلازم، وغشاء بيظبط اللي داخل واللي خارج.",
         "boxes": [{"text": "السيتوبلازم\nتفاعلات الخلية بتحصل فيه", "tint": "none",
                    "highlight": False, "arrow_from": 0},
                   {"text": "الغشاء البلازمي\nينظّم دخول وخروج المواد", "tint": "none",
                    "highlight": False, "arrow_from": 1}]},
        {"say": "يعني الخلية زي مصنع صغير: النواة الإدارة، والسيتوبلازم الورشة، والغشاء الباب.",
         "boxes": [{"text": "الخلية = مصنع صغير\nالنواة إدارة · السيتوبلازم ورشة · الغشاء باب",
                    "tint": "yellow", "highlight": True, "arrow_from": 0}]},
    ],
}


def _offline_beats(question):
    """No key: an honest skeleton, clearly labelled as such on the board."""
    q = (question or "الدرس").strip()
    return {"title": q[:40], "beats": [
        {"say": "هنشوف الموضوع بشكل مبدئي: %s. من غير مفتاح موديل مش هقدر أشرح بمصداقية." % q,
         "boxes": [{"text": q[:60] + "\nشرح مبدئي", "tint": "blue", "highlight": False,
                    "arrow_from": None}]},
        {"say": "عشان الشرح الحقيقي يشتغل، لازم مفتاح مجاني من Groq أو Google AI Studio.",
         "boxes": [{"text": "محتاج مفتاح مجاني\nGroq أو Google AI Studio", "tint": "yellow",
                    "highlight": True, "arrow_from": 0}]},
    ]}


WHOLE_SYSTEM = (
    "انت مدرس مصري شاطر بتحضر شرح درس كامل على سبورة بيضا، والشرح ده الطالب هيتعلم منه فعلاً مش ملخص.\n"
    "بترد بـ JSON صحيح واحد بس، من غير أي كلام حواليه. الدرس المطلوب: {lesson}\n"
    'الشكل المطلوب: {{"segments":[{{"title":"عنوان الجزء","beats":[{{"say":"كلام يتقال بصوت عالي بالمصري",'
    '"boxes":[{{"text":"نص على السبورة","tint":"none|yellow|green|blue|pink","highlight":false}}]}}]}}]}}\n'
    "من 4 لـ 6 اجزاء. كل جزء بيشرح فكرة واحدة بس، وبيمشي بالترتيب ده:\n"
    "1) يعني ايه: جملتين كاملين يوضحوا الفكرة بلغة بسيطة، مش عنوان ولا تسمية.\n"
    "2) ليه مهمة او جاية منين: سبب وجودها او القاعدة اللي بتحكمها.\n"
    "3) مثال محلول خطوة خطوة: كل خطوة في beat لوحدها، وكل خطوة في صندوق لوحدها، بالأرقام او الخطوات الحقيقية.\n"
    "4) الغلطة الشائعة اللي الطلبة بيقعوا فيها، وازاي يتجنبوها.\n"
    "كل جزء من 3 لـ 5 beats، وكل beat فيه (say) طويل: من جملتين لاربع جمل كاملة، ومجموع كلام الجزء من 70 لـ 110 ثانية قراءة. "
    "الصندوق بيشيل جملة كاملة مفيدة (من 40 لـ 160 حرف) مش كلمتين. الدرس كله من 18 لـ 28 صندوق.\n"
    "اتكلم مصري بسيط زي مدرس بيفهم طالبه، واشرح بمثال من حياته. اول جزء مقدمة قصيرة، واخر جزء خاتمة فيها تلخيص وتشجيع.\n"
    "الرسم: لو الدرس محتاج رسمة (دايرة كهربية، خلية، رسم بياني، شكل هندسي)، حط جوه الـ beat \"diagram\" فيه "
    '"w":560,"h":340 و "marks" كل واحدة منها {{"kind":"STROKE"|"FILL","color":"black|blue|red|green|orange","width":3,"path":"SVG path"}}. '
    "المسار كله أوامر كبيرة (M L C A Z) وإحداثياته من 0 لـ 560 عرضياً ومن 0 لـ 340 رأسياً، وميخرجش بره.\n"
    "أمثلة:\n"
    'دايرة: {{"kind":"STROKE","width":4,"path":"M280 30 C380 30 430 90 430 170 C430 250 380 310 280 310 C180 310 130 250 130 170 C130 90 180 30 280 30 Z"}}\n'
    'سهم: مسار للجسم {{"kind":"STROKE","width":3,"path":"M120 300 L440 300"}} وراسه {{"kind":"FILL","path":"M440 288 L470 300 L440 312 Z"}}\n'
    'محاور: {{"kind":"STROKE","width":3,"path":"M90 40 L90 300 L480 300"}} ومنحنى {{"kind":"STROKE","width":4,"color":"blue","path":"M90 300 C180 300 220 140 300 120 C360 105 420 90 470 80"}}\n'
    "ممنوع أي خط يعدي فوق صندوق كلام. لو مش قادر ترسمها نضيفة، متحطهاش خالص."
)



ACAD_SYSTEM = (
    "انت مدرس مصري شاطر بتحضر درس على سبورة بيضا، والدرس ده الطالب هيتعلم منه فعلاً.\n"
    "بترد بـ JSON صحيح واحد بس، من غير أي كلام حواليه، بالشكل ده بالظبط:\n"
    '{{"title":"عنوان الدرس","language":"ar","steps":[{{"say":"جملة واحدة تتقال بصوت عالي بالمصري",'
    '"draw":[{{"type":"heading","text":"..."}},{{"type":"bullets","items":["...","..."]}}]}}]}}\n'
    "الدرس: {lesson}\n"
    "من 5 لـ 7 steps. كل step فيه (say) من جملتين لاربع جمل كاملة بالمصري، و(draw) من 1 لـ 3 blocks. "
    "استخدم انواع الـ blocks دي زي ما هي: title, heading, bullets, flow, table, doodles, note, "
    "correction, equation, keybox, divider, graph, chart, venn, cycle, timeline, tree, mindmap, atom, code, work. "
    "الـ flow بياخد nodes و direction (h أو v). الـ table بياخد header و rows. الـ bullets بياخد items. "
    "الـ correction بياخد wrong و right. الـ equation بياخد text فيه المعادلة نفسها. "
    "لو الدرس فيه معادلة اكتبها equation، ولو فيه رسمة أو علاقة استخدم flow أو cycle أو venn أو timeline "
    "أو tree أو graph، ولو فيه أرقام جدولها table. ممنوع تسيب الدرس كله كلام في صناديق.\n"
    "ولو الدرس عن علاقة بين كميتين (زي القوة مع المسافة، أو الجهد مع التيار) فبلوك graph إجباري مش اختياري،\n"
    "وحط نصه اسم العلاقة زي: القوة مع المسافة.\n"
    "الترتيب: خطوة 1 عنوان + خريطة الدرس، وبعدها كل فكرة في خطوة، ومثال محلول خطوة خطوة (كل خطوة في block)، "
    "وخطوة أخيرة فيها الغلطة الشائعة (correction) وخلاصة (keybox). اتكلم مصري بسيط."
)

ACAD_SYSTEM_COMPACT = (
    "انت مدرس مصري بتحضر درس على سبورة بيضا في طلب واحد قصير. بترد بـ JSON صحيح واحد بس.\n"
    'الشكل: {{"title":"...","language":"ar","steps":[{{"say":"كلام بصوت عالي بالمصري","draw":[{{"type":"heading","text":"..."}}]}}]}}\n'
    "الدرس: {lesson}\n"
    "بالظبط 5 steps، كل step جملتين و2 blocks. استخدم heading و bullets و keybox و equation أو flow "
    "حسب الدرس. الجزء الأخير فيه correction و keybox. "
    "ولو الدرس عن علاقة بين كميتين لازم block من نوع graph بنص اسم العلاقة، ده إجباري. "
    "ممنوع أي كلام حوالين الـ JSON."
)

WHOLE_SYSTEM_COMPACT = (
    "انت مدرس مصري بتحضر شرح درس على سبورة بيضا في طلب واحد قصير. بترد بـ JSON صحيح واحد بس.\n"
    "الدرس: {lesson}\n"
    'الشكل: {{"segments":[{{"title":"عنوان الجزء","beats":[{{"say":"كلام بصوت عالي بالمصري","boxes":[{{"text":"نص الصبورة"}}]}}]}}]}}\n'
    "بالظبط 4 اجزاء، وكل جزء 3 beats، وكل beat صندوق واحد. الكلام في كل beat جملتين كاملين يشرحوا الفكرة، "
    "والصندوق جملة كاملة من 40 لـ 150 حرف. الجزء الأول مقدمة والأخير خاتمة وتلخيص. "
    "اتكلم مصري بسيط، وادّي مثال محلول بخطواته في الجزء الثالث. ممنوع أي كلام حوالين الـ JSON."
)


def offline_lesson(lesson_title):
    """No model at all: an honest four-part skeleton so a student always gets a lesson."""
    t = (lesson_title or "الدرس").strip()[:60]
    return [
        {"title": "مقدمة", "beats": [
            {"say": "النهاردة هنتكلم عن " + t + "، وهنقسمه لأربع خطوات.",
             "boxes": [{"text": t + "\nخطة الدرس", "tint": "blue", "highlight": False}]},
            {"say": "الخطوات: تعريف، ثم الفكرة الأساسية، ثم مثال، وبعدين ملخص.",
             "boxes": [{"text": "تعريف ← الفكرة ← مثال ← ملخص", "tint": "none", "highlight": True}]},
        ]},
        {"title": "تعريف", "beats": [
            {"say": "نبدأ بتعريف " + t + " في جملة واحدة واضحة.",
             "boxes": [{"text": t + "\nتعريفه في جملة", "tint": "yellow", "highlight": False}]},
        ]},
        {"title": "الفكرة الأساسية", "beats": [
            {"say": "بعد كده الفكرة الأساسية اللي الدرس كله مبني عليها.",
             "boxes": [{"text": "الفكرة الأساسية\nاللي الدرس مبني عليها", "tint": "none", "highlight": False}]},
        ]},
        {"title": "مثال وخاتمة", "beats": [
            {"say": "وندّي مثال سريع، وبعدها ملخص صغير.",
             "boxes": [{"text": "مثال\nثم ملخص", "tint": "green", "highlight": False}]},
            {"say": "الشرح الكامل محتاج مفتاح الموديل. الخطة دي جاهزة والمحتوى يتكمل أول ما الموديل يرجع.",
             "boxes": [{"text": "الشرح الكامل لما الموديل يرجع", "tint": "pink", "highlight": False}]},
        ]},
    ]




# ---------------------------------------------------------------------------
# The warm plan cache: a lesson that was planned once is painted from disk next
# time, with no model call at all. A free Render instance restarts often and its
# disk is wiped, so the plans for the lessons a student is most likely to open
# are shipped in the image under server/seed/plans and indexed at boot. That is
# what makes a tap paint in under a second instead of waiting on a model.
# ---------------------------------------------------------------------------
SEED_PLANS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed", "plans")
RUNTIME_PLANS = os.path.join(os.environ.get("TTS_CACHE",
                             os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache")), "plans")
_seed_index = None
_memo = {}


def _norm_tag(tag):
    return re.sub(r"\s+", " ", str(tag or "")).strip().lower()


def _plan_key(tag):
    return hashlib.sha1(_norm_tag(tag).encode("utf-8")).hexdigest()[:20]


def _seed_index_load():
    """Read every shipped plan once and index it by its tag, its aliases, and the
    lesson title alone (so the same lesson under another track still hits)."""
    global _seed_index
    if _seed_index is not None:
        return _seed_index
    idx = {}
    try:
        names = sorted(os.listdir(SEED_PLANS))
    except OSError:
        names = []
    for name in names:
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(SEED_PLANS, name), encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            continue
        segs = d.get("segments") or []
        if not segs and d.get("steps"):
            try:
                segs = _segments_from_steps(d)      # a seed written in AcadAI's format
            except Exception as e:                  # noqa: BLE001
                print("seed %s did not compile: %r" % (name, e), flush=True)
                segs = []
        if not segs:
            continue
        keys = [d.get("tag") or ""] + list(d.get("aliases") or [])
        for k in keys:
            k = _norm_tag(k)
            if not k:
                continue
            idx[k] = segs
            if "|" in k:
                idx[k.split("|")[-1]] = segs        # title-only key
    print("warm plans: %d keys from %s" % (len(idx), SEED_PLANS), flush=True)
    _seed_index = idx
    return idx


def plan_cache_get(tag):
    t = _norm_tag(tag)
    if not t:
        return None
    if t in _memo:
        return _memo[t]
    try:
        with open(os.path.join(RUNTIME_PLANS, _plan_key(t) + ".json"), encoding="utf-8") as f:
            d = json.load(f)
        segs = d.get("segments") or []
        if not segs and d.get("steps"):
            segs = _segments_from_steps(d)
        if segs:
            _memo[t] = segs
            return segs
    except (OSError, ValueError):
        pass
    idx = _seed_index_load()
    for k in (t, t.split("|")[-1]):
        if k in idx:
            _memo[t] = idx[k]
            return idx[k]
    return None


def plan_cache_set(tag, segments):
    t = _norm_tag(tag)
    if not t or not segments:
        return
    _memo[t] = segments
    try:
        os.makedirs(RUNTIME_PLANS, exist_ok=True)
        tmp = os.path.join(RUNTIME_PLANS, _plan_key(t) + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"tag": tag, "segments": segments, "at": time.time()}, f, ensure_ascii=False)
        os.replace(tmp, os.path.join(RUNTIME_PLANS, _plan_key(t) + ".json"))
    except (OSError, ValueError, TypeError):
        pass


# a light pass over the words a model most often gets wrong, so a typo never
# reaches the board in front of the student
AR_FIX = {
    "العطيات": "المعطيات", "المعطياث": "المعطيات", "الطييات": "المعطيات",
    "المسئلة": "المسألة", "مسئلة": "مسألة",
    "السرعه": "السرعة", "الزاويه": "الزاوية", "الطاقه": "الطاقة",
    "القوه": "القوة", "الحركه": "الحركة", "الكتله": "الكتلة",
    "المقاومه": "المقاومة", "الجهدد": "الجهد", "التيارر": "التيار",
    "الكهربيه": "الكهربية", "المغناطيسيه": "المغناطيسية",
    "الخليه": "الخلية", "النواه": "النواة", "السيتوبلازمم": "السيتوبلازم",
    "الالكترون": "الإلكترون", "الالكترونات": "الإلكترونات",
    "المعادله": "المعادلة", "الناتجج": "الناتج", "المطلوبب": "المطلوب",
}


def _fix_arabic(text):
    t = str(text or "")
    for bad, good in AR_FIX.items():
        if bad in t:
            t = t.replace(bad, good)
    return t


def _race_plan(prompt, lesson, timeout_gemini=110, timeout_poll=45):
    """Two free backends raced: the first usable plan wins.

    Gemini gives the deeper lesson but its first token can take a minute; pollinations
    answers in about fifteen seconds with a compact but real lesson. A student should
    not wait ninety seconds to see a box, so both run at once and the fastest valid
    answer is used.
    """
    import threading
    box = {}
    lock = threading.Lock()

    def take(name, raw):
        if not raw:
            return
        try:
            data = _parse_json(raw)
        except PlannerError:
            return
        segs = data.get("segments") if isinstance(data, dict) else data
        if not segs:
            return
        with lock:
            if "pick" not in box:
                box["pick"] = (name, data)
                box["at"] = time.time()

    def run_gemini():
        try:
            take("gemini-pool", _ask_gemini_pool(prompt, WHOLE_SYSTEM.format(lesson=lesson),
                                                 max_tokens=8192, timeout=timeout_gemini))
        except Exception:
            pass

    def run_poll():
        try:
            take("pollinations", _ask_pollinations(prompt, WHOLE_SYSTEM_COMPACT.format(lesson=lesson),
                                                   max_tokens=8000, timeout=timeout_poll))
        except Exception:
            pass

    started = time.time()
    threads = [threading.Thread(target=run_gemini, daemon=True),
               threading.Thread(target=run_poll, daemon=True)]
    for t in threads:
        t.start()
    while time.time() - started < max(timeout_gemini, timeout_poll) + 5:
        with lock:
            if "pick" in box:
                return box["pick"]
        time.sleep(0.25)
    return (None, None)



def _segments_from_steps(data, lesson_title=""):
    """AcadAI's {title, language, steps[]} -> our segments, drawn by blocks.py.

    Four steps to a segment keeps the part indicator honest without touching the
    marks: the page is laid out once for the whole lesson, so nothing is redrawn.
    """
    import blocks as _blocks
    beats, _end = _blocks.compile_lesson(data, 110)
    if not beats:
        return offline_lesson(lesson_title)
    title = str(data.get("title") or lesson_title or "الدرس")[:60]
    out, chunk = [], []
    for bt in beats:
        chunk.append(bt)
        if len(chunk) >= 4:
            out.append(chunk)
            chunk = []
    if chunk:
        out.append(chunk)
    segs = []
    for i, group in enumerate(out):
        head = ""
        for bt in group:
            for it in bt.get("items") or []:
                for m in it.get("marks") or []:
                    if m.get("kind") == "TEXT" and m.get("runs"):
                        head = m["runs"][0].get("text", "").split("\n")[0][:40]
                        break
                if head:
                    break
            if head:
                break
        segs.append({"title": head or ("الجزء %d" % (i + 1) if i else title), "beats": group})
    return segs


def _first_plan(lesson, on_slow=None, compact=False):
    """Race the free backends; the first usable lesson wins.

    pollinations is fast when it answers but it is one reply per 45 seconds per
    network, shared by every tenant on the host, so it usually fails in under a
    second. The Gemini pool is reliable but its first token can take a minute, so
    the compact lesson is asked for first: a whole lesson in a few thousand tokens
    instead of a minute of writing.
    """
    import threading
    global LAST_WHY
    box = {}
    lock = threading.Lock()
    why = []

    def take(name, fn):
        t0 = time.time()
        try:
            raw = fn()
        except Exception as e:                    # noqa: BLE001 - the other one may answer
            print("plan %s failed in %.1fs: %r" % (name, time.time() - t0, e), flush=True)
            with lock:
                why.append("%s: %s" % (name, str(e)[:70]))
            return
        if not raw:
            with lock:
                why.append("%s: رد فاضي" % name)
            return
        try:
            data = _parse_json(raw)
        except PlannerError as e:
            print("plan %s unparseable in %.1fs: %s" % (name, time.time() - t0, e), flush=True)
            with lock:
                why.append("%s: %s" % (name, e.message))
            return
        segs = (data.get("segments") or data.get("steps")) if isinstance(data, dict) else data
        if not segs:
            with lock:
                why.append("%s: مفيش اجزاء" % name)
            return
        print("plan %s answered in %.1fs with %d segments" % (name, time.time() - t0, len(segs)),
              flush=True)
        with lock:
            if "pick" not in box:
                box["pick"] = (data, name)

    sys_deep = ACAD_SYSTEM.format(lesson=lesson)
    sys_comp = ACAD_SYSTEM_COMPACT.format(lesson=lesson)
    racers = []
    if POLLINATIONS:
        racers.append(("pollinations", lambda: _ask_pollinations(
            lesson, sys_comp, max_tokens=4000, timeout=9, attempts=1)))
    try:
        import tts as _tts
        if _tts.KEY_POOL:
            if compact:
                racers.append(("gemini-pool", lambda: _ask_gemini_pool(
                    lesson, sys_comp, max_tokens=2600, timeout=35)))
            else:
                racers.append(("gemini-pool", lambda: _ask_gemini_pool(
                    lesson, sys_deep, max_tokens=8192, timeout=90)))
    except Exception:
        pass

    started = time.time()
    for name, fn in racers:
        threading.Thread(target=take, args=(name, fn), daemon=True).start()
    budget = 40 if compact else 100     # a deep lesson is written slowly; nothing waits on it
    told = False
    while time.time() - started < budget:
        with lock:
            if "pick" in box:
                return box["pick"]
            # every racer already failed: there is nothing left to wait for, so the
            # student gets the reason now instead of after the full budget
            if racers and len(why) >= len(racers):
                break
        if on_slow and not told and time.time() - started > 6:
            told = True
            try:
                on_slow()
            except Exception:
                pass
        time.sleep(0.2)

    # nothing came back in time: the keyed Groq path, then the honest skeleton
    if GROQ_KEY:
        try:
            raw = _ask_groq(lesson, sys_comp)
            data = _parse_json(raw) if raw else None
            if isinstance(data, dict) and (data.get("segments") or data.get("steps")):
                return data, "groq"
            if isinstance(data, list) and data:
                return {"steps": data}, "groq"
        except Exception as e:                    # noqa: BLE001
            print("plan groq failed: %r" % (e,), flush=True)
            with lock:
                why.append("groq: %s" % str(e)[:70])
    with lock:
        LAST_WHY = " | ".join(why[-3:])[:200]
    return None, None


def _normalise_segments(data):
    """A model's segments, cleaned to what the board can draw."""
    segs = []
    raw_segs = data.get("segments") if isinstance(data, dict) else data
    for seg in (raw_segs or [])[:6]:
        if isinstance(seg, str):
            seg = {"title": seg, "beats": []}
        if not isinstance(seg, dict):
            continue
        beats = []
        for bt in (seg.get("beats") or [])[:6]:
            if isinstance(bt, str):
                bt = {"say": bt, "boxes": []}
            if not isinstance(bt, dict):
                continue
            boxes = []
            for bx in (bt.get("boxes") or [])[:6]:
                if isinstance(bx, str):
                    bx = {"text": bx}
                if isinstance(bx, dict) and str(bx.get("text") or "").strip():
                    boxes.append(bx)
            bt["boxes"] = boxes
            beats.append(bt)
        if beats:
            segs.append({"title": str(seg.get("title") or "جزء")[:40], "beats": beats})
    return segs


def plan_whole_lesson(lesson_title, subject="", track="", on_slow=None, compact=False):
    """One model call for the whole lesson: segments, beats, boxes, all of it.

    One call instead of 1+N keeps a lesson inside the free quota and removes the
    mid-lesson failure surface, since there is no second call to fail.
    """
    global LAST_BACKEND
    lesson = lesson_title if not subject else "%s — %s" % (lesson_title, subject)
    data, who = _first_plan(lesson, on_slow=on_slow, compact=compact)
    if data is None:
        LAST_BACKEND = "offline"
        why = "الموديل مش راضي يرد دلوقتي"
        if LAST_WHY:
            why += " (" + LAST_WHY + ")"
        return offline_lesson(lesson_title), why
    LAST_BACKEND = who
    if isinstance(data, dict) and data.get("steps"):
        return _segments_from_steps(data, lesson_title), ""
    segs = _normalise_segments(data)
    if not segs:
        return offline_lesson(lesson_title), "الموديل رجع خطة فاضية"
    return segs, ""

PLAN_SYSTEM = (
    "انت مدرس مصري بتحضر شرح كامل لدرس على سبورة بيضا. بترد بـ JSON صحيح واحد بس، من غير أي كلام حواليه.\n"
    "قسم الدرس ده لاجزاء مرتبة: مقدمة، وبعدين كل فكرة رئيسية في جزء لوحدها، وبعدين خاتمة. من 4 لـ 6 اجزاء.\n"
    'الشكل المطلوب: {{"segments":[{{"title":"عنوان قصير للجزء","covers":"سطر قصير"}}]}}\n'
    "الدرس المطلوب: {lesson}"
)

SEGMENT_SYSTEM = (
    "انت مدرس مصري بيشرح درس كامل على سبورة بيضا، جزء جزء. بترد بـ JSON صحيح واحد بس.\n"
    "الدرس: {lesson}\n"
    "احنا في الجزء {i} من {n}: {title}\n"
    "الجزء ده المفروض يغطي: {covers}\n"
    'الشكل المطلوب: {{"beats":[{{"say":"جملة واحدة تتقال بصوت عالي بالمصري",'
    '"boxes":[{{"text":"نص قصير على السبورة، ممكن سطرين بـ \\n","tint":"none|yellow|green|blue|pink",'
    '"highlight":false,"arrow_from":null}}]}}]}}\n'
    "من 3 لـ 5 beats للجزء الواحد. كل beat جملة واحدة قصيرة. الصندوق أقل من 90 حرف. "
    "اول beat يربط الجزء باللي قبله، واخر beat يجهز للجزء اللي بعده. متكررش اللي اتقال في الاجزاء اللي فاتت."
)


def _friendly_rate_limit(detail):
    """A student reads this, so it says what happened and when to try again."""
    wait = ""
    m = re.search(r"try again in ([0-9]+m[0-9]*s|[0-9]+\.[0-9]+s|[0-9]+s)", detail or "")
    if m:
        wait = " جرّب تاني بعد " + m.group(1).replace("m", " دقيقة و").replace("s", " ثانية")
    return ("خلص الحد المجاني للموديل دلوقتي." + wait).strip()


def _chain():
    """Every backend we can reach, best first: one may be out of quota while another is not."""
    out = []
    try:
        import tts as _tts
        if _tts.KEY_POOL:
            out.append(("gemini-pool", lambda q, sys_: _ask_gemini_pool(q, sys_)))
    except Exception:
        pass
    if GROQ_KEY:
        out.append(("groq", lambda q, sys_: _ask_groq(q, sys_)))
    if GEMINI_KEY:
        out.append(("gemini", lambda q, sys_: _ask_gemini(q, sys_)))
    if POLLINATIONS:
        out.append(("pollinations", lambda q, sys_: _ask_pollinations(q, sys_)))
    return out


def _ask(system, question):
    b = backend()
    if b == "none":
        raise PlannerError("no_model_key",
                           "مفيش مفتاح موديل. ضيف GROQ_API_KEY أو GEMINI_API_KEY (مجاني) وشغل تاني.")
    if b == "offline":
        return None
    last = None
    for name, fn in _chain():
        try:
            return fn(question, system)
        except PlannerError as e:
            last = e
            if e.code in ("rate_limited", "model_error", "model_unreachable"):
                continue          # try the next backend before giving up
            raise
    if last is not None:
        if last.code == "rate_limited":
            raise PlannerError("rate_limited", _friendly_rate_limit(str(last)))
        raise last
    raise PlannerError("model_unreachable", "مش قادر أوصل للموديل دلوقتي")


def _offline_segments(lesson_title):
    return [{"title": "مقدمة", "covers": "نظرة سريعة على " + lesson_title},
            {"title": "الفكرة الاولى", "covers": "اول فكرة اساسية في الدرس"},
            {"title": "الفكرة التانية", "covers": "تاني فكرة اساسية في الدرس"},
            {"title": "خاتمة", "covers": "تلخيص الدرس"}]


def plan_segments(lesson_title, subject="", track=""):
    """The lesson broken into ordered segments: intro, the ideas, a wrap-up."""
    lesson = lesson_title if not subject else "%s — %s" % (lesson_title, subject)
    raw, last = None, None
    for _ in range(2):                      # a 400 on invalid JSON is worth one retry
        try:
            raw = _ask(PLAN_SYSTEM.format(lesson=lesson), lesson)
            break
        except PlannerError as e:
            last = e
            if e.code in ("rate_limited", "model_unreachable", "no_model_key"):
                raise
    if raw is None:
        if last is not None:
            # the plan is the only thing we cannot invent badly: a plain four-part
            # outline keeps the lesson usable, and it says so in the titles
            return _offline_segments(lesson_title)
        return _offline_segments(lesson_title)
    try:
        data = _parse_json(raw)
    except PlannerError:
        return _offline_segments(lesson_title)
    if not isinstance(data, dict):
        return _offline_segments(lesson_title)
    segs = []
    for seg in (data.get("segments") or []):
        # the model sometimes returns plain strings instead of objects: take both
        if isinstance(seg, str):
            title, covers = seg.strip(), ""
        elif isinstance(seg, dict):
            title = str(seg.get("title") or "").strip()
            covers = str(seg.get("covers") or "").strip()
        else:
            continue
        if not title:
            continue
        segs.append({"title": title[:40], "covers": covers[:120]})
    if len(segs) < 2:
        raise PlannerError("bad_model_output", "الموديل مارجعش خطة درس مفهومة")
    return segs[:6]


def build_segment(lesson_title, seg, i, n, y_start=110, subject=""):
    """One segment's beats, drawn below whatever the board already has."""
    lesson = lesson_title if not subject else "%s — %s" % (lesson_title, subject)
    system = SEGMENT_SYSTEM.format(lesson=lesson, i=i + 1, n=n,
                                   title=seg.get("title", ""), covers=seg.get("covers", ""))
    raw, last = None, None
    for attempt in range(3):            # a 429 is worth a short wait, a bad reply a retry
        try:
            raw = _ask(system, lesson)
            break
        except PlannerError as e:
            last = e
            if e.code == "rate_limited" and attempt < 2:
                time.sleep(6)
                continue
            if e.code in ("rate_limited", "model_unreachable", "no_model_key"):
                raise
    if raw is None and last is not None:
        raise last
    if raw is None:
        beats = _offline_beats(lesson_title)["beats"]
    else:
        try:
            data = _parse_json(raw)
        except PlannerError as e:
            raise PlannerError("bad_model_output", "الجزء %d: %s" % (i + 1, e.message))
        raw_beats = data.get("beats") if isinstance(data, dict) else data
        beats = []
        for bt in (raw_beats or []):
            if isinstance(bt, str):
                bt = {"say": bt, "boxes": []}
            if not isinstance(bt, dict):
                continue
            boxes = []
            for bx in (bt.get("boxes") or []):
                if isinstance(bx, str):
                    bx = {"text": bx}
                if isinstance(bx, dict) and str(bx.get("text") or "").strip():
                    boxes.append(bx)
            bt["boxes"] = boxes
            beats.append(bt)
        if not beats:
            raise PlannerError("bad_model_output", "الجزء %d رجع فاضي" % (i + 1))
    items, next_y = build_scene(beats[:5], y_start)
    return beats[:5], items, next_y


def plan(question, demo=False):
    """Return (title, beats, backend_name)."""
    if demo:
        return SAMPLE["title"], SAMPLE["beats"], "sample"
    b = backend()
    if b == "none":
        raise PlannerError("no_model_key",
                           "مفيش مفتاح موديل. ضيف GROQ_API_KEY أو GEMINI_API_KEY (مجاني) وشغّل تاني.")
    if b == "offline":
        return question[:40], _offline_beats(question)["beats"], "offline"
    if b.startswith("groq"):
        raw = _ask_groq(question)
    elif b.startswith("gemini"):
        raw = _ask_gemini(question)
    else:
        raw = _ask_pollinations(question)
    data = _parse_json(raw)
    beats = data.get("beats") or []
    if not beats:
        raise PlannerError("bad_model_output", "الموديل مرجّعش ولا beat")
    for bt in beats:
        bt["boxes"] = bt.get("boxes") or []
    return (data.get("title") or question)[:60], beats[:7], b



DIAG_W, DIAG_H = 560.0, 340.0      # the region a model draws inside, in world units
INK = {"black": "#1d2230", "blue": "#1c7ed6", "red": "#e03131", "green": "#2f9e44",
       "orange": "#e8590c", "gray": "#868e96", "grey": "#868e96"}


def _ink(name):
    return INK.get((name or "black").strip().lower(), "#1d2230")


def _path_nums(d):
    return [float(x) for x in re.findall(r"-?\d*\.?\d+(?:e[-+]?\d+)?", d)]


def _path_ok(d, w, h):
    """A shape must stay inside the region it was given: a drawing that runs off the
    board or over the words is worse than no drawing."""
    if not re.match(r"^[MLHVC SQTAZ0-9\s.,+-]+$".replace(" ", ""), d):
        return False
    nums = _path_nums(d)
    if len(nums) < 2 or len(nums) > 400:
        return False
    xs, ys = nums[0::2], nums[1::2]
    if not xs or not ys:
        return False
    pad = 8
    return (min(xs) >= -pad and min(ys) >= -pad
            and max(xs) <= w + pad and max(ys) <= h + pad)


def _shift_path(d, w, h, dx, dy):
    """Move a path from its own box (0..w, 0..h) into the board at (dx, dy)."""
    out, i = [], 0
    for tok in re.findall(r"[A-Za-z]|-?\d*\.?\d+(?:e[-+]?\d+)?", d):
        if re.match(r"[A-Za-z]", tok):
            out.append(tok)
            continue
        v = float(tok)
        out.append(("%.1f" % (v + (dx if i % 2 == 0 else dy))).rstrip("0").rstrip("."))
        i += 1
    return " ".join(out)


def _wrap_lines(text, width):
    """Rough line count for box height only; the browser does the real wrapping."""
    usable = width - 2 * PAD
    per = max(8, int(usable / CHAR_W))
    n = 0
    for para in str(text).split("\n"):
        n += max(1, -(-len(para) // per))
    return max(1, n)


# One column down the page, like their 600-wide frame: at their follow zoom a phone
# shows 636 world units across, so a second column would only ever peek in at the edge.
COL_LEFT = 72
COL_NUDGE = 0           # keep the column straight: the camera centres every box
ROW_GAP = 92


def _place_run(y_start=110):
    """Return a place(h, i) that walks down the page from y_start.

    A lesson is several segments and they share one board, so each segment starts
    where the one before it stopped instead of resetting to the top."""
    cur = {"y": y_start}

    def place(h, i):
        y = cur["y"]
        cur["y"] = y + h + ROW_GAP
        x = COL_LEFT + (COL_NUDGE if i % 3 == 1 else 0)
        return x, y
    place.cursor = cur
    return place


def build_scene(beats, y_start=110):
    """Beats -> items. Boxes walk down one column from y_start.

    Returns (items, next_y) so a lesson made of several segments keeps building
    one board: the next segment starts below whatever this one drew."""
    items, boxes = [], []
    place = _place_run(y_start)
    arrivals, departures = {}, {}
    SPREAD = [0, -110, 110, -220, 220]   # so two arrows into one box do not share a head
    for bi, beat in enumerate(beats):
        new_boxes = []
        for bx in beat.get("boxes", []):
            text = _fix_arabic(str(bx.get("text") or "").strip())
            if not text:
                continue
            # one width for every box: a phone sees one column, and equal boxes keep
            # the camera from drifting sideways between items
            lines = _wrap_lines(text, W)
            h = PAD * 2 + lines * LINE_H
            x, y = place(h, len(boxes))
            W_ = W
            tint = TINTS.get(str(bx.get("tint") or "none").lower())
            item_id = "i%d_%d" % (bi, len(boxes))
            marks = []
            if tint:
                marks.append({"kind": "FILL", "color": tint, "opacity": 1.0,
                              "path": "M%d %dh%dv%dh-%dz" % (x, y, W_, h, W_)})
            rules = [{"from": [x + PAD, y + h - PAD + 2],
                      "to": [x + W_ - PAD, y + h - PAD + 2], "width": 3, "at": bi}]
            if bx.get("highlight") or tint:
                rules.append({"from": [x + PAD - 8, y + h - PAD - 10],
                              "to": [x + W_ - PAD + 8, y + h - PAD - 10], "width": 24, "at": bi})
            marks.append({
                "kind": "TEXT", "color": "#141a26", "direction": "rtl",
                "characters": len(text), "hasHalo": bool(tint), "hand": True,
                "runs": [{"text": text, "at": [x + PAD, y + PAD], "width": W_ - 2 * PAD,
                          "size": FS, "font": "hand"}],
                "rules": rules,
            })
            items.append({"id": item_id, "bounds": [x, y, W_, h], "marks": marks})
            boxes.append((item_id, x, y, W_, h))
        # a beat may carry a drawing: their own vocabulary, STROKE/FILL marks with
        # SVG path data, placed in one region below the words it belongs to
        dg = beat.get("diagram")
        if isinstance(dg, dict):
            marks = []
            for mk in (dg.get("marks") or [])[:24]:
                if not isinstance(mk, dict):
                    continue
                kind = str(mk.get("kind") or "").upper()
                d = str(mk.get("path") or mk.get("d") or "").strip()
                if kind not in ("STROKE", "FILL") or not d or len(d) > 2000:
                    continue
                if not _path_ok(d, float(dg.get("w") or DIAG_W), float(dg.get("h") or DIAG_H)):
                    continue        # a shape that does not fit its region is not drawn at all
                marks.append({"kind": kind, "diagram": True,
                              "color": _ink(str(mk.get("color") or "")),
                              "width": max(1.0, min(8.0, float(mk.get("width") or 3))),
                              "path": _shift_path(d, float(dg.get("w") or DIAG_W),
                                                  float(dg.get("h") or DIAG_H), 0, 0),
                              "opacity": 1.0})
            if marks:
                dw = float(dg.get("w") or DIAG_W)
                dh = float(dg.get("h") or DIAG_H)
                x, y = place(dh, len(boxes) + 900)
                for mk in marks:
                    mk["path"] = _shift_path(mk["path"], dw, dh, x, y)
                items.append({"id": "i%d_%d" % (bi, 500 + len(items)), "bounds": [x, y, dw, dh],
                              "marks": marks})
            new_boxes.append(len(boxes) - 1)
        for bx in beat.get("boxes", []):
            src = bx.get("arrow_from")
            if src is None or not new_boxes:
                continue
            try:
                src = int(src)
            except (TypeError, ValueError):
                continue
            if src < 0 or src >= len(boxes) or src == new_boxes[-1]:
                continue
            _, sx, sy, sw, sh = boxes[src]
            _, tx, ty, tw, th = boxes[new_boxes[-1]]
            ka = arrivals.get(new_boxes[-1], 0)
            arrivals[new_boxes[-1]] = ka + 1
            kd = departures.get(src, 0)
            departures[src] = kd + 1
            x0, y0 = sx + sw / 2 + SPREAD[kd % len(SPREAD)], sy + sh / 2
            x1, y1 = tx + tw / 2 + SPREAD[ka % len(SPREAD)], ty + th / 2
            # stop at the target box edge, not in the middle of its text
            dx, dy = x1 - x0, y1 - y0
            dist = max(1.0, (dx * dx + dy * dy) ** 0.5)
            ux, uy = dx / dist, dy / dist
            edge = min((tw / 2) / max(1e-6, abs(ux)), (th / 2) / max(1e-6, abs(uy)))
            x1 -= ux * (edge + 26)
            y1 -= uy * (edge + 26)
            # ...and leave the source box at its edge too, so it never crosses the text
            sedge = min((sw / 2) / max(1e-6, abs(ux)), (sh / 2) / max(1e-6, abs(uy)))
            x0 += ux * (sedge + 26)
            y0 += uy * (sedge + 26)
            cx = (x0 + x1) / 2 + (108 if x1 > x0 else -108)
            cy = (y0 + y1) / 2 - 72
            items.append({
                "id": "a%d_%d" % (bi, src), "bounds": [min(x0, x1) - 54, min(y0, y1) - 54,
                                                       abs(x1 - x0) + 108, abs(y1 - y0) + 108],
                "marks": [{"kind": "STROKE", "color": "#2b3242", "width": 4.7, "arrow": True,
                           "path": "M%.1f %.1f Q%.1f %.1f %.1f %.1f" % (x0, y0, cx, cy, x1, y1)}],
            })
    return items, place.cursor["y"]


def frames_and_looks(beats, items):
    """One FRAME for the whole board, one LOOK per beat (camera follows the pen)."""
    if not items:
        return [], []
    xs = [i["bounds"][0] for i in items]
    ys = [i["bounds"][1] for i in items]
    xe = [i["bounds"][0] + i["bounds"][2] for i in items]
    ye = [i["bounds"][1] + i["bounds"][3] for i in items]
    frame = {"id": "f1", "bounds": [min(xs) - 40, min(ys) - 40,
                                    max(xe) - min(xs) + 80, max(ye) - min(ys) + 80]}
    looks = [frame["bounds"]]
    return [frame], looks
