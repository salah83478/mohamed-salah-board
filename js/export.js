/* لوحة — PNG export (canvas 2D, mirrors the DOM board) */
(function () {
  const B = window.Board;
  const PAD = 64;
  const SCALE = 2;
  const NODE_PAD_X = 16, NODE_PAD_Y = 14, RADIUS = 14;

  function fontFamily() {
    return getComputedStyle(document.body).fontFamily || 'sans-serif';
  }

  function bounds() {
    let minx = Infinity, miny = Infinity, maxx = -Infinity, maxy = -Infinity;
    const add = (x, y) => {
      if (x < minx) minx = x; if (y < miny) miny = y;
      if (x > maxx) maxx = x; if (y > maxy) maxy = y;
    };
    B.state.nodes.forEach(function (n) {
      const r = B.rectOf(n);
      add(r.x, r.y); add(r.x + r.w, r.y + r.h);
    });
    B.state.arrows.forEach(function (a) {
      const g = B.arrowGeom(a);
      [g.sx, g.cx, g.ex, g.ax, g.bx].forEach(function (x, i) { add(x, [g.sy, g.cy, g.ey, g.ay, g.by][i]); });
    });
    B.state.strokes.forEach(function (s) {
      const w = (s.tool === 'high' ? s.size * 3.2 : s.size) / 2 + 2;
      s.pts.forEach(function (p) { add(p[0] - w, p[1] - w); add(p[0] + w, p[1] + w); });
    });
    if (!isFinite(minx)) {
      const a = B.screenToWorld(0, 0), b = B.screenToWorld(window.innerWidth, window.innerHeight);
      return { x: a.x, y: a.y, w: b.x - a.x, h: b.y - a.y };
    }
    return { x: minx, y: miny, w: maxx - minx, h: maxy - miny };
  }

  function roundRect(ctx, x, y, w, h, r) {
    r = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }

  /* greedy word wrap that mirrors CSS `white-space:pre-wrap; overflow-wrap:anywhere` */
  function wrapText(ctx, text, maxW) {
    const out = [];
    String(text).split('\n').forEach(function (para) {
      if (para === '') { out.push(''); return; }
      const tokens = para.split(/(\s+)/).filter(function (t) { return t !== ''; });
      let line = '';
      tokens.forEach(function (tok) {
        const test = line + tok;
        if (ctx.measureText(test).width <= maxW || line.trim() === '') {
          /* a single token longer than the line: break it by characters */
          if (ctx.measureText(test).width > maxW && line.trim() === '') {
            let chunk = '';
            for (const ch of Array.from(tok)) {
              if (ctx.measureText(chunk + ch).width > maxW && chunk !== '') { out.push(chunk); chunk = ch; }
              else chunk += ch;
            }
            line = chunk;
            return;
          }
          line = test;
        } else {
          out.push(line.replace(/\s+$/, ''));
          line = tok.replace(/^\s+/, '');
        }
      });
      out.push(line.replace(/\s+$/, ''));
    });
    return out;
  }

  function drawStrokes(ctx) {
    B.state.strokes.forEach(function (s) {
      if (!s.pts.length) return;
      ctx.save();
      if (s.tool === 'high') {
        ctx.globalCompositeOperation = 'multiply';
        ctx.globalAlpha = 0.32;
        ctx.lineWidth = s.size * 3.2;
      } else {
        ctx.lineWidth = s.size;
      }
      ctx.strokeStyle = s.color;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      ctx.beginPath();
      const pts = s.pts;
      if (pts.length === 1) {
        ctx.moveTo(pts[0][0], pts[0][1]);
        ctx.lineTo(pts[0][0] + 0.1, pts[0][1]);
      } else {
        ctx.moveTo(pts[0][0], pts[0][1]);
        for (let i = 1; i < pts.length - 1; i++) {
          const mx = (pts[i][0] + pts[i + 1][0]) / 2;
          const my = (pts[i][1] + pts[i + 1][1]) / 2;
          ctx.quadraticCurveTo(pts[i][0], pts[i][1], mx, my);
        }
        const last = pts[pts.length - 1];
        ctx.lineTo(last[0], last[1]);
      }
      ctx.stroke();
      ctx.restore();
    });
  }

  function drawArrows(ctx) {
    B.state.arrows.forEach(function (a) {
      const g = B.arrowGeom(a);
      const col = a.color || '#3c4356';
      ctx.save();
      ctx.strokeStyle = col;
      ctx.lineWidth = 2;
      ctx.lineCap = 'round';
      ctx.lineJoin = 'round';
      ctx.beginPath();
      ctx.moveTo(g.sx, g.sy);
      ctx.quadraticCurveTo(g.cx, g.cy, g.ex, g.ey);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(g.ax, g.ay);
      ctx.lineTo(g.ex, g.ey);
      ctx.lineTo(g.bx, g.by);
      ctx.stroke();
      ctx.restore();
    });
  }

  function drawNodes(ctx) {
    const fam = fontFamily();
    B.state.nodes.forEach(function (n) {
      const r = B.rectOf(n);
      ctx.save();
      roundRect(ctx, r.x, r.y, r.w, r.h, RADIUS);
      ctx.fillStyle = n.fill || '#ffffff';
      ctx.fill();
      ctx.strokeStyle = '#d9dce4';
      ctx.lineWidth = 1.5;
      ctx.stroke();
      ctx.restore();

      const text = n.text || '';
      if (!text) return;
      const rtl = B.arabic(text);
      ctx.save();
      ctx.font = '17px ' + fam;
      ctx.textBaseline = 'middle';
      ctx.direction = rtl ? 'rtl' : 'ltr';
      ctx.textAlign = rtl ? 'right' : 'left';
      ctx.fillStyle = '#1d2230';
      const maxW = Math.max(20, r.w - NODE_PAD_X * 2);
      const lines = wrapText(ctx, text, maxW);
      const lh = 17 * 1.45;
      const x = rtl ? r.x + r.w - NODE_PAD_X : r.x + NODE_PAD_X;
      let y = r.y + NODE_PAD_Y + lh / 2;
      const maxLines = Math.max(1, Math.floor((r.h - NODE_PAD_Y * 2) / lh) + 1);
      lines.slice(0, maxLines).forEach(function (ln) {
        if (ln !== '') ctx.fillText(ln, x, y);
        y += lh;
      });
      ctx.restore();
    });
  }

  B.exportPNG = function (opts) {
    opts = opts || {};
    B.measureAll();
    const b = bounds();
    const wWorld = b.w + PAD * 2, hWorld = b.h + PAD * 2;
    const cw = Math.max(1, Math.round(wWorld * SCALE));
    const ch = Math.max(1, Math.round(hWorld * SCALE));

    const c = document.createElement('canvas');
    c.width = Math.min(cw, 8000);
    c.height = Math.min(ch, 8000);
    const ctx = c.getContext('2d');
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, c.width, c.height);

    const s = Math.min(c.width / wWorld, c.height / hWorld);
    ctx.setTransform(s, 0, 0, s, (-b.x + PAD) * s, (-b.y + PAD) * s);

    /* same paint order as the DOM: arrows behind, boxes, then ink on top */
    drawArrows(ctx);
    drawNodes(ctx);
    drawStrokes(ctx);

    const name = 'lawha-' + new Date().toISOString().slice(0, 16).replace(/[:T]/g, '') + '.png';
    if (opts.returnCanvas) return c;
    return new Promise(function (res) {
      c.toBlob(function (blob) {
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url; a.download = name;
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(function () { URL.revokeObjectURL(url); }, 4000);
        res({ name: name, width: c.width, height: c.height });
      }, 'image/png');
    });
  };
})();
