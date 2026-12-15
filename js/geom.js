/* لوحة — geometry + rendering */
(function () {
  const B = window.Board;
  const W = document.getElementById('world');
  const V = document.getElementById('viewport');
  const NODE_HOST = document.getElementById('nodes');
  const WIRE_G = document.getElementById('wireg');
  const INK_G = document.getElementById('inkg');

  /* the svg canvases are parked far off so world coords stay positive-ish */
  INK_G.setAttribute('transform', 'translate(40000,40000)');
  WIRE_G.setAttribute('transform', 'translate(40000,40000)');

  B.W = W; B.V = V;
  const nodeEls = new Map();
  const inkEls = new Map();
  let wirePreview = null;

  /* ---------------- view ---------------- */
  B.applyView = function () {
    const v = B.view;
    W.style.transform = 'translate(' + v.x + 'px,' + v.y + 'px) scale(' + v.k + ')';
    V.style.backgroundSize = (24 * v.k) + 'px ' + (24 * v.k) + 'px';
    V.style.backgroundPosition = v.x + 'px ' + v.y + 'px';
  };

  B.screenToWorld = function (sx, sy) {
    return { x: (sx - B.view.x) / B.view.k, y: (sy - B.view.y) / B.view.k };
  };
  B.worldToScreen = function (wx, wy) {
    return { x: wx * B.view.k + B.view.x, y: wy * B.view.k + B.view.y };
  };

  B.zoomAt = function (sx, sy, factor) {
    const k0 = B.view.k;
    const k1 = Math.min(3, Math.max(0.25, k0 * factor));
    if (k1 === k0) return;
    const w = B.screenToWorld(sx, sy);
    B.view.k = k1;
    B.view.x = sx - w.x * k1;
    B.view.y = sy - w.y * k1;
    B.applyView();
    B.onRender && B.onRender();
  };

  /* ---------------- rects / edges ---------------- */
  B.rectOf = function (n) {
    const el = nodeEls.get(n.id);
    return { x: n.x, y: n.y, w: n.w, h: Math.max(n.h, el ? el.offsetHeight : n.h) };
  };

  function edgePoint(r, px, py) {
    const cx = r.x + r.w / 2, cy = r.y + r.h / 2;
    let dx = px - cx, dy = py - cy;
    if (!dx && !dy) dx = 1;
    const hw = r.w / 2 + 3, hh = r.h / 2 + 3;
    const s = Math.min(dx ? hw / Math.abs(dx) : Infinity, dy ? hh / Math.abs(dy) : Infinity);
    return { x: cx + dx * s, y: cy + dy * s };
  }

  /* arrow geometry: {sx,sy,cx,cy,ex,ey,ax,ay,bx,by,d} */
  B.arrowGeom = function (a) {
    const from = a.from ? B.getNode(a.from) : null;
    const to = a.to ? B.getNode(a.to) : null;
    const rf = from ? B.rectOf(from) : null;
    const rt = to ? B.rectOf(to) : null;
    const sc = rf ? { x: rf.x + rf.w / 2, y: rf.y + rf.h / 2 } : { x: a.fx, y: a.fy };
    const tc = rt ? { x: rt.x + rt.w / 2, y: rt.y + rt.h / 2 } : { x: a.tx, y: a.ty };
    const s = rf ? edgePoint(rf, tc.x, tc.y) : { x: a.fx, y: a.fy };
    const e = rt ? edgePoint(rt, sc.x, sc.y) : { x: a.tx, y: a.ty };

    const dx = e.x - s.x, dy = e.y - s.y;
    const len = Math.hypot(dx, dy) || 1;
    const nx = -dy / len, ny = dx / len;
    const bow = Math.min(120, len * 0.18) * (a.flip ? -1 : 1);
    const cx = (s.x + e.x) / 2 + nx * bow;
    const cy = (s.y + e.y) / 2 + ny * bow;

    /* arrow head */
    const ang = Math.atan2(e.y - cy, e.x - cx);
    const hl = 11, ha = 0.42;
    const ax = e.x - hl * Math.cos(ang - ha), ay = e.y - hl * Math.sin(ang - ha);
    const bx = e.x - hl * Math.cos(ang + ha), by = e.y - hl * Math.sin(ang + ha);

    return {
      sx: s.x, sy: s.y, cx: cx, cy: cy, ex: e.x, ey: e.y, ax: ax, ay: ay, bx: bx, by: by,
      d: 'M' + r2(s.x) + ' ' + r2(s.y) + ' Q' + r2(cx) + ' ' + r2(cy) + ' ' + r2(e.x) + ' ' + r2(e.y)
    };
  };

  function r2(v) { return Math.round(v * 100) / 100; }

  /* ---------------- freehand path ---------------- */
  B.strokeD = function (pts) {
    if (!pts.length) return '';
    if (pts.length === 1) {
      const p = pts[0];
      return 'M' + r2(p[0]) + ' ' + r2(p[1]) + 'l0.1 0';
    }
    let d = 'M' + r2(pts[0][0]) + ' ' + r2(pts[0][1]);
    for (let i = 1; i < pts.length - 1; i++) {
      const mx = (pts[i][0] + pts[i + 1][0]) / 2;
      const my = (pts[i][1] + pts[i + 1][1]) / 2;
      d += ' Q' + r2(pts[i][0]) + ' ' + r2(pts[i][1]) + ' ' + r2(mx) + ' ' + r2(my);
    }
    const last = pts[pts.length - 1];
    d += ' L' + r2(last[0]) + ' ' + r2(last[1]);
    return d;
  };

  function strokeStyle(s) {
    if (s.tool === 'high') {
      return { stroke: s.color, 'stroke-width': s.size * 3.2, opacity: 0.32, 'mix-blend-mode': 'multiply', 'stroke-linecap': 'round' };
    }
    return { stroke: s.color, 'stroke-width': s.size, opacity: 1, 'mix-blend-mode': 'normal', 'stroke-linecap': 'round' };
  }

  function applyStyle(el, st) {
    for (const k in st) el.setAttribute(k, st[k]);
  }

  /* ---------------- render ---------------- */
  function nodeEl(n) {
    let el = nodeEls.get(n.id);
    if (el) return el;
    el = document.createElement('div');
    el.className = 'node';
    el.dataset.id = n.id;
    const t = document.createElement('div');
    t.className = 'node-text';
    t.setAttribute('dir', 'auto');
    t.dataset.ph = 'اكتب هنا…';
    el.appendChild(t);
    ['nw', 'ne', 'sw', 'se'].forEach(function (h) {
      const d = document.createElement('div');
      d.className = 'handle';
      d.dataset.h = h;
      el.appendChild(d);
    });
    nodeEls.set(n.id, el);
    NODE_HOST.appendChild(el);
    return el;
  }

  function renderNodes() {
    const seen = new Set();
    B.state.nodes.forEach(function (n) {
      const el = nodeEl(n);
      seen.add(n.id);
      const t = el.firstChild;
      if (!el.classList.contains('editing') && t.textContent !== n.text) t.textContent = n.text;
      el.style.left = n.x + 'px';
      el.style.top = n.y + 'px';
      el.style.width = n.w + 'px';
      el.style.background = n.fill || '#ffffff';
      const h = el.offsetHeight;
      if (h > n.h) n.h = h;
      el.style.minHeight = n.h + 'px';
      el.classList.toggle('sel', !!(B.sel && B.sel.kind === 'node' && B.sel.id === n.id));
    });
    nodeEls.forEach(function (el, id) {
      if (!seen.has(id)) { el.remove(); nodeEls.delete(id); }
    });
  }

  function renderWires() {
    let html = '';
    B.state.arrows.forEach(function (a) {
      const g = B.arrowGeom(a);
      const sel = !!(B.sel && B.sel.kind === 'arrow' && B.sel.id === a.id);
      const col = a.color || '#3c4356';
      html += '<g class="wireg" data-id="' + a.id + '">' +
        '<path class="wire' + (sel ? ' sel' : '') + '" d="' + g.d + '" stroke="' + col +
        '" stroke-width="' + (sel ? 2.6 : 2) + '"/>' +
        '<path class="wirehead" d="M' + r2(g.ax) + ' ' + r2(g.ay) + ' L' + r2(g.ex) + ' ' + r2(g.ey) +
        ' L' + r2(g.bx) + ' ' + r2(g.by) + '" fill="none" stroke="' + col + '" stroke-width="' +
        (sel ? 2.6 : 2) + '" stroke-linecap="round" stroke-linejoin="round"/>' +
        '<path class="wire-hit" data-arrow="' + a.id + '" d="' + g.d + '"/>' +
        '</g>';
    });
    if (wirePreview) {
      html += '<path class="wire" d="' + wirePreview.d + '" stroke="#8b93a7" stroke-width="2" stroke-dasharray="6 5"/>';
    }
    WIRE_G.innerHTML = html;
  }

  function renderInk() {
    const seen = new Set();
    B.state.strokes.forEach(function (s) {
      seen.add(s.id);
      let el = inkEls.get(s.id);
      if (!el) {
        el = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        el.setAttribute('fill', 'none');
        el.setAttribute('stroke-linejoin', 'round');
        inkEls.set(s.id, el);
        INK_G.appendChild(el);
      }
      applyStyle(el, strokeStyle(s));
      el.setAttribute('d', B.strokeD(s.pts));
    });
    inkEls.forEach(function (el, id) {
      if (!seen.has(id)) { el.remove(); inkEls.delete(id); }
    });
  }

  B.render = function () {
    renderNodes();
    renderWires();
    renderInk();
    B.applyView();
    B.onRender && B.onRender();
  };

  B.updateLiveStroke = function (s) {
    let el = inkEls.get(s.id);
    if (!el) {
      el = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      el.setAttribute('fill', 'none');
      el.setAttribute('stroke-linejoin', 'round');
      inkEls.set(s.id, el);
      INK_G.appendChild(el);
    }
    applyStyle(el, strokeStyle(s));
    el.setAttribute('d', B.strokeD(s.pts));
  };

  B.refreshWires = function () { renderWires(); };

  B.setWirePreview = function (a) {
    wirePreview = a ? { d: B.arrowGeom(a).d } : null;
    renderWires();
  };

  B.hitStroke = function (wx, wy, tol) {
    tol = tol || 10;
    for (let i = B.state.strokes.length - 1; i >= 0; i--) {
      const pts = B.state.strokes[i].pts;
      for (let j = 0; j < pts.length; j++) {
        const dx = pts[j][0] - wx, dy = pts[j][1] - wy;
        if (dx * dx + dy * dy < tol * tol) return B.state.strokes[i];
      }
    }
    return null;
  };

  B.contentBounds = function () {
    if (!B.state.nodes.length) return null;
    let minx = Infinity, miny = Infinity, maxx = -Infinity, maxy = -Infinity;
    B.state.nodes.forEach(function (n) {
      const r = B.rectOf(n);
      minx = Math.min(minx, r.x); miny = Math.min(miny, r.y);
      maxx = Math.max(maxx, r.x + r.w); maxy = Math.max(maxy, r.y + r.h);
    });
    return { x: minx, y: miny, w: maxx - minx, h: maxy - miny };
  };

  /* centre the content in the window at zoom k (defaults to the current zoom) */
  B.centerContent = function (k) {
    const b = B.contentBounds();
    if (!b) return;
    if (k) B.view.k = k;
    B.view.x = Math.round(window.innerWidth / 2 - (b.x + b.w / 2) * B.view.k);
    B.view.y = Math.round((window.innerHeight - 40) / 2 - (b.y + b.h / 2) * B.view.k);
    B.applyView();
    B.onRender && B.onRender();
  };

  /* zoom so all content fits (used by the zoom control) */
  B.fitContent = function () {
    const b = B.contentBounds();
    if (!b) { B.view.k = 1; B.centerContent(); return; }
    const pad = 90;
    const k = Math.min(1.6, Math.max(0.3, Math.min(
      (window.innerWidth - pad * 2) / b.w,
      (window.innerHeight - pad * 2 - 90) / b.h
    )));
    B.centerContent(k);
  };

  /* measure every node's rendered height (used before export) */
  B.measureAll = function () {
    B.state.nodes.forEach(function (n) {
      const el = nodeEls.get(n.id);
      if (el && el.offsetHeight > n.h) n.h = el.offsetHeight;
    });
  };

  B.nodeElFor = function (id) { return nodeEls.get(id); };
  B.nodeElsMap = nodeEls;
})();
