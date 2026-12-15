#!/usr/bin/env python3
"""Mohamed salah — whiteboard server.

Serves the board (one folder up) and the tutor API:
  GET    /whiteboard-free-allowance
  POST   /whiteboard-sessions                     {question|title, demo?}
  GET    /whiteboard-sessions?limit=&query=&cursor=
  GET    /whiteboard-sessions/{uuid}
  DELETE /whiteboard-sessions/{uuid}
  POST   /whiteboard-sessions/{uuid}/turns        -> NDJSON stream
  GET    /whiteboard-sessions/{uuid}/turns
  POST   /whiteboard-sessions/{uuid}/ink          {group}
  PATCH  /whiteboard-sessions/{uuid}/ink          {groups:[id]}
  GET    /whiteboard-sessions/{uuid}/ink
  GET    /audio/{file}.mp3

Stdlib only. Voice needs the `edge-tts` package (free, no key).
"""
import json, os, re, sys, threading, time, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import lesson, store, tts  # noqa: E402

MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml", ".png": "image/png", ".mp3": "audio/mpeg", ".wav": "audio/wav",
        ".m4a": "audio/mp4",
        ".md": "text/markdown; charset=utf-8", ".ico": "image/x-icon"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "MohamedSalahBoard/1.0"

    # ---------- plumbing ----------
    def log_message(self, fmt, *a):
        sys.stderr.write("%s %s\n" % (time.strftime("%H:%M:%S"), fmt % a))

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,PATCH,DELETE,OPTIONS")

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            return {}

    def send_file(self, path):
        if not os.path.isfile(path):
            return self.send_json({"error": "not_found"}, 404)
        ext = os.path.splitext(path)[1].lower()
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        # a phone must never keep an old bundle: index.html and the js are no-store
        self.send_header("Cache-Control", "no-store, must-revalidate" if ext in (".html", ".js", ".css")
                         else "no-cache")
        self._cors()
        self.end_headers()
        self.wfile.write(data)

    # ---------- routes ----------
    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        p = unquote(u.path)
        q = parse_qs(u.query)
        try:
            if p == "/health":
                return self.send_json({"ok": True, "backend": lesson.backend(),
                                       "voice": tts.VOICE, "engine": tts.current_engine(),
                                       "label": tts.engine_label() if tts.current_engine() else None,
                                       "probe": tts.PROBE,
                                       "gemini_tts": bool(tts.KEY_POOL and tts.GEMINI_TTS), "tts": tts.available()})
            if p == "/tts-diagnose":
                return self.send_json(tts.diagnose())
            if p == "/whiteboard-free-allowance":
                a = store.allowance()
                a["backend"] = lesson.backend()
                a["voice"] = tts.VOICE
                a["tts"] = tts.available()
                return self.send_json(a)
            if p == "/whiteboard-sessions":
                rows, nxt = store.list_sessions(int(q.get("limit", ["20"])[0] or 20),
                                                (q.get("query", [""])[0] or ""),
                                                q.get("cursor", [None])[0])
                return self.send_json({"sessions": rows, "nextCursor": nxt})
            m = re.fullmatch(r"/whiteboard-sessions/([0-9a-f-]{36})(/turns|/ink)?", p)
            if m:
                sid, sub = m.group(1), m.group(2)
                s = store.get(sid)
                if not s:
                    return self.send_json({"error": "not_found"}, 404)
                if sub == "/turns":
                    return self.send_json({"turns": s.get("turns", [])})
                if sub == "/ink":
                    return self.send_json(s.get("ink", {"groups": []}))
                s = dict(s)
                s.pop("turns", None)
                return self.send_json(s)
            if p.startswith("/audio/"):
                name = os.path.basename(p)
                if not re.fullmatch(r"[0-9a-f]{18}\.(mp3|wav|m4a)", name):
                    return self.send_json({"error": "bad_name"}, 400)
                return self.send_file(os.path.join(tts.CACHE, name))
            if p == "/":
                return self.send_file(os.path.join(APP, "index.html"))
            target = os.path.normpath(os.path.join(APP, p.lstrip("/")))
            if target.startswith(APP) and os.path.isfile(target):
                return self.send_file(target)
            return self.send_json({"error": "not_found"}, 404)
        except Exception:
            traceback.print_exc()
            return self.send_json({"error": "server_error"}, 500)

    def do_POST(self):
        p = unquote(urlparse(self.path).path)
        try:
            if p == "/whiteboard-sessions":
                b = self.body()
                s = store.create(b.get("title") or b.get("question") or "لوحة", b.get("question") or "")
                return self.send_json(s, 201)
            m = re.fullmatch(r"/whiteboard-sessions/([0-9a-f-]{36})/turns", p)
            if m:
                return self.stream_turn(m.group(1), self.body())
            m = re.fullmatch(r"/whiteboard-sessions/([0-9a-f-]{36})/lessons", p)
            if m:
                try:
                    return self.stream_lesson(m.group(1), self.body())
                except Exception as e:      # noqa: BLE001 - a stream must end with a reason
                    traceback.print_exc()
                    try:
                        self.wfile.write((json.dumps({"event": "ERROR",
                                                      "reason": ("%s: %s" % (type(e).__name__, str(e)))[:180]},
                                                     ensure_ascii=False) + "\n").encode())
                        self.wfile.flush()
                    except Exception:
                        pass
                    return
            if p == "/plan-dump":
                b = self.body()
                q = (b.get("question") or "").strip()[:1000]
                if not q:
                    return self.send_json({"error": "bad_request"}, 400)
                segs, why = lesson.plan_whole_lesson(q, (b.get("subject") or "")[:120],
                                                     (b.get("track") or "")[:120])
                return self.send_json({"question": q, "segments": segs, "why": why or "",
                                       "backend": getattr(lesson, "LAST_BACKEND", None)})
            m = re.fullmatch(r"/whiteboard-sessions/([0-9a-f-]{36})/ink", p)
            if m:
                g = self.body().get("group") or self.body()
                out = store.add_ink(m.group(1), g)
                return self.send_json(out or {"error": "not_found"}, 200 if out else 404)
            return self.send_json({"error": "not_found"}, 404)
        except Exception:
            traceback.print_exc()
            return self.send_json({"error": "server_error"}, 500)

    def do_PATCH(self):
        p = unquote(urlparse(self.path).path)
        m = re.fullmatch(r"/whiteboard-sessions/([0-9a-f-]{36})/ink", p)
        if not m:
            return self.send_json({"error": "not_found"}, 404)
        groups = self.body().get("groups") or []
        out = store.delete_ink(m.group(1), groups)
        return self.send_json(out or {"error": "not_found"}, 200 if out else 404)

    def do_DELETE(self):
        p = unquote(urlparse(self.path).path)
        m = re.fullmatch(r"/whiteboard-sessions/([0-9a-f-]{36})", p)
        if not m:
            return self.send_json({"error": "not_found"}, 404)
        store.delete(m.group(1))
        return self.send_json({"deleted": True})

    # ---------- a whole lesson: plan, then one stream per segment ----------
    def stream_lesson(self, sid, body):
        """A lesson is not one turn: it is ordered segments on one board.

        PLAN gives the segments, then each segment streams its own beats and its
        own items, and the board keeps everything the segments before it drew.
        Nothing here ever waits for the voice: the pen moves, the audio joins.
        """
        s = store.get(sid)
        if not s:
            return self.send_json({"error": "not_found"}, 404)
        question = (body.get("question") or "").strip()[:1000]
        subject = (body.get("subject") or "").strip()[:120]
        track = (body.get("track") or "").strip()[:120]
        if not question:
            return self.send_json({"error": "bad_request"}, 400)

        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self._cors()
        self.end_headers()
        self.close_connection = True
        lines = []
        started = time.time()
        emit_lock = threading.Lock()

        def emit(obj):
            with emit_lock:
                lines.append(obj)
                try:
                    self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode())
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass

        # A plan can take 20-30s, and a proxy or a phone drops a stream that sends
        # nothing at all. One immediate byte plus a quiet heartbeat keeps it open.
        hb_stop = threading.Event()

        def heartbeat():
            while not hb_stop.wait(4.0):
                emit({"event": "PING"})

        threading.Thread(target=heartbeat, daemon=True).start()
        emit({"event": "PING"})

        be = lesson.backend()
        # the curriculum lesson the student tapped: the same lesson replays with the same
        # words and the same track, at no model call and no voice request
        tag = "|".join([subject, track, question])[:200]
        cached = None
        offline_why = ""
        try:
            cached = tts.lesson_cache_get(tag)
            if cached:
                segments = cached["plan"]
                print("lesson cache hit (plan+voice): %s" % tag[:60], flush=True)
            else:
                # the warm plan: a lesson planned before is drawn from disk, no model call
                segments = lesson.plan_cache_get(tag)
                if segments:
                    print("warm plan hit: %s" % tag[:60], flush=True)
                else:
                    def slow_note():
                        emit({"event": "NOTE",
                              "text": "الموديل بيفكر… أول صندوق هيظهر على السبورة"})
                    whole, offline_why = lesson.plan_whole_lesson(
                        question, subject, track, on_slow=slow_note, compact=True)
                    segments = [{"title": g["title"], "beats": g["beats"]} for g in whole]
                    if not offline_why:
                        lesson.plan_cache_set(tag, segments)
                        # and the detailed lesson is fetched in the background, so the next
                        # time he opens this exact lesson it is both deep and instant
                        def deepen():
                            try:
                                deep, why2 = lesson.plan_whole_lesson(question, subject, track)
                                if not why2:
                                    lesson.plan_cache_set(tag, [{"title": g["title"], "beats": g["beats"]}
                                                                for g in deep])
                                    print("deep plan cached: %s" % tag[:50], flush=True)
                            except Exception as e2:          # noqa: BLE001
                                print("deep plan failed: %r" % (e2,), flush=True)
                        threading.Thread(target=deepen, daemon=True).start()
        except Exception as e:                       # noqa: BLE001 - the student gets a reason
            traceback.print_exc()
            hb_stop.set()
            emit({"event": "ERROR", "reason": ("%s: %s" % (type(e).__name__, str(e)))[:180]})
            store.add_turn(sid, question, lines)
            return

        # the voice is decided in the background: the first box must not wait for it
        engine_box = {"engine": None}
        engine_ready = threading.Event()

        def decide_voice():
            try:
                engine_box["engine"] = tts.choose_engine()
            except Exception:
                engine_box["engine"] = "none"
            engine_ready.set()
            emit({"event": "VOICE", "voice": tts.engine_label()})

        be = getattr(lesson, "LAST_BACKEND", None) or be
        emit({"event": "START", "dslVersion": 2, "backend": be if not offline_why else "offline",
              "title": question, "voice": "pending", "segments": len(segments)})
        hb_stop.set()
        emit({"event": "PLAN", "segments": [{"i": i + 1, "title": g["title"]}
                                            for i, g in enumerate(segments)]})
        if offline_why:
            # the pen still draws, and the board says in Arabic why the lesson is thin.
            # the technical reason stays in the log: the student needs a sentence, not a trace
            self.log_message("plan offline: %s", offline_why)
            emit({"event": "ERROR",
                  "reason": "الموديل مش راضي يرد دلوقتي، فالدرس ده مختصر. جرّب تاني بعد دقيقة."})
        threading.Thread(target=decide_voice, daemon=True).start()

        # one TTS call for the whole lesson: one request, one continuous track
        voice_box = {"url": None, "secs": 0.0, "shares": {}, "announced": False,
                     "done": threading.Event()}

        def voice_lesson(all_says):
          try:
              if cached:
                  for si, bi, share in cached["shares"]:
                      voice_box["shares"][(int(si), int(bi))] = share
                  voice_box["url"] = cached["url"]
                  voice_box["secs"] = cached["secs"]
                  emit({"event": "AUDIO", "audioUrl": cached["url"],
                        "duration": round(float(cached["secs"]), 2), "whole": True})
                  voice_box["announced"] = True
                  return
              engine_ready.wait(timeout=30)
              engine = engine_box["engine"] or "none"
              if engine == "none":
                  emit({"event": "VOICE_FAILED", "reason": "no_engine"})
                  return
              # a voice line at a time, a few at once: a whole lesson as ONE request
              # takes minutes on the free engine, so the first line is what matters
              # and it must reach the phone while the pen is still on that line
              jobs = [(si, bi, (t or "").strip())
                      for si, says in enumerate(all_says)
                      for bi, t in enumerate(says) if (t or "").strip()]
              jlock = threading.Lock()

              def line_worker():
                  while True:
                      with jlock:
                          if not jobs:
                              return
                          si, bi, text = jobs.pop(0)
                      try:
                          url, secs, _sh = tts.synth_lesson([text], engine,
                                                           tag="line|%s|%s" % (engine, text))
                      except Exception as e:                 # noqa: BLE001
                          self.log_message("tts line failed: %s", e)
                          continue
                      with jlock:
                          voice_box["shares"][(si, bi)] = secs
                          if not voice_box["url"]:
                              voice_box["url"] = url
                              voice_box["secs"] = secs
                      emit({"event": "AUDIO", "speechIndex": bi, "segmentIndex": si,
                            "audioUrl": url, "duration": round(secs, 2)})

              workers = [threading.Thread(target=line_worker, daemon=True) for _ in range(5)]
              for th in workers:
                  th.start()
              for th in workers:
                  th.join()
          except Exception as e:
            self.log_message("voice thread died: %s", e)

        def voice_runner(all_says):
            try:
                voice_lesson(all_says)
            finally:
                voice_box["done"].set()      # the stream may outlive the voice, never the reverse

        threading.Thread(target=voice_runner,
                         args=([[(bt.get("say") or "").strip() for bt in seg["beats"]]
                                for seg in segments],), daemon=True).start()

        y = 110
        for i, seg in enumerate(segments):
            emit({"event": "SEGMENT_START", "i": i + 1, "n": len(segments), "title": seg["title"]})
            beats = seg["beats"]
            if any(bt.get("items") is not None for bt in beats):
                # AcadAI's steps: the marks were compiled from their blocks, so the
                # beat already knows what it draws and nothing is laid out twice
                by_beat = {}
                for bi, bt in enumerate(beats):
                    mine = []
                    for it in (bt.get("items") or []):
                        it["id"] = "s%d_%s" % (i + 1, it["id"])
                        mine.append(it)
                        y = max(y, it["bounds"][1] + it["bounds"][3] + 84)
                    by_beat[bi] = mine
                items = []
            else:
                items, y = lesson.build_scene(beats, y)
                by_beat = {}
                for it in items:
                    bi = int(it["id"][1:].split("_")[0])
                    it["id"] = "s%d_%s" % (i + 1, it["id"])   # ids must not collide across segments
                    by_beat.setdefault(bi, []).append(it)
            for bi, beat in enumerate(beats):
                beat_t0 = time.time()
                say = (beat.get("say") or "").strip()
                # give the voice a moment to arrive for THIS line, then draw anyway:
                # a slow voice delays a line, never the board
                waited = time.time()
                while (time.time() - waited) < 5.0 and not voice_box["shares"].get((i, bi)):
                    if voice_box["done"].is_set() and not voice_box["shares"].get((i, bi)):
                        break
                    time.sleep(0.1)
                emit({"event": "SPEECH", "speechIndex": bi, "text": say})
                # pace the pen to the voice when its length is known by now, else estimate;
                # either way nothing here waits for synthesis
                share = voice_box["shares"].get((i, bi))
                if share:
                    dur = share                      # the voice is known: keep the pen on it
                    span = max(1.0, min(3.4, dur * 0.55))
                else:
                    # no voice yet: the pen keeps its own clock and never waits for one,
                    # and a lesson is paced to finish inside about a minute
                    dur = max(1.0, min(3.2, len(say) / 26.0))
                    span = max(0.7, min(1.8, dur * 0.5))
                mine = by_beat.get(bi, [])
                step = span / max(1, len(mine))
                for k, it in enumerate(mine):
                    time.sleep(step if k else min(0.45, step))
                    if any(m.get("kind") == "TEXT" for m in it.get("marks", [])):
                        emit({"event": "LOOK", "rect": it["bounds"]})
                    emit({"event": "ITEM", "item": it, "lineIndex": k})
                rest = dur - (time.time() - beat_t0)
                if rest > 0:
                    # the sentence finishes before the next idea, but never at the price
                    # of a board that sits still
                    time.sleep(min(rest, 8.0 if share else 1.8))
            emit({"event": "SEGMENT_END", "i": i + 1, "n": len(segments)})

        # a lesson is silent if the track is still being made when the stream closes, so
        # the stream waits for the voice before it says DONE
        if not voice_box["done"].is_set():
            voice_box["done"].wait(25)
        emit({"event": "DONE", "segments": len(segments),
              "seconds": round(time.time() - started, 2),
              "audio": bool(voice_box["url"]),
              "backend": "offline" if offline_why else be})
        store.add_turn(sid, question, lines)

    # ---------- the stream ----------
    def stream_turn(self, sid, body):
        s = store.get(sid)
        if not s:
            return self.send_json({"error": "not_found"}, 404)
        question = (body.get("question") or "").strip()[:1000]
        demo = bool(body.get("demo"))
        if not question and not demo:
            question = s.get("title") or "اشرحلي الموضوع ده"

        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store, no-transform")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self._cors()
        self.end_headers()
        self.close_connection = True
        lines = []
        started = time.time()

        emit_lock = threading.Lock()

        def emit(obj):
            with emit_lock:
                lines.append(obj)
                try:
                    self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n").encode())
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    pass

        try:
            title, beats, be = lesson.plan(question, demo=demo)
        except lesson.PlannerError as e:
            emit({"event": "START", "dslVersion": 2, "backend": lesson.backend()})
            emit({"event": "ERROR", "code": e.code, "message": e.message})
            store.add_turn(sid, question, lines)
            return

        items, _next_y = lesson.build_scene(beats)
        frames, looks = lesson.frames_and_looks(beats, items)
        engine = tts.choose_engine()          # one voice for the whole lesson, decided up front
        emit({"event": "START", "dslVersion": 2, "backend": be, "title": title,
              "voice": tts.engine_label()})
        for f in frames:
            emit({"event": "FRAME", "frame": f})

        # one voice for the whole lesson, decided once, and every line of the
        # segment voiced before the segment starts: a slow line delays the board
        # instead of dropping that sentence to a different voice
        says = [(bt.get("say") or "").strip() for bt in beats]
        voiced = {} if engine == 'none' else tts.synth_all(says, engine)
        for i, got in voiced.items():
            if isinstance(got, tuple):
                emit({"event": "AUDIO", "speechIndex": i, "audioUrl": got[0],
                      "duration": round(got[1], 2)})
            elif says[i]:
                self.log_message("tts failed for sentence %d: %s", i, got)
                emit({"event": "AUDIO_FAILED", "speechIndex": i, "text": says[i]})
        if engine == 'none':
            for i, t in enumerate(says):
                if t:
                    emit({"event": "AUDIO_FAILED", "speechIndex": i, "text": t})

        by_beat = {}
        for it in items:
            bi = int(it["id"][1:].split("_")[0])
            by_beat.setdefault(bi, []).append(it)

        for bi, beat in enumerate(beats):
            say = (beat.get("say") or "").strip()
            emit({"event": "SPEECH", "speechIndex": bi, "text": say})
            dur = max(1.6, min(9.0, len(say) / 13.0))
            got = voiced.get(bi)
            if isinstance(got, tuple):
                dur = got[1]
            mine = by_beat.get(bi, [])
            span = max(1.0, min(3.4, dur * 0.55))
            step = span / max(1, len(mine))
            for k, it in enumerate(mine):
                time.sleep(step if k else min(0.45, step))
                # the camera follows the written item, not the arrows between them
                if any(m.get("kind") == "TEXT" for m in it.get("marks", [])):
                    emit({"event": "LOOK", "rect": it["bounds"]})
                emit({"event": "ITEM", "item": it, "lineIndex": k})

        emit({"event": "DONE", "turnId": "t%d" % int(started * 1000),
              "seconds": round(time.time() - started, 2), "backend": be})
        store.add_turn(sid, question, lines)


def main():
    port = int(os.environ.get("PORT") or (sys.argv[1] if len(sys.argv) > 1 else 8787))
    host = os.environ.get("HOST", "0.0.0.0")
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    print("board + tutor on http://localhost:%d  (backend=%s, voice=%s, tts=%s)"
          % (port, lesson.backend(), tts.VOICE, tts.available()), flush=True)
    print("env: key_pool=%d [%s]  GEMINI_TTS_VOICE=%s  GEMINI_TTS_MODEL=%s  "
          "TTS_VOICE=%s  edge_bin=%s"
          % (len(tts.KEY_POOL), ', '.join(tts._mask(k) for k in tts.KEY_POOL) or 'none',
             tts.GEMINI_VOICE, tts.GEMINI_TTS_MODEL,
             tts.VOICE, tts.edge_bin()), flush=True)

    def _boot_probe():
        try:
            print("boot tts probe: %s" % json.dumps(tts.diagnose(), ensure_ascii=False), flush=True)
        except Exception as e:      # noqa: BLE001 - the server must start regardless
            print("boot tts probe crashed: %r" % (e,), flush=True)

    threading.Thread(target=_boot_probe, daemon=True).start()
    srv.serve_forever()


if __name__ == "__main__":
    main()
