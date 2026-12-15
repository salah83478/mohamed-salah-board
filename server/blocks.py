"""AcadAI's lesson vocabulary, drawn on our board.

Their format is {title, language, steps[]}; a step is one spoken line plus the
blocks drawn while it plays. This module is the compiler: it turns a step list into
the marks our renderer already knows (TEXT / STROKE / FILL), so the drawing code
stays exactly as it was and the vocabulary is theirs.

Every block type in docs/whiteboard-schema.md has a case here. An unknown type
becomes a plain text block, which is what their own client does.
"""
import math

W = 594
PAD = 30
X = 72
GAP = 92
FS = 32

TINT = {"yellow": "#fff3bf", "green": "#d8f3dc", "blue": "#dbe9ff", "pink": "#ffe0ec"}
INK = {"black": "#1d2230", "blue": "#1c7ed6", "red": "#e03131", "green": "#2f9e44",
       "orange": "#e8590c", "gray": "#868e96"}


def _ink(name):
    return INK.get((name or "black").strip().lower(), "#1d2230")


def _box_path(x, y, w, h):
    return "M%d %dh%dv%dh-%dz" % (x, y, w, h, w)


def _lines(text, width):
    per = max(8, int((width - 2 * PAD) / 15.0))
    n = 0
    for para in str(text).split("\n"):
        n += max(1, -(-len(para) // per))
    return max(1, n)


class Page:
    """A column down the board; every block takes the next slot."""

    def __init__(self, y=110):
        self.y = y
        self.n = 0

    def take(self, h):
        y = self.y
        self.y = y + h + GAP
        self.n += 1
        return X, y


def _text_item(pid, x, y, w, h, text, size=FS, tint=None, color="#141a26",
               align="right", rules=None, strike=False):
    marks = []
    if tint:
        marks.append({"kind": "FILL", "color": tint, "opacity": 1.0, "path": _box_path(x, y, w, h)})
    rl = list(rules or [])
    if strike:
        rl.append({"from": [x + PAD, y + h / 2], "to": [x + w - PAD, y + h / 2], "width": 3, "at": 0})
    marks.append({
        "kind": "TEXT", "color": color, "direction": "rtl", "characters": len(text),
        "hasHalo": bool(tint), "hand": True, "align": align,
        "runs": [{"text": text, "at": [x + PAD, y + PAD], "width": w - 2 * PAD,
                  "size": size, "font": "hand"}],
        "rules": rl,
    })
    return {"id": pid, "bounds": [x, y, w, h], "marks": marks}


def _rule_item(pid, x, y, w, path, color="#2b3242", width=4.0, fill=False):
    return {"id": pid, "bounds": [x, y, w, 120],
            "marks": [{"kind": "FILL" if fill else "STROKE", "color": color,
                       "width": width, "path": path, "diagram": True}]}


def text_block(page, b, pid):
    t = str(b.get("text") or "").strip()
    if not t:
        return None
    size = FS
    if str(b.get("size") or "").lower() in ("big", "large", "xl"):
        size = 40
    tint = TINT.get(str(b.get("color") or "").lower())
    h = PAD * 2 + _lines(t, W) * int(size * 1.55)
    x, y = page.take(h)
    return [_text_item(pid, x, y, W, h, t, size=size, tint=tint,
                       align="center" if str(b.get("align") or "") == "center" else "right")]


def title_block(page, b, pid):
    t = str(b.get("text") or "").strip()
    if not t:
        return None
    h = PAD * 2 + _lines(t, W) * 62
    x, y = page.take(h)
    return [_text_item(pid, x, y, W, h, t, size=40, tint=TINT["blue"], align="center",
                       rules=[{"from": [x + PAD, y + h - PAD], "to": [x + W - PAD, y + h - PAD],
                               "width": 3, "at": 0}])]


def heading_block(page, b, pid):
    t = str(b.get("text") or "").strip()
    if not t:
        return None
    h = PAD * 2 + _lines(t, W) * 52
    x, y = page.take(h)
    return [_text_item(pid, x, y, W, h, t, size=34, color=_ink(b.get("color")),
                       rules=[{"from": [x + PAD, y + h - PAD], "to": [x + W - PAD, y + h - PAD],
                               "width": 3, "at": 0}])]


def bullets_block(page, b, pid):
    items = [str(i).strip() for i in (b.get("items") or b.get("bullets") or []) if str(i).strip()]
    if not items:
        return None
    body = "\n".join("• " + i for i in items)
    h = PAD * 2 + _lines(body, W) * 50
    x, y = page.take(h)
    return [_text_item(pid, x, y, W, h, body, size=30, tint=TINT.get(str(b.get("color") or "").lower()))]


def flow_block(page, b, pid):
    nodes = [str(n).strip() for n in (b.get("nodes") or b.get("items") or []) if str(n).strip()]
    if not nodes:
        return None
    horiz = str(b.get("direction") or "h").lower().startswith("h")
    out = []
    if horiz:
        n = min(3, len(nodes))
        bw = int((W - (n - 1) * 24) / n)
        h = 120
        x, y = page.take(h + (len(nodes) - 1) // 3 * 0)
        for i, label in enumerate(nodes[:6]):
            row, col = divmod(i, 3)
            bx = x + col * (bw + 24)
            by = y + row * (h + 70)
            out.append(_text_item("%s_n%d" % (pid, i), bx, by, bw, h, label, size=24,
                                  tint=TINT["yellow"], align="center"))
            if col:
                out.append(_rule_item("%s_a%d" % (pid, i), bx - 24, by + h / 2 - 12,
                                      24, "M%d %d L%d %d" % (bx - 22, by + h / 2, bx - 4, by + h / 2),
                                      width=3.0))
        page.y = y + ((len(nodes[:6]) + 2) // 3) * (h + 70) + GAP
    else:
        h = 96
        for i, label in enumerate(nodes[:6]):
            x, y = page.take(h + 46)
            out.append(_text_item("%s_n%d" % (pid, i), x, y, W, h, label, size=26,
                                  tint=TINT["yellow"], align="center"))
            if i < len(nodes[:6]) - 1:
                out.append(_rule_item("%s_a%d" % (pid, i), x, y + h, W,
                                      "M%d %d L%d %d" % (x + W / 2, y + h + 6, x + W / 2, y + h + 40),
                                      width=3.0))
    return out


def table_block(page, b, pid):
    header = [str(h) for h in (b.get("header") or b.get("headers") or [])]
    rows = [[str(c) for c in r] for r in (b.get("rows") or []) if isinstance(r, (list, tuple))]
    if not header and not rows:
        return None
    cols = max([len(header)] + [len(r) for r in rows] or [1]) or 1
    cw = int(W / cols)
    line_h = 46
    h = PAD * 2 + (len(rows) + (1 if header else 0)) * line_h
    x, y = page.take(h)
    out = []
    if header:
        out.append(_text_item("%s_h" % pid, x, y, W, PAD * 2 + line_h, "  |  ".join(header),
                              size=24, tint=TINT["green"], align="right"))
    for ri, r in enumerate(rows):
        out.append(_text_item("%s_r%d" % (pid, ri), x, y + (PAD * 2 + line_h) * (ri + 1) - PAD,
                              W, PAD * 2 + line_h, "  |  ".join(r), size=24))
    return out


def note_block(page, b, pid):
    t = str(b.get("text") or "").strip()
    sub = str(b.get("sub") or "").strip()
    body = (t + ("\n" + sub if sub else "")).strip()
    if not body:
        return None
    h = PAD * 2 + _lines(body, W) * 48
    x, y = page.take(h)
    return [_text_item(pid, x, y, W, h, body, size=27,
                       tint=TINT.get(str(b.get("color") or "yellow").lower(), TINT["yellow"]))]


def correction_block(page, b, pid):
    wrong = str(b.get("wrong") or "").strip()
    right = str(b.get("right") or "").strip()
    out = []
    if wrong:
        h = PAD * 2 + _lines(wrong, W) * 50
        x, y = page.take(h)
        out.append(_text_item("%s_w" % pid, x, y, W, h, wrong, size=30, color="#e03131", strike=True))
    if right:
        h = PAD * 2 + _lines(right, W) * 50
        x, y = page.take(h)
        out.append(_text_item("%s_r" % pid, x, y, W, h, right, size=30,
                              tint=TINT["green"], color="#141a26"))
    return out or None


def equation_block(page, b, pid):
    t = str(b.get("text") or b.get("tex") or b.get("latex") or "").strip()
    if not t:
        return None
    h = PAD * 2 + _lines(t, W) * 56
    x, y = page.take(h)
    return [_text_item(pid, x, y, W, h, t, size=36, tint=TINT["blue"], align="center",
                       rules=[{"from": [x + PAD, y + h - PAD], "to": [x + W - PAD, y + h - PAD],
                               "width": 3, "at": 0}])]


def keybox_block(page, b, pid):
    t = str(b.get("text") or "").strip()
    if not t:
        return None
    h = PAD * 2 + _lines(t, W) * 50
    x, y = page.take(h)
    return [_text_item(pid, x, y, W, h, t, size=31, tint=TINT["green"],
                       rules=[{"from": [x + PAD, y + h - PAD - 10], "to": [x + W - PAD, y + h - PAD - 10],
                               "width": 24, "at": 0}])]


def doodle_block(page, b, pid):
    label = str(b.get("label") or b.get("text") or b.get("icon") or "").strip()
    if not label:
        return None
    h = 110
    x, y = page.take(h)
    return [_text_item(pid, x, y, min(W, 300), h, label, size=28,
                       tint=TINT.get(str(b.get("color") or "pink").lower(), TINT["pink"]),
                       align="center")]


# ---------------- the figure family: their raw map, our paths ----------------
def _fig_frame(page, b, h=340):
    x, y = page.take(h)
    return x, y, W, h


def figure_block(page, b, pid, kind):
    x, y, w, h = _fig_frame(page, b)
    cx, cy = x + w / 2, y + h / 2
    label = str(b.get("text") or b.get("title") or "").strip()
    out = []
    if kind in ("venn",):
        r = 95
        out.append(_rule_item(pid + "c1", x, y, w,
                              "M%d %d C%d %d %d %d %d %d C%d %d %d %d %d %d Z" % (
                                  cx - r * 0.7, cy - r, cx - r * 1.8, cy - r * 0.5, cx - r * 1.8, cy + r * 0.6,
                                  cx - r * 0.7, cy + r, cx + r * 0.4, cy + r, cx + r * 0.4, cy - r,
                                  cx - r * 0.7, cy - r), color="#1c7ed6", width=4))
        out.append(_rule_item(pid + "c2", x, y, w,
                              "M%d %d C%d %d %d %d %d %d C%d %d %d %d %d %d Z" % (
                                  cx + r * 0.7, cy - r, cx + r * 1.8, cy - r * 0.5, cx + r * 1.8, cy + r * 0.6,
                                  cx + r * 0.7, cy + r, cx - r * 0.4, cy + r, cx - r * 0.4, cy - r,
                                  cx + r * 0.7, cy - r), color="#e8590c", width=4))
    elif kind in ("cycle",):
        r = 110
        out.append(_rule_item(pid + "c", x, y, w,
                              "M%d %d C%d %d %d %d %d %d C%d %d %d %d %d %d Z" % (
                                  cx, cy - r, cx + r, cy - r, cx + r, cy + r, cx, cy + r,
                                  cx - r, cy + r, cx - r, cy - r, cx, cy - r), color="#1c7ed6", width=4))
        out.append(_rule_item(pid + "t", x, y, w,
                              "M%d %d L%d %d L%d %d Z" % (cx - 14, cy - r - 16, cx + 14, cy - r - 16,
                                                          cx, cy - r + 2), color="#1c7ed6", width=2, fill=True))
    elif kind in ("timeline", "numberline"):
        out.append(_rule_item(pid + "l", x, y, w, "M%d %d L%d %d" % (x + 40, cy, x + w - 40, cy),
                              width=4))
        for i in range(5):
            tx = x + 40 + (w - 80) * i / 4.0
            out.append(_rule_item(pid + "t%d" % i, x, y, w,
                                  "M%d %d L%d %d" % (tx, cy - 14, tx, cy + 14), width=3))
    elif kind in ("tree", "mindmap"):
        out.append(_rule_item(pid + "root", x, y, w,
                              "M%d %d L%d %d" % (cx, cy, cx - 150, cy - 90), width=3))
        out.append(_rule_item(pid + "r2", x, y, w,
                              "M%d %d L%d %d" % (cx, cy, cx - 150, cy + 90), width=3))
        out.append(_rule_item(pid + "r3", x, y, w,
                              "M%d %d L%d %d" % (cx, cy, cx + 150, cy - 90), width=3))
        out.append(_rule_item(pid + "r4", x, y, w,
                              "M%d %d L%d %d" % (cx, cy, cx + 150, cy + 90), width=3))
        out.append(_rule_item(pid + "hub", x, y, w,
                              "M%d %d m-46 0 a46 46 0 1 0 92 0 a46 46 0 1 0 -92 0" % (cx, cy),
                              color="#1c7ed6", width=4))
    elif kind in ("atom",):
        for i, rr in enumerate((60, 95, 130)):
            out.append(_rule_item(pid + "o%d" % i, x, y, w,
                                  "M%d %d m-%d 0 a%d %d 0 1 0 %d 0 a%d %d 0 1 0 -%d 0" % (
                                      cx, cy, rr, rr, int(rr * 0.55), rr * 2, rr, int(rr * 0.55), rr * 2),
                                  color="#1c7ed6" if i % 2 == 0 else "#e8590c", width=3))
        out.append(_rule_item(pid + "n", x, y, w,
                              "M%d %d m-18 0 a18 18 0 1 0 36 0 a18 18 0 1 0 -36 0" % (cx, cy),
                              color="#e03131", width=3, fill=True))
    elif kind in ("chart", "barchart", "piechart", "linechart", "graph", "plot", "geometry"):
        # never an invented chart: the values come from the lesson's own relation,
        # and when there is no relation to read, there is no figure
        series, how = relation_series(b.get("_eq") or "")
        if not series:
            page.y -= h + GAP
            return None
        return plot_block(page, b, pid, series, label, kind)
    else:                      # code / work / solution / anything raw
        out.append(_rule_item(pid + "fr", x, y, w,
                              "M%d %d h%d v%d h-%d z" % (x, y, w, h, w), color="#868e96", width=2))
        if label:
            out.append(_text_item(pid + "t", x, y, w, h, label, size=28))
        return out
    if label:
        out.append(_text_item(pid + "t", x, y, w, 60, label, size=26, align="center"))
    return out


def relation_series(eq_text, n=6):
    """Read a plottable relation out of the lesson's own equation.

    A chart that disagrees with the sentence above it is worse than no chart, so the
    values are computed here from the formula the lesson is teaching, and a figure
    whose data cannot be derived is not drawn at all. Only shapes whose direction is
    unambiguous are accepted: inverse square, inverse, square, linear.
    """
    import re as _re
    t = str(eq_text or "").strip().lower().replace("²", "^2").replace("٣", "3")
    if "=" not in t or "/" not in t and "*" not in t and "×" not in t:
        return None, ""
    rhs = t.split("=", 1)[1]
    xs = list(range(1, n + 1))
    if _re.search(r"/\s*[a-z\u0621-\u064a][\w]*\s*\^\s*2", rhs):
        return [(x, 1.0 / (x * x)) for x in xs], "1/r²"
    if _re.search(r"/\s*[a-z\u0621-\u064a][\w]*", rhs):
        return [(x, 1.0 / x) for x in xs], "1/r"
    if _re.search(r"[a-z\u0621-\u064a][\w]*\s*\^\s*2\s*$", rhs):
        return [(x, float(x * x)) for x in xs], "r²"
    if _re.search(r"[×*]\s*[a-z\u0621-\u064a][\w]*\s*$", rhs):
        return [(x, float(x)) for x in xs], "r"
    return None, ""


def plot_block(page, b, pid, series, label, kind="line"):
    """A real plot: the axes, the curve computed from the relation, and its label."""
    x, y, w, h = _fig_frame(page, b)
    out = []
    left, bottom, top, right = x + 70, y + h - 50, y + 30, x + w - 40
    out.append(_rule_item(pid + "ax", x, y, w,
                          "M%d %d L%d %d L%d %d" % (left, top, left, bottom, right, bottom),
                          width=3))
    if not series:
        if label:
            out.append(_text_item(pid + "t", x, y, w, 60, label, size=26, align="center"))
        return out
    ys = [v for _x, v in series]
    ymax = max(ys) or 1.0
    pts = []
    for i, (xv, yv) in enumerate(series):
        px = left + (right - left) * i / max(1, len(series) - 1)
        py = bottom - (bottom - top) * (yv / ymax)
        pts.append((px, py))
    d = "M%.1f %.1f " % pts[0] + " ".join("L%.1f %.1f" % p for p in pts[1:])
    out.append(_rule_item(pid + "c", x, y, w, d, color="#1c7ed6", width=4))
    for i, (px, py) in enumerate(pts):
        out.append(_rule_item(pid + "p%d" % i, x, y, w,
                              "M%.0f %.0f m-7 0 a7 7 0 1 0 14 0 a7 7 0 1 0 -14 0" % (px, py),
                              color="#e8590c", width=2, fill=True))
    if label:
        out.append(_text_item(pid + "t", x, y, w, 60, label, size=26, align="center"))
    return out


def diagram_block(page, b, pid):
    """A drawing a lesson already carries as raw marks (our older seeds): keep it
    exactly as it was drawn instead of replacing it with a generic figure."""
    w = float(b.get("w") or 560)
    h = float(b.get("h") or 340)
    marks = b.get("marks") or []
    if not marks:
        return None
    x, y = page.take(h)
    out = []
    for i, mk in enumerate(marks[:24]):
        if not isinstance(mk, dict):
            continue
        d = str(mk.get("path") or "").strip()
        if not d:
            continue
        # the marks were authored in a 0..w, 0..h box: move them into the page
        parts, k = [], 0
        import re as _re
        for tok in _re.findall(r"[A-Za-z]|-?\d*\.?\d+(?:e[-+]?\d+)?", d):
            if _re.match(r"[A-Za-z]", tok):
                parts.append(tok)
                continue
            v = float(tok)
            parts.append("%.1f" % (v + (x if k % 2 == 0 else y)))
            k += 1
        out.append({"id": "%s_d%d" % (pid, i), "bounds": [x, y, w, h],
                    "marks": [{"kind": str(mk.get("kind") or "STROKE").upper(),
                               "color": _ink(str(mk.get("color") or "")),
                               "width": max(1.0, min(8.0, float(mk.get("width") or 3))),
                               "path": " ".join(parts), "diagram": True, "opacity": 1.0}]})
    return out or None


FIGURES = {"graph", "plot", "geometry", "chart", "barchart", "piechart", "linechart",
           "numberline", "number_line", "number-line", "venn", "cycle", "timeline",
           "tree", "mindmap", "mind_map", "mind-map", "atom", "code", "work", "solution"}


def _kind(b):
    t = str(b.get("type") or "text").strip().lower().replace(" ", "")
    return t


def compile_block(page, b, pid):
    if isinstance(b, str):
        b = {"type": "text", "text": b}
    if not isinstance(b, dict):
        return None
    kind = _kind(b)
    if kind in ("title",):
        return title_block(page, b, pid)
    if kind in ("heading", "subtitle"):
        return heading_block(page, b, pid)
    if kind in ("bullets", "list"):
        return bullets_block(page, b, pid)
    if kind in ("flow", "flowchart", "chain"):
        return flow_block(page, b, pid)
    if kind in ("table",):
        return table_block(page, b, pid)
    if kind in ("doodles", "icons"):
        out = []
        for i, it in enumerate(b.get("items") or []):
            sub = {"type": "doodle"}
            if isinstance(it, dict):
                sub.update(it)
            else:
                sub["label"] = str(it)
            got = doodle_block(page, sub, "%s_d%d" % (pid, i))
            if got:
                out.extend(got)
        return out or None
    if kind in ("doodle", "icon"):
        return doodle_block(page, b, pid)
    if kind in ("annotate", "note"):
        return note_block(page, b, pid)
    if kind in ("correction", "mistake"):
        return correction_block(page, b, pid)
    if kind in ("equation", "math", "formula"):
        return equation_block(page, b, pid)
    if kind in ("keybox", "key", "box", "highlight"):
        return keybox_block(page, b, pid)
    if kind in ("divider", "space"):
        page.take(40)
        return None
    if kind in ("diagram", "figure", "drawing"):
        return diagram_block(page, b, pid)
    if kind in FIGURES:
        return figure_block(page, b, pid, kind)
    return text_block(page, b, pid)          # unknown type: plain text, like their client


def compile_lesson(lesson, y_start=110):
    """{title, language, steps[]} -> (beats, next_y).

    A beat keeps the step's spoken line and carries the marks drawn while it plays,
    so the voice, the pacing and the pen all keep working exactly as before.
    """
    steps = lesson.get("steps") if isinstance(lesson, dict) else lesson
    # the equation the lesson teaches, so a plot can be computed from it
    eq = ""
    for st in steps or []:
        if not isinstance(st, dict):
            continue
        for b in (st.get("draw") or st.get("blocks") or st.get("visuals") or []):
            if isinstance(b, dict) and _kind(b) in ("equation", "math", "formula"):
                eq = eq or str(b.get("text") or b.get("tex") or b.get("latex") or "")
    page = Page(y_start)
    beats = []
    for si, st in enumerate(steps or []):
        if not isinstance(st, dict):
            continue
        say = str(st.get("say") or st.get("narration") or st.get("speech") or "").strip()
        draw = st.get("draw") or st.get("blocks") or st.get("visuals") or []
        if isinstance(draw, dict):
            draw = [draw]
        items = []
        for bi, b in enumerate(draw):
            if isinstance(b, dict):
                b.setdefault("_eq", eq)
            got = compile_block(page, b, "i%d_%d" % (si, bi))
            if got:
                items.extend(got)
        if not say and not items:
            continue
        beats.append({"say": say, "items": items, "boxes": []})
    return beats, page.y


def is_their_format(data):
    if isinstance(data, dict):
        return bool(data.get("steps"))
    return False
