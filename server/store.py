"""Tiny JSON-file store for sessions. Stdlib only, no database."""
import json, os, threading, time, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("BOARD_DATA", os.path.join(HERE, "data"))
FILE = os.path.join(DATA, "sessions.json")
_lock = threading.Lock()
FREE_LIMIT = int(os.environ.get("FREE_TURN_LIMIT", "40"))
WINDOW_DAYS = int(os.environ.get("FREE_WINDOW_DAYS", "7"))


def _load():
    try:
        with open(FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"sessions": {}}


def _save(db):
    os.makedirs(DATA, exist_ok=True)
    tmp = FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False)
    os.replace(tmp, FILE)


def new_id():
    return str(uuid.uuid4())


def create(title, question=""):
    with _lock:
        db = _load()
        sid = new_id()
        db["sessions"][sid] = {
            "uuid": sid, "title": (title or question or "لوحة")[:80],
            "thumbnailText": (title or question or "")[:120],
            "createdAt": int(time.time() * 1000),
            "lastTurnOn": int(time.time() * 1000),
            "turns": [], "ink": {"groups": []},
        }
        _save(db)
        return db["sessions"][sid]


def get(sid):
    return _load()["sessions"].get(sid)


def delete(sid):
    with _lock:
        db = _load()
        ok = db["sessions"].pop(sid, None) is not None
        _save(db)
        return ok


def list_sessions(limit=20, query="", cursor=None):
    db = _load()
    rows = sorted(db["sessions"].values(), key=lambda s: s.get("lastTurnOn", 0), reverse=True)
    if query:
        q = query.lower()
        rows = [r for r in rows if q in (r.get("title") or "").lower()]
    if cursor:
        try:
            after = int(cursor)
            rows = [r for r in rows if r.get("lastTurnOn", 0) < after]
        except ValueError:
            pass
    page = rows[:limit]
    nxt = str(page[-1]["lastTurnOn"]) if len(rows) > limit and page else None
    return [{k: v for k, v in r.items() if k not in ("turns", "ink")} for r in page], nxt


def add_turn(sid, question, lines):
    with _lock:
        db = _load()
        s = db["sessions"].get(sid)
        if not s:
            return None
        s["turns"].append({"question": question, "at": int(time.time() * 1000), "lines": lines})
        s["lastTurnOn"] = int(time.time() * 1000)
        _save(db)
        return s


def add_ink(sid, group):
    with _lock:
        db = _load()
        s = db["sessions"].get(sid)
        if not s:
            return None
        s["ink"].setdefault("groups", []).append(group)
        _save(db)
        return s["ink"]


def delete_ink(sid, groups):
    with _lock:
        db = _load()
        s = db["sessions"].get(sid)
        if not s:
            return None
        keep = [g for g in s["ink"].get("groups", []) if g.get("id") not in set(groups)]
        s["ink"]["groups"] = keep
        _save(db)
        return s["ink"]


def allowance():
    db = _load()
    since = time.time() - WINDOW_DAYS * 86400
    used = 0
    for s in db["sessions"].values():
        for t in s.get("turns", []):
            if t.get("at", 0) / 1000.0 >= since:
                used += 1
    remaining = max(0, FREE_LIMIT - used)
    return {
        "isLimited": remaining == 0, "limit": FREE_LIMIT, "remaining": remaining,
        "used": used, "windowDays": WINDOW_DAYS,
        "resetsAt": int((since + WINDOW_DAYS * 86400) * 1000),
    }
