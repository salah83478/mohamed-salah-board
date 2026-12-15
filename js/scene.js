/* Mohamed salah — lesson player.
   The stream (START/FRAME/ITEM/MOVE/SPEECH/LOOK/AUDIO/AUDIO_FAILED/DONE/ERROR) drives a
   canvas painted by the ported reference renderer (js/kn-render.js), so the camera,
   grid, culling and ink behave exactly like theirs. */
(function () {
  const B = window.Board, KN = window.KN;
  const panel = document.getElementById('lesson');
  const qEl = document.getElementById('lesson-q');
  const statusEl = document.getElementById('lesson-status');
  const captionEl = document.getElementById('caption');
  const cv = document.getElementById('sceneCanvas');
  const ctx = cv.getContext('2d');

  const items = [];                 // {id, bounds, marks, started, done}
  const ink = { groups: [] };
  let camera = new KN.FollowCamera();      /* their follow camera, kn-render.js */
  let focusItem = null, following = false, holdUntil = 0, lastT = 0;
  let sid = null, running = null, audio = null, audioQ = [], speaking = false, audioUnlocked = false, raf = 0, lessonTick = 0;

  /* ---------------- text helpers ---------------- */
  const HAND = '19px "Lawha Hand", "Lawha Rounded", Tahoma, sans-serif';
  function wrap(text, maxW) {
    const out = [];
    for (const para of String(text).split('\n')) {
      let line = '';
      for (const ch of para) {
        const t = line + ch;
        if (ctx.measureText(t).width > maxW && line) { out.push(line); line = ch; }
        else line = t;
      }
      out.push(line);
    }
    return out;
  }

  function paintDuration(it) {
    const tm = it.marks.find(m => m.kind === 'TEXT');
    const n = (tm && tm.characters) || 24;
    return Math.max(300, Math.min(700, 220 + 1.1 * n));
  }


  /* ---------------- shapes: their marks carry SVG path data ----------------
     A mark is TEXT, STROKE or FILL, and both STROKE and FILL carry `path`. There is no
     ellipse or arrow type in their model: a circle is a path, an arrow is a stroked
     path plus a small filled triangle. This turns path data into points so the pen can
     draw it progressively instead of flashing a finished shape. */
  function pathToPolylines(d) {
    const toks = String(d || '').match(/[MmLlHhVvCcSsQqTtAaZz]|-?\d*\.?\d+(?:e[-+]?\d+)?/g) || [];
    const out = [];
    let i = 0, cx = 0, cy = 0, sx = 0, sy = 0, px = 0, py = 0, cmd = '';
    let cur = null;
    const num = () => parseFloat(toks[i++]);
    const push = (x, y) => { if (cur) cur.pts.push([x, y]); cx = x; cy = y; };
    const start = (x, y) => { cur = { pts: [[x, y]] }; out.push(cur); cx = sx = x; cy = sy = y; };
    const cubic = (x1, y1, x2, y2, x, y) => {
      const x0 = cx, y0 = cy;
      for (let k = 1; k <= 14; k++) {
        const t = k / 14, m = 1 - t;
        cur.pts.push([m*m*m*x0 + 3*m*m*t*x1 + 3*m*t*t*x2 + t*t*t*x,
                      m*m*m*y0 + 3*m*m*t*y1 + 3*m*t*t*y2 + t*t*t*y]);
      }
      px = x2; py = y2; cx = x; cy = y;
    };
    const quad = (x1, y1, x, y) => {
      const x0 = cx, y0 = cy;
      for (let k = 1; k <= 12; k++) {
        const t = k / 12, m = 1 - t;
        cur.pts.push([m*m*x0 + 2*m*t*x1 + t*t*x, m*m*y0 + 2*m*t*y1 + t*t*y]);
      }
      px = x1; py = y1; cx = x; cy = y;
    };
    const arc = (rx, ry, rot, large, sweep, x, y) => {
      /* one arc as cubics: the standard endpoint-to-centre conversion */
      const x0 = cx, y0 = cy;
      const phi = rot * Math.PI / 180, cs = Math.cos(phi), sn = Math.sin(phi);
      const dx2 = (x0 - x) / 2, dy2 = (y0 - y) / 2;
      const x1 = cs * dx2 + sn * dy2, y1 = -sn * dx2 + cs * dy2;
      rx = Math.abs(rx); ry = Math.abs(ry);
      if (!rx || !ry) { push(x, y); return; }
      const lam = (x1*x1)/(rx*rx) + (y1*y1)/(ry*ry);
      if (lam > 1) { rx *= Math.sqrt(lam); ry *= Math.sqrt(lam); }
      let sign = (large === sweep) ? -1 : 1;
      const num2 = rx*rx*ry*ry - rx*rx*y1*y1 - ry*ry*x1*x1;
      const den = rx*rx*y1*y1 + ry*ry*x1*x1;
      const co = sign * Math.sqrt(Math.max(0, num2 / (den || 1)));
      const cxp = co * rx * y1 / ry, cyp = -co * ry * x1 / rx;
      const ccx = cs * cxp - sn * cyp + (x0 + x) / 2;
      const ccy = sn * cxp + cs * cyp + (y0 + y) / 2;
      const ang = (ux, uy, vx, vy) => {
        const d = (ux*vx + uy*vy) / (Math.hypot(ux, uy) * Math.hypot(vx, vy) || 1);
        const a = Math.acos(Math.max(-1, Math.min(1, d)));
        return (ux*vy - uy*vx < 0) ? -a : a;
      };
      const t1 = ang(1, 0, (x1 - cxp) / rx, (y1 - cyp) / ry);
      let dt = ang((x1 - cxp) / rx, (y1 - cyp) / ry, (-x1 - cxp) / rx, (-y1 - cyp) / ry);
      if (!sweep && dt > 0) dt -= 2 * Math.PI;
      if (sweep && dt < 0) dt += 2 * Math.PI;
      const steps = Math.max(6, Math.round(Math.abs(dt) / (Math.PI / 8)));
      for (let k = 1; k <= steps; k++) {
        const th = t1 + dt * k / steps;
        const ex = ccx + cs * rx * Math.cos(th) - sn * ry * Math.sin(th);
        const ey = ccy + sn * rx * Math.cos(th) + cs * ry * Math.sin(th);
        cur.pts.push([ex, ey]);
      }
      cx = x; cy = y;
    };
    while (i < toks.length) {
      if (/[A-Za-z]/.test(toks[i])) { cmd = toks[i++]; }
      else if (!cmd) { i++; continue; }
      const rel = cmd === cmd.toLowerCase();
      const C = cmd.toUpperCase();
      const ox = rel ? cx : 0, oy = rel ? cy : 0;
      if (C === 'M') { start(num() + ox, num() + oy); cmd = rel ? 'l' : 'L'; }
      else if (C === 'L') { push(num() + ox, num() + oy); }
      else if (C === 'H') { push(num() + ox, cy); }
      else if (C === 'V') { push(cx, num() + oy); }
      else if (C === 'C') {
        const a1 = num() + ox, b1 = num() + oy, a2 = num() + ox, b2 = num() + oy, a3 = num() + ox, b3 = num() + oy;
        cubic(a1, b1, a2, b2, a3, b3);
      } else if (C === 'S') {
        const a2 = num() + ox, b2 = num() + oy, a3 = num() + ox, b3 = num() + oy;
        cubic(2*cx - px, 2*cy - py, a2, b2, a3, b3);
      } else if (C === 'Q') {
        const a1 = num() + ox, b1 = num() + oy, a2 = num() + ox, b2 = num() + oy;
        quad(a1, b1, a2, b2);
      } else if (C === 'T') {
        const a2 = num() + ox, b2 = num() + oy;
        quad(2*cx - px, 2*cy - py, a2, b2);
      } else if (C === 'A') {
        const rx = num(), ry = num(), rot = num(), la = num(), sw = num();
        const a3 = num() + ox, b3 = num() + oy;
        arc(rx, ry, rot, la, sw, a3, b3);
      } else if (C === 'Z') {
        if (cur && cur.pts.length) { cur.pts.push([sx, sy]); cur.closed = true; }
        cx = sx; cy = sy;
      } else { i++; }
    }
    return out.filter(p => p.pts.length > 1);
  }

  function drawShapes(it, t, p) {
    const shapes = (it.marks || []).filter(function (m) {
      return m.diagram && (m.kind === 'STROKE' || m.kind === 'FILL') && m.path;
    });
    if (!shapes.length) return;
    ctx.save();
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    for (const m of shapes) {
      const polys = pathToPolylines(m.path);
      if (!polys.length) continue;
      let total = 0;
      for (const poly of polys) {
        for (let k = 1; k < poly.pts.length; k++) {
          total += Math.hypot(poly.pts[k][0] - poly.pts[k-1][0], poly.pts[k][1] - poly.pts[k-1][1]);
        }
      }
      const want = total * p;
      if (m.kind === 'FILL') {
        if (p < 0.995) {                      /* a fill lands when its outline is drawn */
          ctx.strokeStyle = m.color || '#1d2230';
          ctx.lineWidth = Math.max(1, (m.width || 2) * 0.9);
          ctx.globalAlpha = 0.55;
        } else {
          ctx.globalAlpha = m.opacity == null ? 1 : m.opacity;
          ctx.fillStyle = m.color || '#1d2230';
          ctx.beginPath();
          for (const poly of polys) {
            poly.pts.forEach(function (pt, k) { k ? ctx.lineTo(pt[0], pt[1]) : ctx.moveTo(pt[0], pt[1]); });
            if (poly.closed) ctx.closePath();
          }
          ctx.fill();
          continue;
        }
      } else {
        ctx.strokeStyle = m.color || '#1d2230';
        ctx.lineWidth = Math.max(1, m.width || 3);
        ctx.globalAlpha = 1;
      }
      /* progressive: the pen walks the path */
      let walked = 0;
      ctx.beginPath();
      for (const poly of polys) {
        if (walked >= want) break;
        const pts = poly.pts;
        ctx.moveTo(pts[0][0], pts[0][1]);
        for (let k = 1; k < pts.length; k++) {
          const seg = Math.hypot(pts[k][0] - pts[k-1][0], pts[k][1] - pts[k-1][1]);
          if (walked + seg <= want) { ctx.lineTo(pts[k][0], pts[k][1]); walked += seg; }
          else {
            const f = seg ? (want - walked) / seg : 0;
            ctx.lineTo(pts[k-1][0] + (pts[k][0] - pts[k-1][0]) * f,
                       pts[k-1][1] + (pts[k][1] - pts[k-1][1]) * f);
            walked = want;
            break;
          }
        }
      }
      ctx.stroke();
    }
    ctx.restore();
  }

  function paintItem(it, t) {
    const b = it.bounds;
    const fill = it.marks.find(m => m.kind === 'FILL');
    const text = it.marks.find(m => m.kind === 'TEXT');
    const strokes = it.marks.filter(m => m.kind === 'STROKE');
    const p = it.started ? Math.min(1, (t - it.started) / paintDuration(it)) : 0;

    /* their own vocabulary: STROKE and FILL carry SVG path data, drawn like a pen */
    drawShapes(it, t, p);
    if (!text) return;
    if (fill && fill.color) {
      ctx.save();
      ctx.globalAlpha = 0.35 + 0.65 * p;
      ctx.fillStyle = fill.color;
      ctx.beginPath();
      ctx.roundRect ? ctx.roundRect(b[0], b[1], b[2], b[3], 14)
                    : ctx.rect(b[0], b[1], b[2], b[3]);
      ctx.fill();
      ctx.restore();
    }

    const run = (text.runs || [])[0] || { size: 19 };
    ctx.save();
    /* the mark carries direction:rtl, so the canvas must lay the paragraph out the
       same way the rest of the app does, or a line that starts with a number or a
       latin letter gets an ltr base and its words come out mirrored */
    ctx.direction = (text.direction === 'ltr') ? 'ltr' : 'rtl';
    ctx.font = (run.size || 19) + 'px "Lawha Hand", "Lawha Rounded", Tahoma, sans-serif';
    ctx.fillStyle = text.color || '#141a26';
    ctx.textAlign = 'right';
    ctx.textBaseline = 'top';
    const pad = Math.max(12, Math.round(b[2] * 0.05));
    const maxW = (run.width || b[2] - 2 * pad);
    const full = (text.runs || []).map(r => r.text).join('\n');
    /* the line breaks come from the whole string and never from the partial one:
       re-wrapping mid-reveal moved the words of a long box between frames */
    const lines = it._lines || (it._lines = wrap(full, maxW));
    const lineH = (run.size || 19) * 1.55;
    const size = run.size || 19;
    const xRight = b[0] + b[2] - pad;
    const xLeft = xRight - maxW;

    /* the bands are measured off the font's own metrics, not off the box and not
       off a guess: the highlight sits across the x-height, behind the glyphs, and
       the underline goes under the deepest descender, never through the ink */
    const hasHighlight = (text.rules || []).some(function (r) { return r.width > 6; });
    const hasRule = (text.rules || []).length > 0;
    /* the deepest descender in these lines, measured from the glyphs themselves:
       the rule goes under it, never through it */
    let desc = size * 0.30;
    for (const line of lines) {
      const lm = ctx.measureText(line);
      if (lm.actualBoundingBoxDescent > desc) desc = lm.actualBoundingBoxDescent;
    }
    const y0 = b[1] + pad;
    const yLast = y0 + (lines.length - 1) * lineH;
    /* a highlighter, not a bar over the letters: top just under the ascender,
       height about one em, so tall letters and their marks poke out */
    const bandTop = y0 + size * 0.15;
    const bandH = (lines.length - 1) * lineH + size * 0.95;
    const inkBottom = yLast + desc;
    if (hasHighlight) {
      const w = (xRight - xLeft + 2 * pad * 0.4) * p;
      ctx.save();
      ctx.globalCompositeOperation = 'multiply';
      ctx.fillStyle = 'rgba(242,183,5,.32)';
      ctx.fillRect(xRight + pad * 0.4 - w, bandTop, w, bandH);
      ctx.restore();
    }
    let y = y0;
    let left = Math.round(full.replace(/\n/g, '').length * p);
    for (const line of lines) {
      if (left <= 0) break;
      const part = left >= line.length ? line : line.slice(0, left);
      left -= line.length;
      if (part) ctx.fillText(part, xRight, y);
      y += lineH;
    }
    if (hasRule) {
      const w = (xRight - xLeft + 2 * pad * 0.4) * p;
      ctx.fillStyle = 'rgba(60,67,86,.9)';
      ctx.fillRect(xRight + pad * 0.4 - w, inkBottom + Math.max(4, size * 0.12), w, Math.max(2, size * 0.09));
    }
    ctx.restore();
  }

  function draw(now) {
    raf = 0;
    const vp = { width: cv.clientWidth, height: cv.clientHeight };
    const dt = lastT ? Math.min(120, Math.max(1, now - lastT)) : 16;
    lastT = now;
    if (!camera.isReady) {
      camera.zoom = Math.min(vp.width / (600 + 36), 1);
      camera.center = { x: 0, y: 0 };
    }
    let moved = false;
    if (focusItem && following && now >= holdUntil) {
      moved = camera.follow({
        focus: focusRect(focusItem), frame: frameRect(focusItem), viewport: vp,
        visibleTop: visible().top, visibleBottom: visible().bottom, deltaMs: dt
      });
    }
    ctx.setTransform(dpr(), 0, 0, dpr(), 0, 0);
    const vtop = visible().top, vbot = visible().bottom;
    ctx.save();
    ctx.beginPath();
    ctx.rect(0, vtop, vp.width, Math.max(1, vbot - vtop));   /* nothing is painted under the top bar */
    ctx.clip();
    try {
      /* arrows belong under the boxes, not across their text */
      const ordered = items.slice().sort(function (a, b) {
        const A = a.marks.some(function (m) { return m.kind === 'STROKE'; }) ? 0 : 1;
        const B = b.marks.some(function (m) { return m.kind === 'STROKE'; }) ? 0 : 1;
        return A - B;
      });
      KN.render({ ctx: ctx, scene: { items: ordered, ink: ink }, camera: camera, viewport: vp, pen: null, penLabel: '' });
    } catch (e) { console.warn('render', e); }
    ctx.restore();
    /* the top bar and the caption float over the board: fade whatever scrolls under them */
    const vt = vtop, vb = vbot;
    /* opaque up to the clip line, then a short fade, so a clipped line never shows a hard cut */
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, vp.width, Math.max(0, vt));
    const gTop = ctx.createLinearGradient(0, vt, 0, vt + 70);
    gTop.addColorStop(0, 'rgba(255,255,255,1)');
    gTop.addColorStop(1, 'rgba(255,255,255,0)');
    ctx.fillStyle = gTop;
    ctx.fillRect(0, vt, vp.width, 70);
    const gBot = ctx.createLinearGradient(0, vp.height, 0, vb - 20);
    gBot.addColorStop(0, 'rgba(255,255,255,1)');
    gBot.addColorStop(1, 'rgba(255,255,255,0)');
    ctx.fillStyle = gBot;
    ctx.fillRect(0, vb - 20, vp.width, vp.height - vb + 20);
    const animating = items.some(it => it.started && now - it.started < paintDuration(it) + 120);
    if (animating || moved) request();
  }

  function request() { if (!raf) raf = requestAnimationFrame(draw); }
  function dpr() { return window.devicePixelRatio || 1; }

  /* ---------------- camera: their follow(), driven by the item being written ----------------
     `frame` is the 600-wide band around that item (their follow zoom assumes a 600-wide
     frame) whose top/bottom are the board written so far; `focus` is that item's text.
     With those, their max(h, c) keeps the board top under the top bar until the writing
     reaches 62% of the visible band, then scrolls with it, like their app. */
  function frameRect(it) {
    const b = it.bounds, cx = b[0] + b[2] / 2;
    let top = b[1], bottom = b[1] + b[3];
    items.forEach(function (o) {
      if (!o.marks.some(function (m) { return m.kind === 'TEXT'; })) return;
      if (o.bounds[1] < top) top = o.bounds[1];
      const e = o.bounds[1] + o.bounds[3];
      if (e > bottom) bottom = e;
    });
    return { left: cx - 300, top: top, width: 600, height: Math.max(1, bottom - top) };
  }
  function focusRect(it) {
    const b = it.bounds, pad = Math.max(12, Math.round(b[2] * 0.05));
    return { top: b[1] + pad, height: Math.max(8, b[3] - 2 * pad) };
  }
  function visible() {
    const phone = cv.clientWidth < 640;
    /* the whole-lesson bar floats under the top bar: the board starts below it,
       so nothing is painted under the bar either */
    const bar = document.getElementById('lesson-bar');
    /* the band is measured off the bar itself, not guessed: the lesson bar carries
       two buttons and is taller than the top bar, and a box behind it is unreadable */
    let barH = 0;
    if (bar && !bar.classList.contains('hidden')) {
      const r = bar.getBoundingClientRect();
      barH = Math.max(0, Math.round(r.bottom));
    }
    const base = phone ? 72 : 84;
    return { top: Math.max(base, barH + 10), bottom: cv.clientHeight - (phone ? 190 : 150) };
  }

  /* ---------------- voice ---------------- */
  function say(text) {
    captionEl.textContent = text || '';
    captionEl.classList.toggle('hidden', !text);
  }
  function pickArabicVoice() {
    const vs = window.speechSynthesis ? window.speechSynthesis.getVoices() : [];
    return vs.find(v => /ar[-_]EG/i.test(v.lang)) || vs.find(v => /^ar/i.test(v.lang)) || null;
  }
  function speakLocal(text) {
    if (!window.speechSynthesis || !text) return;
    const u = new SpeechSynthesisUtterance(text);
    const v = pickArabicVoice();
    if (v) u.voice = v;
    u.lang = (v && v.lang) || 'ar-EG';
    u.rate = 0.98;
    window.speechSynthesis.speak(u);
  }
  /* iOS Safari only lets an audio element start inside a user gesture. The lesson is
     started by a tap, but the track arrives seconds later, so the element is unlocked
     on that tap with a silent byte and kept for the whole session. */
  const SILENT_WAV = 'data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEAgD4AAAB9AAACABAAZGF0YQAAAAA=';
  function ensureAudio() {
    if (!audio) { audio = new Audio(); audio.preload = 'auto'; }
    return audio;
  }
  function unlockAudio() {
    const a = ensureAudio();
    if (audioUnlocked) return;
    try {
      a.src = SILENT_WAV;
      const pr = a.play();
      if (pr && pr.then) pr.then(function () { audioUnlocked = true; }).catch(function () {});
      else audioUnlocked = true;
    } catch (e) {}
  }
  function tapPlayEl() {
    let el = document.getElementById('tap-play');
    if (el) return el;
    el = document.createElement('button');
    el.id = 'tap-play';
    el.type = 'button';
    el.textContent = 'دوس للتشغيل';
    el.addEventListener('click', function (e) {
      e.preventDefault();
      e.stopPropagation();
      unlockAudio();
      const a = ensureAudio();
      const url = audioQ[0];
      if (url) { a.src = url; }
      const pr = a.play();
      if (pr && pr.then) {
        pr.then(function () { audioUnlocked = true; el.classList.add('hidden'); })
          .catch(function () { el.classList.remove('hidden'); });
      } else { el.classList.add('hidden'); }
    });
    document.body.appendChild(el);
    return el;
  }
  function showTapPlay(why) {
    /* a blocked track is shown, never skipped: silence with no control is a freeze */
    const el = tapPlayEl();
    el.classList.remove('hidden');
    if (why) el.textContent = 'دوس للتشغيل (' + why + ')';
  }
  function playAudio(url) {
    if (!url) return;
    audioQ.push(url);
    if (!speaking) next();
  }
  function next() {
    const url = audioQ[0];
    if (!url) { speaking = false; return; }
    speaking = true;
    const a = ensureAudio();
    a.src = url;
    a.onended = function () { audioQ.shift(); next(); };
    a.onerror = function () { showTapPlay('الملف مش بيتقرأ'); };
    let pr;
    try { pr = a.play(); } catch (e) { showTapPlay('محتاج دوسة'); return; }
    if (pr && pr.catch) {
      pr.then(function () {
        audioUnlocked = true;
        const el = document.getElementById('tap-play');
        if (el) el.classList.add('hidden');
      }).catch(function (err) {
        const name = (err && err.name) || '';
        if (name === 'NotAllowedError') audioUnlocked = false;
        showTapPlay(name === 'NotAllowedError' ? 'محتاج دوسة' : '');
      });
    }
  }
  function stopAudio() {
    if (window.speechSynthesis) window.speechSynthesis.cancel();
    audioQ = []; speaking = false;
    if (audio) { audio.pause(); audio.src = ''; }
    const tp = document.getElementById('tap-play');
    if (tp) tp.classList.add('hidden');
    captionEl.classList.add('hidden');
  }

  /* ---------------- stream ---------------- */
  function setStatus(t, cls) {
    statusEl.textContent = t;
    statusEl.className = 'lesson-status' + (cls ? ' ' + cls : '');
    /* during a lesson the panel is closed, so a stop has to show on the board */
    const errEl = document.getElementById('lesson-err');
    if (errEl) {
      if (cls === 'bad') {
        const bar = document.getElementById('lesson-bar');
        if (bar) {
          bar.classList.remove('hidden');
          const part = document.getElementById('lesson-part');
          if (part && !part.textContent) part.textContent = 'مشكلة';
        }
        errEl.textContent = t;
        errEl.classList.remove('hidden');
      }
      else if (cls === 'ok') { errEl.classList.add('hidden'); }
    }
  }

  async function ensureSession(question) {
    if (sid) return sid;
    const r = await fetch('/whiteboard-sessions', {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ title: question.slice(0, 60), question: question })
    });
    if (!r.ok) throw new Error('تعذر إنشاء جلسة');
    sid = (await r.json()).uuid;
    return sid;
  }

  function handle(ev) {
    switch (ev.event) {
      case 'START':
        deviceVoice = ev.voice === 'device';
        break;
      case 'ITEM': {
        const it = { id: ev.item.id, bounds: ev.item.bounds, marks: ev.item.marks,
                     started: performance.now() };
        it.paint = function () { paintItem(it, performance.now()); };   /* their renderer calls paint(ctx) */
        /* a drawing is an item too: STROKE and FILL marks carry path data, and a
           diagram has no TEXT of its own */
        const hasText = it.marks.some(function (m) { return m.kind === 'TEXT'; });
        const hasShape = it.marks.some(function (m) {
          return m.diagram && (m.kind === 'STROKE' || m.kind === 'FILL') && m.path; });
        if (!hasText && !hasShape) break;
        items.push(it);
        if (hasText) { focusItem = it; following = true; }
        request();
        break;
      }
      case 'MOVE':
        (ev.moves || []).forEach(function (m) {
          const it = items.find(x => x.id === m.id);
          if (it) { it.bounds = [it.bounds[0] + m.by[0], it.bounds[1] + m.by[1], it.bounds[2], it.bounds[3]]; }
        });
        request();
        break;
      case 'SPEECH':
        say(ev.text);
        if (deviceVoice && ev.text) speakLocal(ev.text);
        break;
      case 'AUDIO': playAudio(ev.audioUrl); break;
      /* one voice for the whole lesson: if a line has no audio we keep the caption
         and say nothing, rather than switching the student to another voice */
      case 'AUDIO_FAILED': break;
      case 'LOOK': break;   /* their camera follows the item itself; LOOK is no longer needed */
      case 'DONE': following = false; setStatus('خلص الدرس · ' + (ev.backend || ''), 'ok'); request(); break;
      case 'ERROR': setStatus(ev.message || 'حصلت مشكلة', 'bad'); break;
    }
  }

  function parseLines(buf, flush, ctrl) {
    const live = function () { return !ctrl || ctrl === running; };
    let i, out = buf;
    while ((i = out.indexOf('\n')) >= 0) {
      const line = out.slice(0, i).trim();
      out = out.slice(i + 1);
      if (!line || !live()) continue;
      try { handle(JSON.parse(line)); } catch (e) { console.warn('bad line', line); }
    }
    if (flush && out.trim() && live()) {
      try { handle(JSON.parse(out.trim())); } catch (e) {}
      out = '';
    }
    return out;
  }

  function newController() {
    if (typeof AbortController === 'function') return new AbortController();
    return { signal: undefined, abort: function () {} };
  }

  function clearStarterBoard() {
    const nodes = B.state.nodes || [];
    const onlyStarter = nodes.length > 0 && nodes.every(function (n) { return n._starter; });
    if (onlyStarter) {
      B.state = { nodes: [], arrows: [], strokes: [] };
      B.sel = null; B.render(); B.history.push();
    }
  }

  function resetScene() {
    items.length = 0;
    ink.groups = [];
    camera = new KN.FollowCamera();
    focusItem = null; following = true; holdUntil = 0; lastT = 0;
    cv.width = cv.clientWidth * (window.devicePixelRatio || 1);
    cv.height = cv.clientHeight * (window.devicePixelRatio || 1);
    ctx.setTransform(window.devicePixelRatio || 1, 0, 0, window.devicePixelRatio || 1, 0, 0);
    request();
  }

  async function run(question, demo) {
    const ctrl = newController();
    const prev = running;
    running = ctrl;
    if (prev && prev !== ctrl) { try { prev.abort(); } catch (e) {} }
    stopAudio();
    clearStarterBoard();
    cv.classList.remove('hidden');
    cv.style.pointerEvents = 'auto';
    resetScene();
    setStatus('بجهز الدرس…');
    try {
      const id = await ensureSession(question || 'درس');
      const res = await fetch('/whiteboard-sessions/' + id + '/turns', {
        method: 'POST', headers: { 'content-type': 'application/json' },
        signal: ctrl.signal,
        body: JSON.stringify({ question: question, demo: !!demo, supportsLazyAudio: true,
                               previousTurnPlayedLineCount: 0 })
      });
      if (!res.ok) throw new Error('السيرفر مردّش');
      setStatus('بيكتب ويشرح…');
      if (res.body && res.body.getReader) {
        const reader = res.body.getReader(), dec = new TextDecoder();
        let buf = '';
        for (;;) {
          const step = await reader.read();
          if (step.done) break;
          buf += dec.decode(step.value, { stream: true });
          buf = parseLines(buf, false, ctrl);
        }
        parseLines(buf, true, ctrl);
      } else {
        parseLines(await res.text(), true, ctrl);
      }
    } catch (e) {
      if (e && e.name !== 'AbortError') setStatus('وقف: ' + (e.message || e), 'bad');
    } finally {
      if (running === ctrl) running = null;
    }
  }

  /* ---------------- a whole lesson: ordered segments on one board ---------------- */
  const barEl = document.getElementById('lesson-bar');
  const partEl = document.getElementById('lesson-part');
  const partTitleEl = document.getElementById('lesson-part-title');
  const pauseBtn = document.getElementById('lesson-pause');
  const backBtn = document.getElementById('lesson-back');
  let segments = [], segNow = -1, paused = false, pauseAudio = false;
  let deviceVoice = false;   /* one voice for the whole lesson: the device's, when the host has none */
  let audioMap = {}, speechNow = -1, lastFail = '';
  let coverItem = null;   /* the topic, painted the moment he taps */

  function arNum(n) {
    return String(n).replace(/[0-9]/g, function (d) { return '٠١٢٣٤٥٦٧٨٩'[+d]; });
  }
  function showPart(i, n, title) {
    barEl.classList.remove('hidden');
    partEl.textContent = n ? ('الجزء ' + arNum(i) + ' من ' + arNum(n)) : ('الجزء ' + arNum(i));
    partTitleEl.textContent = title || '';
    backBtn.disabled = i <= 1;
  }
  function hideBar() { barEl.classList.add('hidden'); }
  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  /* the voice, in lesson order, whenever each line lands */
  const lineBuf = {};
  let lineNext = 0, lineAt = 0;
  function bufferLine(k, url) {
    if (!url) return;
    lineBuf[k] = url;
    lineAt = performance.now();
    flushLines();
  }
  function flushLines() {
    while (lineBuf[lineNext]) {
      const u = lineBuf[lineNext];
      delete lineBuf[lineNext];
      lineNext += 1;
      playAudio(u);
    }
  }
  /* a line that never arrives must not silence the rest of the lesson */
  setInterval(function () {
    if (performance.now() - lineAt < 12000) return;
    const keys = Object.keys(lineBuf).map(Number).sort(function (a, b) { return a - b; });
    if (keys.length && keys[0] > lineNext) { lineNext = keys[0]; lineAt = performance.now(); flushLines(); }
  }, 3000);

  /* the tap paints the topic at once: a board is never blank while a model thinks.
     The first real box replaces it, so nothing is drawn twice. */
  function paintCover(text) {
    const t = String(text || '').trim();
    if (!t) return;
    const x = 72, y = 110, w = 594, h = 30 * 2 + 50;
    const it = {
      id: 'cover', bounds: [x, y, w, h], started: performance.now(),
      marks: [
        { kind: 'FILL', color: '#dbe9ff', opacity: 1,
          path: 'M' + x + ' ' + y + 'h' + w + 'v' + h + 'h-' + w + 'z' },
        { kind: 'TEXT', color: '#141a26', direction: 'rtl', characters: t.length,
          hasHalo: true, hand: true,
          runs: [{ text: t, at: [x + 30, y + 30], width: w - 60, size: 32, font: 'hand' }],
          rules: [{ from: [x + 30, y + h - 28], to: [x + w - 30, y + h - 28], width: 3, at: 0 }] }
      ]
    };
    it.paint = function () { paintItem(it, performance.now()); };
    coverItem = it;
    items.push(it);
    focusItem = it; following = true;
    request();
  }
  function dropCover() {
    if (!coverItem) return;
    const k = items.indexOf(coverItem);
    if (k >= 0) items.splice(k, 1);
    coverItem = null;
  }

  async function runLesson(question, meta) {
    unlockAudio();          /* still inside the tap that started the lesson */
    /* the board is repainted on its own clock while a lesson runs: an item must never
       sit invisible until the stream ends */
    if (lessonTick) clearInterval(lessonTick);
    lessonTick = setInterval(function () { request(); }, 120);
    const ctrl = newController();
    const prev = running;
    running = ctrl;
    if (prev && prev !== ctrl) { try { prev.abort(); } catch (e) {} }
    stopAudio();
    clearStarterBoard();
    cv.classList.remove('hidden');
    cv.style.pointerEvents = 'auto';
    resetScene();
    for (const k in lineBuf) delete lineBuf[k];
    lineNext = 0; lineAt = performance.now();
    coverItem = null;
    segments = []; segNow = -1; paused = false; audioMap = {}; speechNow = -1; lastFail = '';
    deviceVoice = false;
    /* from the tap on, something is on screen: never a screen that did nothing */
    barEl.classList.remove('hidden');
    partEl.textContent = 'جاري التحضير…';
    partTitleEl.textContent = question || '';
    backBtn.disabled = true;
    const err0 = document.getElementById('lesson-err');
    if (err0) err0.classList.add('hidden');
    setStatus('بحضر خطة الدرس…');
    paintCover(question);
    try {
      const id = await ensureSession(question || 'درس');
      const res = await fetch('/whiteboard-sessions/' + id + '/lessons', {
        method: 'POST', headers: { 'content-type': 'application/json' },
        signal: ctrl.signal,
        body: JSON.stringify({ question: question, subject: (meta && meta.subject) || '',
                               track: (meta && meta.track) || '' })
      });
      if (!res.ok) throw new Error('السيرفر مردش');
      setStatus('بيخطط ويشرح…');
      const reader = res.body.getReader(), dec = new TextDecoder();
      let buf = '';
      for (;;) {
        while (paused) { await sleep(120); if (ctrl !== running) break; }
        const step = await reader.read();
        if (step.done) break;
        buf += dec.decode(step.value, { stream: true });
        buf = parseLesson(buf, false, ctrl);
      }
      parseLesson(buf, true, ctrl);
      if (!segments.length && !lastFail) {
        setStatus('السيرفر مقفلش الدرس ولا بعت خطة. جرّب تاني.', 'bad');
      }
    } catch (e) {
      if (e && e.name !== 'AbortError') setStatus('وقف: ' + (e.message || e), 'bad');
    } finally {
      if (running === ctrl) running = null;
    }
  }

  function parseLesson(buf, flush, ctrl) {
    const live = function () { return !ctrl || ctrl === running; };
    let i, out = buf;
    while ((i = out.indexOf('\n')) >= 0) {
      const line = out.slice(0, i).trim();
      out = out.slice(i + 1);
      if (!line || !live()) continue;
      try { handleLesson(JSON.parse(line)); } catch (e) { console.warn('bad line', line); }
    }
    if (flush && out.trim() && live()) {
      try { handleLesson(JSON.parse(out.trim())); } catch (e) {}
      out = '';
    }
    return out;
  }

  function handleLesson(ev) {
    switch (ev.event) {
      case 'START':
        deviceVoice = ev.voice === 'device';
        break;
      case 'PLAN':
        segments = (ev.segments || []).map(function (g) {
          return { i: g.i, title: g.title, says: [], audio: [] };
        });
        if (segments.length) showPart(1, segments.length, segments[0].title);
        break;
      case 'SEGMENT_START':
        segNow = ev.i - 1;
        audioMap = {};   /* a line belongs to its own part: never let one fire in another */
        if (!segments[segNow]) segments[segNow] = { i: ev.i, title: ev.title, says: [], audio: [] };
        segments[segNow].title = ev.title;
        segments[segNow].says = []; segments[segNow].audio = [];
        showPart(ev.i, ev.n, ev.title);
        const errEl = document.getElementById('lesson-err');
        if (errEl) errEl.classList.add('hidden');
        setStatus('الجزء ' + arNum(ev.i) + ': ' + ev.title);
        break;
      case 'SEGMENT_END':
        break;
      case 'SEGMENT_FAILED':
        lastFail = 'وقفت عند الجزء ' + arNum(ev.i) + ' (' + (ev.title || '') + '): ' + (ev.message || '');
        setStatus(lastFail, 'bad');
        break;
      case 'SPEECH':
        if (segments[segNow] && ev.text) segments[segNow].says[ev.speechIndex] = ev.text;
        say(ev.text);
        speechNow = ev.speechIndex;
        if (audioMap[speechNow]) { playAudio(audioMap[speechNow]); delete audioMap[speechNow]; }
        else if (deviceVoice && ev.text) speakLocal(ev.text);
        break;
      case 'AUDIO':
        if (ev.whole) { playAudio(ev.audioUrl); break; }   /* one track for the whole lesson */
        if (segments[segNow] && ev.audioUrl) segments[segNow].audio[ev.speechIndex] = ev.audioUrl;
        /* a line arrives when the voice is ready, which is not always on its own beat.
           The lines are buffered and spoken in lesson order, so a slow line delays the
           voice but never scrambles it, and the pen never waits for it */
        audioMap[ev.speechIndex] = ev.audioUrl;
        bufferLine((ev.segmentIndex || 0) * 100 + (ev.speechIndex || 0), ev.audioUrl);
        break;
      case 'VOICE':
        deviceVoice = ev.voice === 'device';
        break;
      case 'ERROR':
        lastFail = 'الدرس وقف: ' + (ev.reason || 'سبب غير معروف');
        setStatus(lastFail, 'bad');
        break;
      case 'NOTE':
        setStatus(ev.text || '');
        break;
      case 'VOICE_FAILED':
        /* never switch to another voice: say it and keep drawing */
        lastFail = 'الصوت مش متاح دلوقتي، الشرح ماشي من غير صوت.';
        setStatus(lastFail, 'bad');
        break;
      case 'AUDIO_FAILED':
        break;
      case 'ITEM': {
        dropCover();
        if (items.some(function (x) { return x.id === ev.item.id; })) break;
        const it = { id: ev.item.id, bounds: ev.item.bounds, marks: ev.item.marks,
                     started: performance.now() };
        it.paint = function () { paintItem(it, performance.now()); };
        const hasText2 = it.marks.some(function (m) { return m.kind === 'TEXT'; });
        const hasShape2 = it.marks.some(function (m) {
          return m.diagram && (m.kind === 'STROKE' || m.kind === 'FILL') && m.path; });
        if (!hasText2 && !hasShape2) break;
        items.push(it);
        if (hasText2) { focusItem = it; following = true; }
        request();
        break;
      }
      case 'DONE':
        following = false;
        if (ev.stopped_at) setStatus(lastFail || ('الدرس وقف عند الجزء ' + arNum(ev.stopped_at) + ' من ' + arNum(ev.segments)), 'bad');
        else setStatus('خلص الدرس · ' + (ev.backend || ''), 'ok');
        request();
        break;
      case 'ERROR':
        setStatus(ev.message || 'حصلت مشكلة', 'bad');
        break;
    }
  }

  /* pause holds the stream where it is (nothing is drawn ahead of the voice) and
     stops the audio; resume picks up from the same line */
  function togglePause() {
    paused = !paused;
    pauseBtn.textContent = paused ? 'كمّل' : 'إيقاف مؤقت';
    if (audio) {
      if (paused) { pauseAudio = true; audio.pause(); }
      else if (pauseAudio) { pauseAudio = false; audio.play().catch(function () {}); }
    }
  }

  /* back re-speaks the segment before this one with the same voice, on the same board */
  function speakPrevious() {
    const k = segNow - 1;
    if (k < 0 || !segments[k]) return;
    const urls = (segments[k].audio || []).filter(Boolean);
    if (!urls.length) return;
    stopAudio();
    urls.forEach(function (u) { audioQ.push(u); });
    next();
    setStatus('بسمعك تاني: ' + (segments[k].title || ''));
    showPart(segments[k].i, segments.length, segments[k].title);
  }

  /* ---------------- the student can pan and pinch the lesson board ---------------- */
  (function gestures() {
    const pts = new Map();
    let drag = null, pinch = 0;
    function dist() {
      const v = Array.from(pts.values());
      return Math.hypot(v[0].x - v[1].x, v[0].y - v[1].y);
    }
    cv.addEventListener('pointerdown', function (e) {
      try { cv.setPointerCapture(e.pointerId); } catch (err) {}
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pts.size === 1) drag = { x: e.clientX, y: e.clientY };
      if (pts.size === 2) pinch = dist();
      holdUntil = performance.now() + 2500;
    });
    cv.addEventListener('pointermove', function (e) {
      if (!pts.has(e.pointerId)) return;
      const prev = pts.get(e.pointerId);
      pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
      const vp = { width: cv.clientWidth, height: cv.clientHeight };
      if (pts.size >= 2) {
        const d = dist();
        if (pinch > 0 && d > 0) {
          const v = Array.from(pts.values());
          camera.zoomAround({ x: (v[0].x + v[1].x) / 2, y: (v[0].y + v[1].y) / 2 }, vp, camera.zoom * (d / pinch));
          pinch = d; request();
        }
        return;
      }
      if (drag) {
        camera.pan({ x: e.clientX - prev.x, y: e.clientY - prev.y });
        drag = { x: e.clientX, y: e.clientY };
        holdUntil = performance.now() + 2500;
        request();
      }
    });
    function up(e) {
      pts.delete(e.pointerId);
      if (pts.size < 2) pinch = 0;
      if (!pts.size) drag = null;
    }
    cv.addEventListener('pointerup', up);
    cv.addEventListener('pointercancel', up);
    cv.addEventListener('wheel', function (e) {
      e.preventDefault();
      const vp = { width: cv.clientWidth, height: cv.clientHeight };
      camera.zoomAround({ x: e.clientX, y: e.clientY }, vp, camera.zoom * (e.deltaY < 0 ? 1.08 : 1 / 1.08));
      holdUntil = performance.now() + 2500;
      request();
    }, { passive: false });
  })();

  /* ---------------- ui ---------------- */
  document.getElementById('btn-lesson').addEventListener('click', function (e) {
    e.stopPropagation();
    panel.classList.toggle('hidden');
    if (!panel.classList.contains('hidden')) setTimeout(function () { qEl.focus(); }, 30);
  });
  document.getElementById('lesson-go').addEventListener('click', function () {
    const q = (qEl.value || '').trim();
    if (!q) { qEl.focus(); return; }
    panel.classList.add('hidden');
    run(q, false);
  });
  document.getElementById('lesson-demo').addEventListener('click', function () {
    panel.classList.add('hidden');
    run('الخلية', true);
  });
  document.getElementById('lesson-full').addEventListener('click', function () {
    const q = (qEl.value || '').trim();
    if (!q) { qEl.focus(); return; }
    panel.classList.add('hidden');
    runLesson(q, {});
  });
  pauseBtn.addEventListener('click', togglePause);
  backBtn.addEventListener('click', speakPrevious);
  document.getElementById('lesson-stop').addEventListener('click', function () {
    if (running) { try { running.abort(); } catch (e) {} }
    stopAudio();
    setStatus('وقفت');
  });
  qEl.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); document.getElementById('lesson-go').click(); }
    e.stopPropagation();
  });
  window.addEventListener('resize', function () {
    if (cv.classList.contains('hidden')) return;
    cv.width = cv.clientWidth * (window.devicePixelRatio || 1);
    cv.height = cv.clientHeight * (window.devicePixelRatio || 1);
    ctx.setTransform(window.devicePixelRatio || 1, 0, 0, window.devicePixelRatio || 1, 0, 0);
    request();
  });

  fetch('/whiteboard-free-allowance').then(r => r.json()).then(function (a) {
    const b = a.backend || 'none';
    const label = b === 'none' ? 'مفيش مفتاح موديل' : b.split(':')[0];
    setStatus('الموديل: ' + label + ' · فاضل ' + a.remaining + ' شرح');
    if (b === 'none') document.getElementById('lesson-demo').classList.add('hint');
  }).catch(function () { setStatus('السيرفر مش شغال'); });

  if (document.fonts && document.fonts.ready) document.fonts.ready.then(request);
  B.lesson = { run: run, runLesson: runLesson, unlock: unlockAudio, items: items,
               camera: function () { return camera; },
               follow: function (v) { following = v; }, pan: function (d) { camera.pan(d); },
               segments: function () { return segments; } };
})();
