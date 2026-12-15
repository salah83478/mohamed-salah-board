/* لوحة — state, history, small helpers */
(function () {
  const B = (window.Board = window.Board || {});

  B.state = { nodes: [], arrows: [], strokes: [] };
  B.view = { x: 0, y: 0, k: 1 };
  B.sel = null;            // {kind:'node'|'arrow', id}
  B.tool = 'select';
  B.ink = { color: '#1f2333', size: 4, high: 16 };

  B.uid = function (p) { return p + Math.random().toString(36).slice(2, 8); };

  /* colours that match the reference: calm ink + the paper-highlight tints */
  B.INK_COLORS = ['#1f2333', '#d6336c', '#e8590c', '#f2b705', '#2f9e44', '#1c7ed6', '#7048e8', '#868e96'];
  B.FILLS = [
    { name: 'أبيض', v: '#ffffff' },
    { name: 'أصفر', v: '#fff3bf' },
    { name: 'أخضر', v: '#d8f3dc' },
    { name: 'أزرق', v: '#dbe9ff' },
    { name: 'وردي', v: '#ffe0ec' },
    { name: 'بنفسجي', v: '#ece3ff' }
  ];

  B.arabic = function (s) { return /[\u0600-\u06FF\u0750-\u077F]/.test(s || ''); };

  B.newNode = function (x, y, w) {
    return {
      id: B.uid('n'), x: Math.round(x), y: Math.round(y),
      w: w || 240, h: 56, text: '', fill: '#ffffff'
    };
  };

  /* ---------- history ---------- */
  const h = { stack: [], i: -1 };

  function snap() { return JSON.stringify(B.state); }

  B.history = {
    reset() {
      h.stack = [snap()]; h.i = 0;
      if (B.onHistory) B.onHistory();
    },
    push() {
      const s = snap();
      if (h.stack[h.i] === s) return;
      h.stack = h.stack.slice(0, h.i + 1);
      h.stack.push(s);
      if (h.stack.length > 60) h.stack.shift();
      h.i = h.stack.length - 1;
      if (B.onHistory) B.onHistory();
      B.autosave && B.autosave();
    },
    undo() {
      if (h.i <= 0) return false;
      h.i--; B.restore(JSON.parse(h.stack[h.i]));
      B.autosave && B.autosave();
      return true;
    },
    redo() {
      if (h.i >= h.stack.length - 1) return false;
      h.i++; B.restore(JSON.parse(h.stack[h.i]));
      B.autosave && B.autosave();
      return true;
    },
    canUndo() { return h.i > 0; },
    canRedo() { return h.i < h.stack.length - 1; }
  };

  B.restore = function (st) {
    B.state = st;
    B.state.nodes = B.state.nodes || [];
    B.state.arrows = B.state.arrows || [];
    B.state.strokes = B.state.strokes || [];
    if (B.sel && B.sel.kind === 'node' && !B.getNode(B.sel.id)) B.sel = null;
    if (B.sel && B.sel.kind === 'arrow' && !B.getArrow(B.sel.id)) B.sel = null;
    B.render();
    if (B.onHistory) B.onHistory();
  };

  B.getNode = function (id) { return B.state.nodes.find(n => n.id === id) || null; };
  B.getArrow = function (id) { return B.state.arrows.find(a => a.id === id) || null; };

  B.deleteNode = function (id) {
    B.state.nodes = B.state.nodes.filter(n => n.id !== id);
    B.state.arrows = B.state.arrows.filter(a => a.from !== id && a.to !== id);
    if (B.sel && B.sel.id === id) B.sel = null;
  };
})();
