"""Voice: Gemini 2.5 Flash TTS (free tier) first, edge-tts as the fallback.

Gemini returns raw 24 kHz mono 16-bit PCM; we wrap it in a WAV container so the
browser can play it. Every failure (no key, quota, bad audio) falls through to
edge-tts, which needs no key at all.
"""
import base64, hashlib, io, json, os, re, shutil, subprocess, threading, time, urllib.error, urllib.parse, urllib.request, wave

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.environ.get("TTS_CACHE", os.path.join(HERE, "cache"))
VOICE = os.environ.get("TTS_VOICE", "ar-EG-SalmaNeural")
GEMINI_KEY = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
# A pool, not one key: each Google Cloud project has its own free-tier daily quota
# for the TTS model, so more projects mean more lessons a day at no cost.
KEY_POOL = [k.strip() for k in (os.environ.get("GEMINI_API_KEYS") or "").split(",") if k.strip()]
if GEMINI_KEY and GEMINI_KEY not in KEY_POOL:
    KEY_POOL.append(GEMINI_KEY)
DATA = os.environ.get("BOARD_DATA", os.path.join(HERE, "data"))
POOL_STATE = os.path.join(DATA, "tts_pool.json")
GEMINI_TTS_MODEL = os.environ.get("GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts")
GEMINI_VOICE = os.environ.get("GEMINI_TTS_VOICE", "Leda")
# his words, verbatim: the voice he chose when he heard it
GEMINI_STYLE = os.environ.get("GEMINI_TTS_STYLE", (
    "Young Egyptian woman being sweet and playful with someone she likes, coquettish and teasing, "
    "a smile you can hear, soft and warm, unhurried Egyptian Arabic. "
    "Like a cute tutor flirting a little while she explains."))
GEMINI_TTS = os.environ.get("GEMINI_TTS", "1") != "0"
USER_AGENT = "mohamed-salah-board/1.0 (+https://github.com/salah83478/mohamed-salah-board)"

_locks = {}
_guard = threading.Lock()
SRT_TS = re.compile(r"(\d\d):(\d\d):(\d\d)[,.](\d\d\d)")

# Why each engine was accepted or refused. A probe that throws must never turn
# into a silent "no_engine": the reason is kept and printed by /tts-diagnose and
# by the boot log, so the next failure is readable instead of a guess.
PROBE = {}
_engine_at = [0.0]
ENGINE_RETRY_S = 60.0        # a boot-time 429 is not a verdict for the whole process


def _note(name, ok, reason, ms):
    PROBE[name] = {"ok": bool(ok), "reason": reason, "ms": int(ms)}
    print("tts probe %-6s %s %5dms  %s" % (name, "OK  " if ok else "FAIL", int(ms), reason),
          flush=True)


def _why(e):
    """The HTTP status and the provider's own words, short enough for a log line."""
    if isinstance(e, urllib.error.HTTPError):
        try:
            body = getattr(e, '_body_read', None) or e.read()
        except Exception:
            body = b""
        body = re.sub(r"\s+", " ", body[:400].decode("utf-8", "replace"))[:220]
        return "HTTP %s %s" % (e.code, body)
    if isinstance(e, urllib.error.URLError):
        return "unreachable: %s" % (e.reason,)
    return "%s: %s" % (type(e).__name__, str(e)[:200])


def edge_bin():
    for cand in ("edge-tts", os.path.expanduser("~/.local/bin/edge-tts")):
        p = shutil.which(cand) if os.path.basename(cand) == cand else cand
        if p and os.path.exists(p):
            return p
    return None


def available():
    return bool(KEY_POOL and GEMINI_TTS) or edge_bin() is not None


# ---------- the key pool ----------
# A spent key is remembered with the moment its daily window resets, so a restart
# does not spend a request just to learn the key is out again.
_pool_state = {}
_pool_lock = threading.Lock()


def _load_pool_state():
    if _pool_state:
        return _pool_state
    try:
        with open(POOL_STATE, encoding="utf-8") as f:
            raw = json.load(f)
        for k, v in (raw or {}).items():
            _pool_state[k] = float(v)
    except (OSError, ValueError):
        pass
    return _pool_state


def _save_pool_state():
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(POOL_STATE, "w", encoding="utf-8") as f:
            json.dump(_pool_state, f)
    except OSError:
        pass


def _mask(k):
    return (k[:8] + '...' + k[-4:]) if len(k) > 14 else 'short-key'


def pool_status():
    st = _load_pool_state()
    now = time.time()
    out = []
    for i, k in enumerate(KEY_POOL):
        until_tts = st.get('tts|' + k, 0)
        until_txt = st.get('text|' + k, 0)
        out.append({"i": i, "key": _mask(k),
                    "spent": until_tts > now,
                    "resets_in_min": int(max(0, until_tts - now) / 60),
                    "text_spent": until_txt > now,
                    "text_resets_in_min": int(max(0, until_txt - now) / 60)})
    return out


def usable_keys(scope='tts'):
    """Keys whose daily quota for this kind of call has not been used up, in pool order.

    Each Google project has separate quotas for TTS and for text, so a key that is
    spent for one is still good for the other: the state is kept per scope.
    """
    st = _load_pool_state()
    now = time.time()
    with _pool_lock:
        return [(i, k) for i, k in enumerate(KEY_POOL) if st.get(scope + '|' + k, 0) <= now]


def spend_key(key, seconds, scope='tts'):
    with _pool_lock:
        _load_pool_state()
        _pool_state[scope + '|' + key] = time.time() + max(60.0, seconds)
        _save_pool_state()
    print("tts: key %s spent for %.1f min (%s)" % (_mask(key), max(60.0, seconds) / 60.0, scope),
          flush=True)


def _reset_after(e):
    """How long Google says this key is out for, from a RESOURCE_EXHAUSTED body."""
    body = getattr(e, '_body_read', b'') or b''
    try:
        txt = body.decode('utf-8', 'replace')
    except Exception:
        txt = ''
    m = re.search(r'retry in (\d+)h(\d+)m', txt)
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60
    m = re.search(r'retry in (\d+(?:\.\d+)?)s', txt)
    if m:
        return float(m.group(1))
    return 24 * 3600


def _key(text, tag):
    return hashlib.sha1((tag + "|" + text).encode("utf-8")).hexdigest()[:18]


def _duration_srt(path):
    try:
        with open(path, encoding="utf-8") as f:
            stamps = SRT_TS.findall(f.read())
        if not stamps:
            return None
        h, m, s, ms = stamps[-1]
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0
    except OSError:
        return None


def _gemini_synth(text, wav_path, key=None):
    """One spoken line via Gemini TTS. Returns seconds, or raises."""
    url = ("https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"
           % GEMINI_TTS_MODEL)
    body = {
        "contents": [{"parts": [{"text": GEMINI_STYLE + "\n\n" + text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": GEMINI_VOICE}}},
        },
    }
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("x-goog-api-key", key or GEMINI_KEY)   # a Gemini key is not a bearer token
    with urllib.request.urlopen(req, timeout=40) as f:
        out = json.loads(f.read().decode("utf-8"))
    part = out["candidates"][0]["content"]["parts"][0]["inlineData"]
    pcm = base64.b64decode(part["data"])
    rate = 24000
    m = re.search(r"rate=(\d+)", part.get("mimeType", ""))
    if m:
        rate = int(m.group(1))
    with wave.open(wav_path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return len(pcm) / 2.0 / rate


def _edge_synth(text, mp3_path, srt_path):
    exe = edge_bin()
    if not exe:
        raise RuntimeError("edge-tts is not installed")
    last = ""
    for _ in range(2):
        try:
            subprocess.run([exe, "--voice", VOICE, "--text", text,
                            "--write-media", mp3_path, "--write-subtitles", srt_path],
                           check=True, capture_output=True, timeout=25)
            if os.path.exists(mp3_path) and os.path.getsize(mp3_path) > 512:
                return _duration_srt(srt_path) or max(1.4, len(text) / 15.0)
            last = "no audio written"
        except subprocess.CalledProcessError as e:
            last = (e.stderr or b"").decode("utf-8", "replace")[-200:]
        except subprocess.TimeoutExpired:
            last = "edge-tts timed out"
    raise RuntimeError("edge-tts failed: " + last)


_engine_choice = None
_engine_lock = threading.Lock()


GOOGLE_TTS = os.environ.get("GOOGLE_TTS", "1") != "0"
GOOGLE_TTS_URL = ("https://translate.google.com/translate_tts"
                  "?ie=UTF-8&client=tw-ob&tl=ar&q=")


def _google_synth(text, mp3_path):
    """Google Translate's Arabic voice: no key, an mp3, better than a device voice."""
    url = GOOGLE_TTS_URL + urllib.parse.quote(text[:190])
    req = urllib.request.Request(url, method="GET")
    req.add_header("User-Agent", USER_AGENT)
    req.add_header("Referer", "https://translate.google.com/")
    with urllib.request.urlopen(req, timeout=10) as f:
        data = f.read()
    if len(data) < 1024:
        raise RuntimeError("google tts returned %d bytes" % len(data))
    with open(mp3_path, "wb") as out:
        out.write(data)
    return max(1.2, len(text) / 14.0)


def _probe_google():
    os.makedirs(CACHE, exist_ok=True)
    mp3 = os.path.join(CACHE, _key('probe', 'google-ar') + '.mp3')
    if os.path.exists(mp3) and os.path.getsize(mp3) > 1024:
        return True
    try:
        _google_synth('النهاردة هنتكلم عن التيار الكهربي وقانونه في الدواير البسيطة', mp3)
        return os.path.exists(mp3) and os.path.getsize(mp3) > 1024
    except Exception:
        return False


def _probe_gemini():
    """Does this key speak at all?

    Free-tier Gemini TTS allows roughly one request a minute, so a probe call costs
    the lesson its own call. A known-good Leda sample ships in server/seed and stands
    in for the probe: the first real request is then the lesson itself.
    """
    os.makedirs(CACHE, exist_ok=True)
    wav = os.path.join(CACHE, _key('probe', 'gemini-' + GEMINI_VOICE) + '.wav')
    if os.path.exists(wav) and os.path.getsize(wav) > 1024:
        return True
    # a shipped sample only proves the voice exists, not that this pool can still
    # speak: a spent pool used to cost the first lesson of every restart 40 seconds
    # of failed gemini calls before the fallback. Speak one word for real instead.
    if KEY_POOL and GEMINI_TTS:
        t0 = time.time()
        try:
            url, secs = synth('اختبار', 'gemini')
            if url and secs > 0:
                _note('gemini', True, 'spoke one word', int((time.time() - t0) * 1000))
                return True
            _note('gemini', False, 'gemini returned no audio', int((time.time() - t0) * 1000))
        except Exception as e:                       # noqa: BLE001 - the fallback decides
            _note('gemini', False, 'gemini refused: %s' % str(e)[:120],
                  int((time.time() - t0) * 1000))
        return False
    seed = os.path.join(HERE, 'seed', 'gemini-' + GEMINI_VOICE + '.wav')
    if os.path.exists(seed) and os.path.getsize(seed) > 1024:
        _note('gemini', True, 'seeded sample %s (%d bytes), no quota spent' % (
            os.path.basename(seed), os.path.getsize(seed)), 0)
        return True
    t0 = time.time()
    if not KEY_POOL:
        _note('gemini', False, 'no GEMINI_API_KEY or GEMINI_API_KEYS in the environment', 0)
        return False
    try:
        _gemini_paced('اهلا بيك', wav)
        size = os.path.getsize(wav)
        ok = size > 1024
        _note('gemini', ok, '%s voice=%s model=%s bytes=%d' % (
            'spoke' if ok else 'wrote no audio,', GEMINI_VOICE, GEMINI_TTS_MODEL, size),
            (time.time() - t0) * 1000)
        return ok
    except Exception as e:
        if os.path.exists(wav) and os.path.getsize(wav) <= 1024:
            os.remove(wav)
        _note('gemini', False, _why(e), (time.time() - t0) * 1000)
        return False


def _probe_edge():
    """Can this host actually reach edge-tts? Render often cannot."""
    os.makedirs(CACHE, exist_ok=True)
    mp3 = os.path.join(CACHE, _key('probe', 'edge-' + VOICE) + '.mp3')
    srt = mp3[:-4] + '.srt'
    if os.path.exists(mp3) and os.path.getsize(mp3) > 512:
        return True
    t0 = time.time()
    if edge_bin() is None:
        _note('edge', False, 'edge-tts binary not on PATH', 0)
        return False
    try:
        # probe with a real sentence, not a two-word one: a host that manages a short
        # word but times out on a lesson line would leave the student in silence
        _edge_synth('النهاردة هنتكلم عن التيار الكهربي وقانونه في الدواير البسيطة', mp3, srt)
        ok = os.path.exists(mp3) and os.path.getsize(mp3) > 512
        _note('edge', ok, 'voice=%s %s' % (VOICE, 'spoke' if ok else 'no audio'),
              (time.time() - t0) * 1000)
        return ok
    except Exception as e:
        _note('edge', False, _why(e), (time.time() - t0) * 1000)
        return False


def choose_engine():
    """One voice for the whole lesson, decided once, before any line is spoken.

    A lesson must never mix Gemini and edge-tts: a different voice halfway through
    is what makes it sound broken. Probe once, then every line uses that engine.
    """
    global _engine_choice
    with _engine_lock:
        if _engine_choice and _engine_choice != 'none':
            return _engine_choice
        if _engine_choice == 'none' and (time.time() - _engine_at[0]) < ENGINE_RETRY_S:
            return 'none'      # try again shortly; a boot-time refusal is not final
        PROBE.clear()
        if KEY_POOL and GEMINI_TTS and usable_keys('tts') and _probe_gemini():
            _engine_choice = 'gemini'   # a spent pool must not be chosen at all
        elif edge_bin() and _probe_edge():
            _engine_choice = 'edge'
        else:
            # nothing can voice this lesson from here: the client speaks every line
            # with the device voice instead, one voice for the whole lesson
            _engine_choice = 'none'
            print("tts: no engine. %s" % json.dumps(PROBE, ensure_ascii=False), flush=True)
        _engine_at[0] = time.time()
        return _engine_choice


def diagnose(force=True):
    """Run both probes now, ignoring anything cached, and say why each failed."""
    global _engine_choice
    if force:
        with _engine_lock:
            _engine_choice = None
            PROBE.clear()
            for tag in ('gemini-' + GEMINI_VOICE, 'edge-' + VOICE):
                for ext in ('.wav', '.mp3', '.srt'):
                    p = os.path.join(CACHE, _key('probe', tag) + ext)
                    if os.path.exists(p):
                        os.remove(p)
    t0 = time.time()
    gem = _probe_gemini() if (KEY_POOL and GEMINI_TTS) else False
    if not (KEY_POOL and GEMINI_TTS):
        _note('gemini', False, 'GEMINI_TTS off or no key', 0)
    edge = _probe_edge()
    with _engine_lock:
        _engine_choice = 'gemini' if gem else ('edge' if edge else 'none')
        _engine_at[0] = time.time()
    return {"engine": _engine_choice, "label": engine_label(),
            "pool_size": len(KEY_POOL), "pool": pool_status(),
            "usable_keys": len(usable_keys()), "gemini_voice": GEMINI_VOICE,
            "gemini_model": GEMINI_TTS_MODEL, "edge_voice": VOICE,
            "edge_bin": edge_bin(), "probes": PROBE,
            "seconds": round(time.time() - t0, 2)}


def current_engine():
    """What was decided, without probing again."""
    return _engine_choice


def engine_label():
    e = _engine_choice or choose_engine()
    if e == 'gemini':
        return 'gemini:' + GEMINI_VOICE
    if e == 'google':
        return 'google:ar'
    if e == 'edge':
        return 'edge:' + VOICE
    return 'device'      # the client speaks every line with the device voice


def _synth_with(text, engine):
    if engine == 'google':
        os.makedirs(CACHE, exist_ok=True)
        name = _key(text, 'google-ar')
        mp3 = os.path.join(CACHE, name + '.mp3')
        if os.path.exists(mp3) and os.path.getsize(mp3) > 1024:
            return '/audio/' + name + '.mp3', max(1.2, len(text) / 14.0)
        return '/audio/' + name + '.mp3', _google_synth(text, mp3)
    if engine == 'gemini':
        os.makedirs(CACHE, exist_ok=True)
        name = _key(text, 'gemini-' + GEMINI_VOICE)
        wav = os.path.join(CACHE, name + '.wav')
        if os.path.exists(wav) and os.path.getsize(wav) > 1024:
            with wave.open(wav, 'rb') as w:
                return '/audio/' + name + '.wav', w.getnframes() / float(w.getframerate())
        try:
            secs = _gemini_paced(text, wav)
            return '/audio/' + name + '.wav', secs
        except Exception:
            if os.path.exists(wav) and os.path.getsize(wav) <= 1024:
                os.remove(wav)
            raise
    name = _key(text, 'edge-' + VOICE)
    mp3 = os.path.join(CACHE, name + '.mp3')
    srt = os.path.join(CACHE, name + '.srt')
    if os.path.exists(mp3) and os.path.getsize(mp3) > 512:
        return ('/audio/' + name + '.mp3',
                (_duration_srt(srt) if os.path.exists(srt) else None) or max(1.4, len(text) / 15.0))
    return '/audio/' + name + '.mp3', _edge_synth(text, mp3, srt)


def synth(text, engine=None):
    """(url_path, seconds) from one engine only; it never switches mid-lesson."""
    text = (text or '').strip()
    if not text:
        raise RuntimeError('empty text')
    engine = engine or choose_engine()
    if engine == 'none':
        raise RuntimeError('no voice engine')
    last = None
    for _ in range(2):
        try:
            return _synth_with(text, engine)
        except Exception as e:      # retried on the same engine, never handed to the other
            last = e
    raise RuntimeError('%s failed twice: %s' % (engine, _why(last) if last else 'unknown'))


_gemini_lock = threading.Lock()
_gemini_last = [0.0]


def _body(e):
    """The error body, read once and kept: a stream is only readable once."""
    cached = getattr(e, '_body_read', None)
    if cached is not None:
        return cached
    try:
        e._body_read = e.read()
    except Exception:
        e._body_read = b''
    return e._body_read


def _retry_delay(e, default):
    """Google's own retryDelay from a 429 body, in seconds, if it is there."""
    body = _body(e)
    try:
        m = re.search(rb'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', body)
        if m:
            return min(60.0, float(m.group(1)))
    except Exception:
        pass
    return default


def _gemini_paced(text, wav):
    """One voice for the whole lesson, and a pool of keys behind it.

    The key is chosen before the lesson speaks and stays for the whole track. When a
    key reports that its daily free-tier quota is gone, it is marked spent until its
    window resets and the next key in the pool takes the same single request. A short
    rate limit is waited out on the same key first, up to 30s.
    """
    with _gemini_lock:
        keys = usable_keys()
        if not keys:
            raise RuntimeError("all pool keys are out of quota today")
        last = None
        for _idx, key in keys:
            started = time.time()
            attempt = 0
            while True:
                gap = 1.6 - (time.time() - _gemini_last[0])
                if gap > 0:
                    time.sleep(gap)
                try:
                    _gemini_last[0] = time.time()
                    return _gemini_synth(text, wav, key)
                except urllib.error.HTTPError as e:
                    last = e
                    if e.code != 429:
                        raise
                    body = _body(e)
                    if b'per day limit' in body or b'RESOURCE_EXHAUSTED' in body:
                        spend_key(key, _reset_after(e))
                        break                  # next key in the pool, same lesson, same voice
                    attempt += 1
                    wait = _retry_delay(e, 8.0 * attempt)
                    if wait < 2:
                        wait = 8.0 * attempt
                    if (time.time() - started) + wait > 30:
                        break                  # this key keeps refusing: try the next one
                    time.sleep(wait)
                except Exception:
                    raise
        raise last if last else RuntimeError('no key could speak')


def to_m4a(wav_path):
    """iOS will not start a 2.3 MB WAV until it has all of it, which reads as silence.
    A 64 kbps AAC in an .m4a is ~400 KB and streams from the first byte. The WAV stays
    as the cache master; the phone gets the small one."""
    m4a = wav_path[:-4] + '.m4a'
    if os.path.exists(m4a) and os.path.getsize(m4a) > 2048:
        return m4a
    exe = shutil.which('ffmpeg')
    if not exe:
        return None
    try:
        subprocess.run([exe, '-y', '-loglevel', 'error', '-i', wav_path,
                        '-c:a', 'aac', '-b:a', '64k', '-movflags', '+faststart', m4a],
                       check=True, capture_output=True, timeout=60)
        if os.path.exists(m4a) and os.path.getsize(m4a) > 2048:
            return m4a
    except (subprocess.SubprocessError, OSError) as e:
        print('tts: m4a transcode failed: %r' % (e,), flush=True)
    return None


def lesson_cache_get(tag):
    """A whole lesson that was already planned and voiced: the plan, the track and
    the per-line shares. A replay then costs no model call and no voice request."""
    if not tag:
        return None
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, _key(tag, 'lessonplan') + '.json')
    try:
        with open(p, encoding='utf-8') as f:
            d = json.load(f)
        fname = os.path.basename(d.get('url') or '')
        if not fname or not os.path.exists(os.path.join(CACHE, fname)):
            return None
        if not d.get('plan') or not d.get('shares'):
            return None
        return d
    except (OSError, ValueError):
        return None


def lesson_cache_set(tag, plan, url, secs, shares):
    if not tag:
        return
    try:
        os.makedirs(CACHE, exist_ok=True)
        p = os.path.join(CACHE, _key(tag, 'lessonplan') + '.json')
        with open(p, 'w', encoding='utf-8') as f:
            json.dump({"plan": plan, "url": url, "secs": secs,
                       "shares": [list(x) for x in shares], "at": time.time()},
                      f, ensure_ascii=False)
    except (OSError, ValueError, TypeError):
        pass


def synth_lesson(texts, engine=None, tag=None):
    """One TTS call for the whole lesson.

    Twenty calls is what the free tier rate-limits; one call is one request per
    lesson, and one continuous track means no gaps and no switching mid-lesson.
    A lesson tag (the curriculum lesson the student tapped) is the cache key, so
    replaying the same lesson costs no request even though the plan is rewritten.
    Returns (url, seconds, shares) where shares are each line's slice of the
    duration, proportional to its character count.
    """
    engine = engine or choose_engine()
    lines = [(t or "").strip() for t in texts]
    spoken = [t for t in lines if t]
    if not spoken:
        raise RuntimeError("nothing to say")
    if tag:
        os.makedirs(CACHE, exist_ok=True)
        name = _key(tag, 'lesson-' + str(engine))
        ext = '.wav' if engine == 'gemini' else '.mp3'
        hit = os.path.join(CACHE, name + ext)
        if os.path.exists(hit) and os.path.getsize(hit) > 1024:
            if ext == '.wav':
                with wave.open(hit, 'rb') as w:
                    secs = w.getnframes() / float(w.getframerate())
            else:
                secs = _duration_srt(hit[:-4] + '.srt') or max(1.4, sum(len(t) for t in spoken) / 15.0)
            total = sum(len(t) for t in spoken) or 1
            print("tts: lesson cache hit %s (%.2fs)" % (tag[:60], secs), flush=True)
            if ext == '.wav':
                small = to_m4a(hit)
                if small:
                    return ('/audio/' + os.path.basename(small), secs,
                            [len(t) / float(total) * secs if t else 0.0 for t in lines])
            return ('/audio/' + name + ext, secs,
                    [len(t) / float(total) * secs if t else 0.0 for t in lines])
    joined = "\n".join(spoken)
    total_chars = sum(len(t) for t in spoken) or 1
    try:
        url, secs = synth(joined, engine)
    except Exception as e:                       # noqa: BLE001 - a voice must not kill a lesson
        if engine == 'gemini' and edge_bin():
            # the pool can be spent mid-day while its seeded probe still passes
            print("tts: gemini failed (%r), speaking with edge" % (e,), flush=True)
            global _engine_choice
            _engine_choice = 'edge'
            engine = 'edge'
            if tag:
                name = _key(tag, 'lesson-edge')
                ext = '.mp3'
            url, secs = synth(joined, engine)
        else:
            raise
    if tag:
        try:
            src = os.path.join(CACHE, os.path.basename(url))
            dst = os.path.join(CACHE, name + ext)
            if os.path.exists(src) and src != dst:
                shutil.copyfile(src, dst)
                url = '/audio/' + name + ext
        except OSError:
            pass        # a cache write that fails costs a repeat request, never the lesson
    shares = [len(t) / float(total_chars) * secs if t else 0.0 for t in lines]
    if url.endswith('.wav'):
        small = to_m4a(os.path.join(CACHE, os.path.basename(url)))
        if small:
            url = '/audio/' + os.path.basename(small)
    return url, secs, shares


def synth_all(texts, engine=None):
    """Every line of one segment, voiced before the segment starts playing.

    Parallel, so a slow line delays the segment by a second or two instead of
    being dropped to another voice.
    """
    engine = engine or choose_engine()
    out = {}
    threads = []

    def one(i, t):
        try:
            out[i] = synth(t, engine)
        except Exception as e:      # noqa: BLE001 - reported by the caller
            out[i] = e

    for i, t in enumerate(texts):
        th = threading.Thread(target=one, args=(i, t), daemon=True)
        th.start()
        threads.append(th)
        if len(threads) % 3 == 0:
            for x in threads[-3:]:
                x.join(timeout=30)
    for th in threads:
        th.join(timeout=30)
    return out


def prefetch(texts):
    def run():
        for t in texts:
            try:
                synth(t)
            except Exception:
                pass
    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th
