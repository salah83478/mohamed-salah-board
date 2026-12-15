/* لوحة — interactions, tools, toolbar */
(function () {
  const B = window.Board;
  const V = document.getElementById('viewport');
  const NODES = document.getElementById('nodes');
  const $ = function (id) { return document.getElementById(id); };

  let drag = null;          // active gesture
  let editing = null;       // node id being edited
  let space = false;
  const pointers = new Map();
  let pinch = null;

  /* ---------------- small ui helpers ---------------- */
  let toastT = null;
  function toast(msg) {
    const el = $('toast');
    el.textContent = msg;
    el.classList.remove('hidden');
    clearTimeout(toastT);
    toastT = setTimeout(function () { el.classList.add('hidden'); }, 1800);
  }

  function select(kind, id) { B.sel = { kind: kind, id: id }; B.render(); }
  function clearSel() { if (B.sel) { B.sel = null; B.render(); } }

  /* ---------------- the WhatsApp notice ---------------- */
  (function () {
    const bar = document.getElementById('wa-banner');
    if (!bar) return;
    let off = false;
    try { off = localStorage.getItem('waBannerDismissed') === '1'; } catch (e) {}
    if (off) { bar.classList.add('hidden'); return; }
    document.body.classList.add('has-wa-banner');
    const setH = function () {
      document.body.style.setProperty('--wa-h', bar.offsetHeight + 'px');
    };
    setH();
    window.addEventListener('resize', setH);
    const x = document.getElementById('wa-x');
    if (x) x.addEventListener('click', function () {
      bar.classList.add('hidden');
      document.body.classList.remove('has-wa-banner');
      try { localStorage.setItem('waBannerDismissed', '1'); } catch (e) {}
    });
  })();

  /* ---------------- a failure must be visible ---------------- */
  function showError(msg) {
    let el = document.getElementById('app-error');
    if (!el) {
      el = document.createElement('div');
      el.id = 'app-error';
      document.body.appendChild(el);
    }
    el.textContent = 'مشكلة: ' + String(msg || 'خطأ غير معروف').slice(0, 160);
    el.classList.add('show');
    clearTimeout(showError._t);
    showError._t = setTimeout(function () { el.classList.remove('show'); }, 12000);
  }
  window.addEventListener('error', function (e) {
    showError((e && e.message) || 'خطأ في الصفحة');
  });
  window.addEventListener('unhandledrejection', function (e) {
    showError((e && e.reason && (e.reason.message || e.reason)) || 'وعد فشل');
  });
  window.Board = window.Board || {};
  window.Board.showError = showError;

  /* ---------------- tool switching ---------------- */
  function setTool(t) {
    B.tool = t;
    document.querySelectorAll('#toolbar .tool').forEach(function (b) {
      b.classList.toggle('is-active', b.dataset.tool === t);
    });
    V.className = V.className.replace(/tool-\w+/g, '').trim();
    if (t !== 'select') V.classList.add('tool-' + t);
    /* the lesson canvas sits above the board on every device, so while a drawing
       tool is chosen it must let the finger through to the board underneath */
    const sc = document.getElementById('sceneCanvas');
    if (sc) sc.style.pointerEvents = (!sc.classList.contains('hidden') && (t === 'select' || t === 'hand')) ? 'auto' : 'none';
  }
  document.querySelectorAll('#toolbar .tool').forEach(function (b) {
    b.addEventListener('click', function () { setTool(b.dataset.tool); });
  });

  /* ---------------- toolbar: palette ---------------- */
  const pal = $('palette');
  const swatchDot = $('swatch-dot');

  function paintSwatch() { swatchDot.style.background = B.ink.color; }

  function buildPalette() {
    const host = $('palette-swatches');
    host.innerHTML = '';
    B.INK_COLORS.forEach(function (c) {
      const b = document.createElement('button');
      b.className = 'sw' + (c === B.ink.color ? ' on' : '');
      b.style.background = c;
      b.title = c;
      b.addEventListener('click', function () {
        B.ink.color = c; paintSwatch(); buildPalette(); pal.classList.add('hidden');
      });
      host.appendChild(b);
    });
    document.querySelectorAll('#palette-sizes button').forEach(function (b) {
      b.classList.toggle('on', Number(b.dataset.size) === B.ink.size);
      b.onclick = function () {
        B.ink.size = Number(b.dataset.size);
        buildPalette();
      };
    });
  }

  $('swatch').addEventListener('click', function (e) {
    e.stopPropagation();
    $('nodebar').classList.add('hidden');
    const r = $('swatch').getBoundingClientRect();
    pal.classList.toggle('hidden');
    if (!pal.classList.contains('hidden')) {
      pal.style.left = Math.max(8, r.left + r.width / 2 - pal.offsetWidth / 2) + 'px';
      pal.style.top = (r.top - pal.offsetHeight - 10) + 'px';
    }
  });

  /* node fill bar */
  function buildNodeBar() {
    const host = $('node-fills');
    host.innerHTML = '';
    B.FILLS.forEach(function (f) {
      const b = document.createElement('button');
      b.className = 'sw'; b.style.background = f.v; b.title = f.name;
      b.addEventListener('click', function () {
        const n = B.sel && B.sel.kind === 'node' ? B.getNode(B.sel.id) : null;
        if (!n) return;
        n.fill = f.v; B.render(); B.history.push();
      });
      host.appendChild(b);
    });
    $('btn-del-node').onclick = function () {
      if (!B.sel || B.sel.kind !== 'node') return;
      B.deleteNode(B.sel.id); B.render(); B.history.push();
    };
  }

  /* ---------------- history buttons ---------------- */
  B.onHistory = function () {
    $('btn-undo').disabled = !B.history.canUndo();
    $('btn-redo').disabled = !B.history.canRedo();
  };
  $('btn-undo').onclick = function () { B.history.undo(); };
  $('btn-redo').onclick = function () { B.history.redo(); };

  /* ---------------- render hook: node bar + zoom label ---------------- */
  B.onRender = function () {
    const bar = $('nodebar');
    const n = B.sel && B.sel.kind === 'node' ? B.getNode(B.sel.id) : null;
    if (n && !editing) {
      const s = B.worldToScreen(n.x + n.w / 2, n.y);
      bar.classList.remove('hidden');
      bar.style.left = Math.min(window.innerWidth - 12, Math.max(12, s.x)) + 'px';
      bar.style.top = Math.max(52, s.y - 10) + 'px';
      $('node-fills').querySelectorAll('.sw').forEach(function (b, i) {
        b.classList.toggle('on', B.FILLS[i].v === n.fill);
      });
    } else {
      bar.classList.add('hidden');
    }
    $('btn-zoom-reset').textContent = Math.round(B.view.k * 100) + '%';
  };

  /* ---------------- zoom ---------------- */
  function zoomCenter(f) {
    B.zoomAt(window.innerWidth / 2, window.innerHeight / 2, f);
  }
  $('btn-zoom-in').onclick = function () { zoomCenter(1.2); };
  $('btn-zoom-out').onclick = function () { zoomCenter(1 / 1.2); };
  $('btn-zoom-reset').onclick = function () { zoomCenter(1 / B.view.k); };
  $('btn-zoom-reset').ondblclick = function () { B.fitContent(); };

  V.addEventListener('wheel', function (e) {
    e.preventDefault();
    if (e.ctrlKey || e.metaKey) {
      B.zoomAt(e.clientX, e.clientY, Math.exp(-e.deltaY * 0.0022));
    } else {
      B.view.x -= e.deltaX; B.view.y -= e.deltaY;
      B.applyView(); B.onRender && B.onRender();
    }
  }, { passive: false });

  /* ---------------- editing ---------------- */
  function startEdit(id) {
    const n = B.getNode(id);
    const el = B.nodeElFor(id);
    if (!n || !el || editing === id) return;
    if (editing) commitEdit();
    editing = id;
    el.classList.add('editing');
    const t = el.firstChild;
    t.contentEditable = 'true';
    t.focus();
    const r = document.createRange();
    r.selectNodeContents(t);
    r.collapse(false);
    const sel = window.getSelection();
    sel.removeAllRanges(); sel.addRange(r);
    t.addEventListener('blur', commitEdit, { once: true });
    t.addEventListener('paste', function (ev) {
      ev.preventDefault();
      const txt = (ev.clipboardData || window.clipboardData).getData('text/plain');
      document.execCommand('insertText', false, txt);
    });
    B.onRender && B.onRender();
  }

  function commitEdit() {
    if (!editing) return;
    const id = editing;
    editing = null;
    const el = B.nodeElFor(id);
    const n = B.getNode(id);
    if (!el || !n) return;
    const t = el.firstChild;
    t.contentEditable = 'false';
    el.classList.remove('editing');
    n.text = (t.innerText || '').replace(/\u00a0/g, ' ').replace(/\n+$/, '');
    const linked = B.state.arrows.some(function (a) { return a.from === id || a.to === id; });
    if (!n.text.trim() && !linked) {
      B.deleteNode(id);
    }
    B.measureAll();
    B.render();
    B.history.push();
  }
  B.commitEdit = commitEdit;

  /* ---------------- pointer gestures ---------------- */
  function onDown(e) {
    if (e.button === 2) return;
    if (editing && e.target.closest && e.target.closest('.node') &&
        e.target.closest('.node').dataset.id === editing) return;

    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.size === 2) { startPinch(); return; }

    const sx = e.clientX, sy = e.clientY;
    const w = B.screenToWorld(sx, sy);
    const t = e.target;

    const wireHit = t.closest && t.closest('.wire-hit');
    if (wireHit && B.tool === 'select') { select('arrow', wireHit.dataset.arrow); return; }

    const nodeEl = t.closest && t.closest('.node');

    if (space || e.button === 1) { startPan(sx, sy); return; }

    if (B.tool === 'select') {
      if (nodeEl) {
        const id = nodeEl.dataset.id;
        if (!(B.sel && B.sel.kind === 'node' && B.sel.id === id)) select('node', id);
        if (t.classList.contains('handle')) startResize(id, t.dataset.h, w);
        else startNodeDrag(id, w);
      } else {
        clearSel();
        startPan(sx, sy);
      }
      return;
    }

    if (B.tool === 'note') {
      if (nodeEl) { select('node', nodeEl.dataset.id); startEdit(nodeEl.dataset.id); }
      else {
        const n = B.newNode(w.x - 120, w.y - 28);
        B.state.nodes.push(n);
        B.render();
        B.history.push();
        startEdit(n.id);
        setTool('select');
      }
      return;
    }

    if (B.tool === 'arrow') { startArrow(nodeEl ? nodeEl.dataset.id : null, w); return; }
    if (B.tool === 'pen' || B.tool === 'high') { startStroke(w); return; }
    if (B.tool === 'eraser') { startErase(w); return; }
  }

  function startPan(sx, sy) {
    drag = { mode: 'pan', sx: sx, sy: sy, vx: B.view.x, vy: B.view.y };
    V.classList.add('panning');
  }

  function startNodeDrag(id, w) {
    const n = B.getNode(id);
    drag = { mode: 'node', id: id, w: w, nx: n.x, ny: n.y, moved: false };
    const el = B.nodeElFor(id);
    if (el) el.classList.add('dragging');
  }

  function startResize(id, h, w) {
    const n = B.getNode(id);
    drag = { mode: 'resize', id: id, h: h, w0: w, x0: n.x, y0: n.y, ww: n.w, hh: n.h };
  }

  function startStroke(w) {
    const s = {
      id: B.uid('s'), tool: B.tool === 'high' ? 'high' : 'pen',
      color: B.ink.color, size: B.ink.size, pts: [[w.x, w.y]]
    };
    B.state.strokes.push(s);
    drag = { mode: 'stroke', s: s, last: w };
    B.updateLiveStroke(s);
  }

  function startErase(w) {
    drag = { mode: 'erase' };
    eraseAt(w);
  }

  function startArrow(fromId, w) {
    const a = {
      id: B.uid('a'), from: fromId, to: null,
      fx: w.x, fy: w.y, tx: w.x, ty: w.y,
      color: B.ink.color === '#1f2333' ? '#3c4356' : B.ink.color
    };
    drag = { mode: 'arrow', a: a };
    B.setWirePreview(a);
  }

  function eraseAt(w) {
    const hit = B.hitStroke(w.x, w.y, 12 / B.view.k);
    if (hit) {
      B.state.strokes = B.state.strokes.filter(function (s) { return s !== hit; });
      B.render();
      return true;
    }
    return false;
  }

  function onMove(e) {
    if (pointers.has(e.pointerId)) pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pinch && pointers.size === 2) { movePinch(); return; }
    if (!drag) return;
    const w = B.screenToWorld(e.clientX, e.clientY);

    if (drag.mode === 'pan') {
      B.view.x = drag.vx + (e.clientX - drag.sx);
      B.view.y = drag.vy + (e.clientY - drag.sy);
      B.applyView(); B.onRender && B.onRender();
      return;
    }

    if (drag.mode === 'node') {
      const n = B.getNode(drag.id);
      if (!n) return;
      const dx = w.x - drag.w.x, dy = w.y - drag.w.y;
      if (Math.abs(dx) + Math.abs(dy) > 0.5) drag.moved = true;
      n.x = Math.round(drag.nx + dx);
      n.y = Math.round(drag.ny + dy);
      const el = B.nodeElFor(n.id);
      if (el) { el.style.left = n.x + 'px'; el.style.top = n.y + 'px'; }
      B.refreshWires();
      B.onRender && B.onRender();
      return;
    }

    if (drag.mode === 'resize') {
      const n = B.getNode(drag.id);
      if (!n) return;
      const dx = w.x - drag.w0.x, dy = w.y - drag.w0.y;
      const minW = 90, minH = 44;
      if (drag.h === 'se') {
        n.w = Math.max(minW, Math.round(drag.ww + dx));
        n.h = Math.max(minH, Math.round(drag.hh + dy));
      } else if (drag.h === 'sw') {
        n.w = Math.max(minW, Math.round(drag.ww - dx));
        n.x = Math.round(drag.x0 + (drag.ww - n.w));
        n.h = Math.max(minH, Math.round(drag.hh + dy));
      } else if (drag.h === 'ne') {
        n.w = Math.max(minW, Math.round(drag.ww + dx));
        n.h = Math.max(minH, Math.round(drag.hh - dy));
        n.y = Math.round(drag.y0 + (drag.hh - n.h));
      } else {
        n.w = Math.max(minW, Math.round(drag.ww - dx));
        n.x = Math.round(drag.x0 + (drag.ww - n.w));
        n.h = Math.max(minH, Math.round(drag.hh - dy));
        n.y = Math.round(drag.y0 + (drag.hh - n.h));
      }
      B.render();
      return;
    }

    if (drag.mode === 'stroke') {
      const last = drag.last;
      const d = Math.hypot(w.x - last.x, w.y - last.y);
      if (d > 1.2) {
        drag.s.pts.push([w.x, w.y]);
        drag.last = w;
        B.updateLiveStroke(drag.s);
      }
      return;
    }

    if (drag.mode === 'arrow') {
      const a = drag.a;
      a.tx = w.x; a.ty = w.y;
      const over = document.elementFromPoint(e.clientX, e.clientY);
      const overNode = over && over.closest ? over.closest('.node') : null;
      const id = overNode ? overNode.dataset.id : null;
      const cand = { id: a.id, from: a.from, to: id && id !== a.from ? id : null, fx: a.fx, fy: a.fy, tx: a.tx, ty: a.ty, color: a.color };
      B.setWirePreview(cand);
      return;
    }

    if (drag.mode === 'erase') { eraseAt(w); return; }
  }

  function onUp(e) {
    pointers.delete(e.pointerId);
    if (pinch && pointers.size < 2) { pinch = null; }
    if (!drag) return;
    const d = drag;
    drag = null;
    V.classList.remove('panning');

    if (d.mode === 'node') {
      const el = B.nodeElFor(d.id);
      if (el) el.classList.remove('dragging');
      if (d.moved) B.history.push();
    } else if (d.mode === 'resize') {
      B.measureAll();
      B.history.push();
    } else if (d.mode === 'stroke') {
      if (d.s.pts.length > 1) B.history.push();
      else { B.state.strokes = B.state.strokes.filter(function (s) { return s !== d.s; }); B.render(); }
    } else if (d.mode === 'arrow') {
      const a = d.a;
      const over = document.elementFromPoint(e.clientX, e.clientY);
      const overNode = over && over.closest ? over.closest('.node') : null;
      const id = overNode ? overNode.dataset.id : null;
      if (id && id !== a.from) a.to = id;
      B.setWirePreview(null);
      if ((a.from || a.to) && Math.hypot(a.tx - a.fx, a.ty - a.fy) > 12) {
        B.state.arrows.push(a);
        B.render();
        B.history.push();
      } else {
        B.render();
      }
    } else if (d.mode === 'erase') {
      B.history.push();
    }
  }

  /* ---------------- pinch ---------------- */
  function startPinch() {
    const p = Array.from(pointers.values());
    pinch = {
      d: Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y),
      cx: (p[0].x + p[1].x) / 2, cy: (p[0].y + p[1].y) / 2,
      k: B.view.k, vx: B.view.x, vy: B.view.y
    };
    drag = null;
  }
  function movePinch() {
    const p = Array.from(pointers.values());
    const d = Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y);
    const cx = (p[0].x + p[1].x) / 2, cy = (p[0].y + p[1].y) / 2;
    const k = Math.min(3, Math.max(0.25, pinch.k * (d / pinch.d)));
    const wx = (pinch.cx - pinch.vx) / pinch.k, wy = (pinch.cy - pinch.vy) / pinch.k;
    B.view.k = k;
    B.view.x = cx - wx * k;
    B.view.y = cy - wy * k;
    B.applyView(); B.onRender && B.onRender();
  }

  V.addEventListener('pointerdown', onDown);
  window.addEventListener('pointermove', onMove);
  window.addEventListener('pointerup', onUp);
  window.addEventListener('pointercancel', onUp);
  /* a lost pointerup (tab switch, window blur) must not leave a stuck pointer,
     or the next real gesture reads as a two-finger pinch */
  function dropPointers() { pointers.clear(); pinch = null; }
  window.addEventListener('blur', dropPointers);
  document.addEventListener('visibilitychange', function () { if (document.hidden) dropPointers(); });

  V.addEventListener('dblclick', function (e) {
    const nodeEl = e.target.closest && e.target.closest('.node');
    if (nodeEl) { startEdit(nodeEl.dataset.id); return; }
    if (e.target.closest && e.target.closest('.wire-hit')) return;
    if (B.tool !== 'select') return;
    const w = B.screenToWorld(e.clientX, e.clientY);
    const n = B.newNode(w.x - 120, w.y - 28);
    B.state.nodes.push(n);
    B.render();
    B.history.push();
    startEdit(n.id);
  });

  /* ---------------- keyboard ---------------- */
  window.addEventListener('keydown', function (e) {
    const tag = (e.target.tagName || '').toLowerCase();
    const inField = e.target.isContentEditable || tag === 'input' || tag === 'textarea';

    if (e.code === 'Space' && !inField) { space = true; V.style.cursor = 'grab'; e.preventDefault(); }

    const meta = e.ctrlKey || e.metaKey;
    if (meta && e.key.toLowerCase() === 'z') {
      e.preventDefault();
      if (editing) commitEdit();
      e.shiftKey ? B.history.redo() : B.history.undo();
      return;
    }
    if (meta && e.key.toLowerCase() === 'y') { e.preventDefault(); B.history.redo(); return; }
    if (meta && e.key.toLowerCase() === 's') { e.preventDefault(); doExport(); return; }

    if (inField) {
      if (e.key === 'Escape') { e.target.blur(); }
      return;
    }

    if (e.key === 'Escape') { clearSel(); setTool('select'); return; }
    if (e.key === 'Delete' || e.key === 'Backspace') {
      if (!B.sel) return;
      e.preventDefault();
      if (B.sel.kind === 'node') B.deleteNode(B.sel.id);
      else B.state.arrows = B.state.arrows.filter(function (a) { return a.id !== B.sel.id; });
      B.sel = null; B.render(); B.history.push();
      return;
    }
    const k = e.key.toLowerCase();
    if (k === 'v') setTool('select');
    else if (k === 'n') setTool('note');
    else if (k === 'a') setTool('arrow');
    else if (k === 'p') setTool('pen');
    else if (k === 'h') setTool('high');
    else if (k === 'e') setTool('eraser');
  });

  window.addEventListener('keyup', function (e) {
    if (e.code === 'Space') { space = false; V.style.cursor = ''; }
  });

  /* ---------------- add button / export / help ---------------- */
  $('btn-add').onclick = function () {
    const c = B.screenToWorld(window.innerWidth / 2, window.innerHeight / 2);
    const n = B.newNode(c.x - 120, c.y - 40);
    B.state.nodes.push(n);
    B.render();
    B.history.push();
    setTool('select');
    startEdit(n.id);
  };

  function doExport() {
    B.exportPNG().then(function (r) {
      toast('تم حفظ الصورة: ' + r.name);
    }).catch(function () { toast('التصدير فشل، جرّب تاني'); });
  }
  $('btn-export').onclick = doExport;

  $('btn-help').onclick = function (e) {
    e.stopPropagation();
    $('helpcard').classList.toggle('hidden');
  };

  document.addEventListener('pointerdown', function (e) {
    if (!pal.contains(e.target) && !e.target.closest('#swatch')) pal.classList.add('hidden');
    if (!e.target.closest('#helpcard') && !e.target.closest('#btn-help')) $('helpcard').classList.add('hidden');
  });

  $('btn-clear').onclick = function () {
    if (!confirm('هتبدأ لوحة فاضية؟ اللي على اللوحة هيتشال.')) return;
    B.state = { nodes: [], arrows: [], strokes: [] };
    B.sel = null;
    B.render();
    B.history.push();
    $('helpcard').classList.add('hidden');
    toast('لوحة جديدة');
  };

  /* ---------------- autosave ---------------- */
  const KEY = 'lawha.board.v1';
  B.autosave = function () {
    try {
      localStorage.setItem(KEY, JSON.stringify({ state: B.state, view: B.view }));
    } catch (err) { /* private mode: keep working without saving */ }
  };
  function loadSaved() {
    try {
      const raw = localStorage.getItem(KEY);
      if (!raw) return false;
      const o = JSON.parse(raw);
      if (!o || !o.state) return false;
      B.state = o.state;
      if (o.view) B.view = o.view;
      return true;
    } catch (err) { return false; }
  }

  /* ---------------- starter board ---------------- */
  function starter() {
    const n1 = B.newNode(120, 140, 300);
    n1.text = 'لوحة — سبورة بيضاء\nكل حاجة بتتحفظ لوحدها، وتفتحها من أي متصفح.';
    const n2 = B.newNode(560, 80, 260);
    n2.text = 'دبل كليك في أي مكان فاضي\nيعمل صندوق نص جديد';
    const n3 = B.newNode(560, 300, 260);
    n3.text = 'اسحب الصندوق تحرّكه،\nوزواياه تكبّره وتصغّره';
    const n4 = B.newNode(120, 330, 300);
    n4.text = 'جرّب القلم والهايلايتر تحت،\nوالسهم يوصّل صندوق بصندوق';
    n4.fill = '#fff3bf';
    B.state.nodes.push(n1, n2, n3, n4);
    B.state.nodes.forEach(function (n) { n._starter = 1; });
    B.state.arrows.push(
      { id: B.uid('a'), from: n1.id, to: n2.id, fx: 0, fy: 0, tx: 0, ty: 0, color: '#3c4356' },
      { id: B.uid('a'), from: n1.id, to: n3.id, fx: 0, fy: 0, tx: 0, ty: 0, color: '#3c4356' }
    );
    /* a hand-drawn tick and a highlighter swipe, to show the ink is real */
    B.state.strokes.push({
      id: B.uid('s'), tool: 'pen', color: '#2f9e44', size: 3.4,
      pts: [[150, 500], [168, 522], [205, 468], [232, 430]]
    });
    B.state.strokes.push({
      id: B.uid('s'), tool: 'high', color: '#f2b705', size: 4,
      pts: [[150, 381], [200, 378], [250, 382], [300, 379], [350, 383], [402, 380]]
    });
  }

  /* ---------------- demo seeding for screenshots ---------------- */
  function seedDemo(mode) {
    B.state = { nodes: [], arrows: [], strokes: [] };
    const a = B.newNode(120, 140, 300);
    a.text = 'الخلية هي وحدة بناء الكائن الحي،\nوفيها نواة وسيتوبلازم وغشاء.';
    const b = B.newNode(560, 90, 260);
    b.text = 'النواة\nبتحتوي على المادة الوراثية DNA';
    b.fill = '#dbe9ff';
    const c = B.newNode(560, 330, 250);
    c.text = 'الغشاء البلازمي\nينظّم دخول وخروج المواد';
    const d = B.newNode(140, 400, 270);
    d.text = 'أسئلة الواجب: اشرح الفرق بين الخلية النباتية والحيوانية';
    d.fill = '#fff3bf';
    const e = B.newNode(600, 520, 220);
    e.text = 'الرايبوسومات: مكان تصنيع البروتين';
    e.fill = '#d8f3dc';
    B.state.nodes.push(a, b, c, d, e);
    B.state.arrows.push(
      { id: B.uid('a'), from: a.id, to: b.id, fx: 0, fy: 0, tx: 0, ty: 0, color: '#3c4356' },
      { id: B.uid('a'), from: a.id, to: c.id, fx: 0, fy: 0, tx: 0, ty: 0, color: '#3c4356' },
      { id: B.uid('a'), from: d.id, to: e.id, fx: 0, fy: 0, tx: 0, ty: 0, color: '#3c4356' }
    );
    B.state.strokes.push({
      id: B.uid('s'), tool: 'high', color: '#f2b705', size: 4,
      pts: [[152, 451], [200, 448], [250, 452], [300, 449], [350, 453], [398, 450]]
    });
    B.view = { x: 0, y: 0, k: 1 };
    B.render();
    B.centerContent(1);

    if (mode === 'draw') {
      /* a real, unfinished pen stroke drawn through the real handlers:
         an ellipse being sketched around the green node */
      const cx = 710, cy = 580, rx = 132, ry = 78;
      const pts = [];
      const N = 56, upto = Math.floor(N * 0.74);
      for (let i = 0; i <= upto; i++) {
        const t = (i / N) * Math.PI * 2 - Math.PI * 0.45;
        pts.push([cx + Math.cos(t) * rx, cy + Math.sin(t) * ry * 1.0]);
      }
      const opts = { bubbles: true, pointerId: 7, pointerType: 'pen', isPrimary: true, button: 0, buttons: 1 };
      setTool('pen');
      const start = B.worldToScreen(pts[0][0], pts[0][1]);
      V.dispatchEvent(new PointerEvent('pointerdown', Object.assign({ clientX: start.x, clientY: start.y }, opts)));
      for (let i = 1; i < pts.length; i++) {
        const p = B.worldToScreen(pts[i][0], pts[i][1]);
        window.dispatchEvent(new PointerEvent('pointermove', Object.assign({ clientX: p.x, clientY: p.y }, opts)));
      }
      const lastP = pts[pts.length - 1];
      const endP = B.worldToScreen(lastP[0], lastP[1]);
      window.dispatchEvent(new PointerEvent('pointerup', Object.assign({ clientX: endP.x, clientY: endP.y, buttons: 0 }, opts)));
    }
    B.history.reset();
  }

  /* ---------------- boot ---------------- */
  const params = new URLSearchParams(location.search);
  const demo = params.get('demo');
  let fresh = false;
  if (demo) {
    seedDemo(demo);
  } else if (!loadSaved()) {
    starter();
    fresh = true;
    B.starterSnapshot = JSON.stringify(B.state);
  }
  buildPalette();
  buildNodeBar();
  paintSwatch();
  B.render();
  if (fresh) B.centerContent(1);
  B.history.reset();
  B.onHistory();
  B.autosave();

  window.addEventListener('resize', function () { B.onRender && B.onRender(); });
})();
