---
title: Mohamed salah
emoji: ✏️
colorFrom: gray
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
---

# Mohamed salah — سبورة بمدرّس

لوحة بيضا في المتصفح، ومدرّس بيشرح عليها بصوته وهو بيرسم.

- الواجهة: `index.html` + `board.css` + `js/` (من غير أي build، ولا أي مكتبة خارجية).
- السيرفر: `server/` (بايثون، stdlib بس) + صوت مجاني من edge-tts.

## تشغيله محليًا

```bash
cd server
pip install -r requirements.txt      # edge-tts بس، عشان الصوت
python3 server.py 8787               # افتح http://localhost:8787
```

من غير أي مفتاح: زر «درس تجريبي» بيشتغل كامل (شرح + صوت + رسم).
عشان يجاوب على أي موضوع: حط مفتاح مجاني في البيئة:

```bash
export GROQ_API_KEY=...        # أو GEMINI_API_KEY
python3 server/server.py 8787
```

## الموديلات المجانية

| المزوّد | الموديل الافتراضي | الحدود (مجانية بالكامل، من غير كارت) |
|---|---|---|
| Groq | `openai/gpt-oss-120b` | 30 طلب/دقيقة، 1000 طلب/يوم، 8 آلاف توكن/دقيقة، 200 ألف توكن/يوم |
| Google AI Studio | `gemini-2.5-flash` | مجاني، بس جوجل مش بتنشر الأرقام — بتظهر في AI Studio لكل مشروع |

Groq بيستخدم الأول لو المفتاحين موجودين. `llama-3.3-70b-versatile` اتشال من Groq في أغسطس 2026، فمتستخدمهوش.
الصوت: `edge-tts` بصوت `ar-EG-ShakirNeural` (أو `TTS_VOICE=ar-EG-SalmaNeural`)، مجاني ومن غير مفتاح.

## الـAPI

```
GET    /whiteboard-free-allowance
POST   /whiteboard-sessions                      {question|title, demo?}
GET    /whiteboard-sessions?limit=&query=&cursor=
GET    /whiteboard-sessions/{uuid}
DELETE /whiteboard-sessions/{uuid}
POST   /whiteboard-sessions/{uuid}/turns          → NDJSON stream
GET    /whiteboard-sessions/{uuid}/turns
POST   /whiteboard-sessions/{uuid}/ink            {group}
PATCH  /whiteboard-sessions/{uuid}/ink            {groups:[id]}
GET    /whiteboard-sessions/{uuid}/ink
GET    /audio/{file}.mp3
```

الستريم: `START` → `FRAME` → لكل جملة (`SPEECH`, `AUDIO` أو `AUDIO_FAILED`, `LOOK`, `ITEM`...) → `DONE` أو `ERROR`.
الشكل: `item = {id, bounds, marks[]}` و`mark = {kind: TEXT|STROKE|FILL, color, path, width, runs, rules, direction, characters}`.

## اللي لسه ناقص

- أسئلة بالصوت، وصور واجب المدرّس يشوفها.
- الطالب يرسم والسيرفر يمسح بالمجموعة (الـAPI موجود، الواجهة لسه).
- تصدير PDF (PNG شغال من اللوحة).
