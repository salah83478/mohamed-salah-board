/* Their renderer, ported as-is.
   The function body below (knRender) is copied from the reference client's whiteboard
   chunk, minified names and all; only the module aliases it closes over are ours.
   Their source was truncated mid ink-stroke, so the last polyline loop is completed
   to the obvious contract and marked where it starts. */
(function () {
  const KN = (window.KN = window.KN || {});

  /* ---- the aliases their body closes over (n = theme, r = geometry) ---- */
  const n = {
    H: { board: '#ffffff', grid: '#e4e7ee' },
    Lg: function (name) {
      const map = {
        black: '#1d2230', blue: '#1c7ed6', green: '#2f9e44', orange: '#e8590c',
        pink: '#d6336c', red: '#e03131', white: '#ffffff',
        marker_blue: '#4dabf7', marker_green: '#69db7c', marker_pink: '#f783ac',
        marker_yellow: '#f2b705'
      };
      return map[name] || name;
    },
    w7: function () { return '#1d2230'; }
  };
  const r = {
    /* rect expand by k */
    y9: function (b, k) { return [b[0] - k, b[1] - k, b[2] + 2 * k, b[3] + 2 * k]; },
    /* rect intersect test */
    rs: function (a, b) {
      return !(a[0] > b.left + b.width || a[0] + a[2] < b.left ||
               a[1] > b.top + b.height || a[1] + a[3] < b.top);
    },
    /* normalise to [x,y,w,h] */
    R5: function (b) { return b; }
  };

  /* ---- their render function, body verbatim ---- */
  KN.render = function (e) {
    const { ctx: t, scene: i, camera: s, viewport: a } = e;
    if (t.fillStyle = n.H.board, t.fillRect(0, 0, a.width, a.height), !s.isReady) return;
    ((e, t, i) => {
      let s = 32 * t.zoom;
      if (s < 8) return;
      let r = t.toScreen({ x: 0, y: 0 }, i), a = (r.x % s + s) % s, o = (r.y % s + s) % s,
        l = Math.min(2.6, 2.4 * t.zoom + .8);
      e.fillStyle = n.H.grid, e.beginPath();
      for (let t = a; t < i.width; t += s)
        for (let r = o; r < i.height; r += s) e.rect(t - l / 2, r - l / 2, l, l);
      e.fill();
    })(t, s, a);
    let c = s.toWorld({ x: 0, y: 0 }, a),
      u = { left: c.x, top: c.y, width: a.width / s.zoom, height: a.height / s.zoom };
    t.save();
    t.translate(a.width / 2, a.height / 2);
    t.scale(s.zoom, s.zoom);
    t.translate(-s.center.x, -s.center.y);
    for (let e of i.items) r.rs(r.y9(e.bounds, 40), u) && e.paint(t);
    for (let e of i.ink.groups)
      if (r.rs(r.y9(r.R5(e.bounds), 40), u))
        for (let { color: ci, points: sp } of e.strokes ?? []) {
          let marker = ci.startsWith('marker_');
          t.strokeStyle = n.Lg(ci);
          t.globalAlpha = marker ? .7 : 1;
          t.globalCompositeOperation = marker ? 'multiply' : 'source-over';
          t.lineCap = 'round';
          if (marker && sp.length >= 3) {
            t.lineJoin = 'round';
            t.lineWidth = sp[2];
            t.beginPath();
            t.moveTo(sp[0], sp[1]);
            for (let k = 0; k + 2 < sp.length; k += 3) t.lineTo(sp[k] + .001, sp[k + 1]);
            t.stroke();
            continue;
          }
          /* ours: their source was cut here, completed to the obvious variable-width polyline */
          for (let k = 0; k + 2 < sp.length; k += 3) {
            t.lineWidth = Math.max(.1, sp[k + 2]);
            t.beginPath();
            t.moveTo(sp[Math.max(0, k - 3)], sp[Math.max(1, k - 2)]);
            t.lineTo(sp[k], sp[k + 1]);
            t.stroke();
          }
        }
    t.restore();
  };

  /* ---- their fit-to-bounds, camera part verbatim (the 1600 target box is theirs) ---- */
  KN.fit = function (boundsList, Camera) {
    let i = Math.min(...boundsList.map(e => e[0])) - 24,
      s = Math.min(...boundsList.map(e => e[1])) - 36,
      rr = Math.max(...boundsList.map(e => e[0] + e[2])) - i + 24,
      nn = Math.max(...boundsList.map(e => e[1] + e[3])) - s + 24,
      a = new Camera();
    a.center = { x: i + rr / 2, y: s + nn / 2 };
    a.zoom = Math.min(2, 1600 / Math.max(rr, nn));
    return a;
  };

  /* ---- camera: their shape ---- */
  KN.Camera = function () {
    this.zoom = 1;
    this.center = { x: 0, y: 0 };
    this.isReady = true;
    this.toScreen = function (p, vp) {
      return {
        x: vp.width / 2 + (p.x - this.center.x) * this.zoom,
        y: vp.height / 2 + (p.y - this.center.y) * this.zoom
      };
    };
    this.toWorld = function (p, vp) {
      return {
        x: (p.x - vp.width / 2) / this.zoom + this.center.x,
        y: (p.y - vp.height / 2) / this.zoom + this.center.y
      };
    };
  };

  /* ---- their follow camera, copied from the reference bundle (module 93550) ----
     Their module had r=600 (the frame width the follow zoom assumes), n=100 and a=700;
     here r becomes FOLLOW_FRAME_W because our geometry alias already owns `r`, and n/a
     are shadowed by visibleTop/visibleBottom inside follow() anyway. The method bodies
     are their code with the minifier's parameter names kept; the one other change is
     s.qE(i,.15,3) written out as Math.min(3, Math.max(.15, i)), since their clamp
     helper is not in this build. */
  const FOLLOW_FRAME_W = 600;
  KN.FollowCamera = class {
    get isReady() { return this.zoom > 0 }
    toScreen(e, t) { return { x: (e.x - this.center.x) * this.zoom + t.width / 2, y: (e.y - this.center.y) * this.zoom + t.height / 2 } }
    toWorld(e, t) { return { x: (e.x - t.width / 2) / this.zoom + this.center.x, y: (e.y - t.height / 2) / this.zoom + this.center.y } }
    follow(e) {
      let { focus: t, frame: i, viewport: s, visibleTop: n, visibleBottom: a, deltaMs: o } = e,
        l = Math.min(s.width / (FOLLOW_FRAME_W + 36), 1),
        d = (s.height / 2 - n) / l,
        h = t.top + t.height - (a - n) / l * .62 + d,
        c = i.top - 16 + d,
        u = { x: i.left + i.width / 2, y: Math.max(h, c) };
      if (!this.isReady) return this.zoom = l, this.center = u, true;
      if (Math.hypot(u.x - this.center.x, u.y - this.center.y) * this.zoom < .3 && Math.abs(l - this.zoom) < 5e-4) return false;
      let p = 1 - Math.exp(-o / 1e3 * 2.6);
      this.zoom += (l - this.zoom) * p;
      this.center = { x: this.center.x + (u.x - this.center.x) * p, y: this.center.y + (u.y - this.center.y) * p };
      return true
    }
    pan(e) { this.center = { x: this.center.x - e.x / this.zoom, y: this.center.y - e.y / this.zoom } }
    zoomAround(e, t, i) { let r = this.toWorld(e, t); this.zoom = Math.min(3, Math.max(.15, i)); this.center = { x: r.x - (e.x - t.width / 2) / this.zoom, y: r.y - (e.y - t.height / 2) / this.zoom } }
    constructor() { this.center = { x: 0, y: 0 }; this.zoom = 0 }
  };
})();
