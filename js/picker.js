/* المنهج: system → track → subject → unit → lesson, from the ministry book list.
   The data is /minhag.json (books published on the ministry e-library for 2026-2027,
   term 1). Nothing here invents curriculum: every entry comes from that file, and
   every subject keeps the PDF URL it was taken from. */
(function () {
  const B = window.Board;
  const sheet = document.getElementById('picker');
  const crumbEl = document.getElementById('pk-crumb');
  const listEl = document.getElementById('pk-list');
  const noteEl = document.getElementById('pk-note');
  const bookEl = document.getElementById('pk-book');
  let data = null, path = [];

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function open() {
    sheet.classList.remove('hidden');
    if (data) return render();
    listEl.textContent = '';
    listEl.appendChild(el('div', 'pk-wait', 'بجيب المنهج…'));
    fetch('/minhag.json').then(function (r) { return r.json(); }).then(function (d) {
      data = d;
      render();
    }).catch(function () {
      listEl.textContent = '';
      listEl.appendChild(el('div', 'pk-wait', 'مش قادر أحمّل ملف المنهج'));
    });
  }
  function close() { sheet.classList.add('hidden'); }

  function systems() { return (data && data.systems) || []; }

  function currentSystem() { return systems().find(function (s) { return s.system === path[0]; }); }
  function currentTrack() {
    const s = currentSystem();
    return s && (s.tracks || []).find(function (t) { return t.track === path[1]; });
  }
  function currentSubject() {
    const t = currentTrack();
    return t && (t.subjects || []).find(function (x) {
      return (x.subject && x.subject.name_ar) === path[2];
    });
  }

  function crumb() {
    const bits = [];
    const s = currentSystem(), t = currentTrack(), sub = currentSubject();
    bits.push(s ? s.name_ar : 'المنهج');
    if (t) bits.push(t.name_ar);
    if (sub) bits.push(sub.subject.name_ar);
    crumbEl.textContent = bits.join(' › ');
    crumbEl.classList.toggle('hidden', bits.length <= 1 && !path.length);
  }

  function row(title, sub, onClick, opts) {
    const o = opts || {};
    const n = el('button', 'pk-row' + (o.off ? ' pk-off' : ''));
    n.type = 'button';
    const t = el('span', 'pk-t', title);
    n.appendChild(t);
    if (sub) n.appendChild(el('span', 'pk-s', sub));
    if (o.tag) n.appendChild(el('span', 'pk-tag', o.tag));
    if (o.off) n.disabled = true;
    else n.addEventListener('click', onClick);
    return n;
  }

  function render() {
    crumb();
    listEl.textContent = '';
    noteEl.textContent = '';
    bookEl.classList.add('hidden');

    if (!path.length) {
      noteEl.textContent = 'الصف الثالث الثانوي · العام الدراسي ' + (data.school_year || '') + ' · الترم الأول';
      systems().forEach(function (s) {
        const ready = (s.tracks || []).length > 0;
        const why = s.status === 'confirmed_absence_2026_2027'
          ? 'مفيش منهج للصف الثالث في 2026-2027 — غير متاح'
          : (s.status === 'unconfirmed' ? 'البيانات لسه بتتجمع' : 'لسه مفيش بيانات');
        listEl.appendChild(row(
          s.name_ar,
          ready ? (s.tracks.length + ' شعب') : why,
          function () { path = [s.system]; render(); },
          { off: !ready }
        ));
      });
      return;
    }

    if (path.length === 1) {
      const s = currentSystem();
      if (s.structure_note_ar) noteEl.textContent = s.structure_note_ar;
      (s.tracks || []).forEach(function (t) {
        listEl.appendChild(row(t.name_ar, (t.subjects || []).length + ' مواد',
          function () { path = [s.system, t.track]; render(); }));
      });
      return;
    }

    if (path.length === 2) {
      const t = currentTrack();
      (t.subjects || []).forEach(function (sub) {
        const nm = (sub.subject && sub.subject.name_ar) || '—';
        const units = sub.units || [];
        const lessons = units.reduce(function (a, u) { return a + (u.lessons || []).length; }, 0);
        const tag = sub.status === 'unconfirmed' ? 'لسه مش جاهز'
          : (lessons ? lessons + ' درس' : (units.length ? units.length + ' وحدة' : ''));
        listEl.appendChild(row(nm,
          sub.status === 'unconfirmed' ? 'المنهج بيتجمع دلوقتي'
            : (lessons ? units.length + ' وحدة' : (units.length ? 'الكتاب واقف عند الفصول' : '')),
          function () { path = [t.track ? path[0] : path[0], path[1], nm]; render(); },
          { off: sub.status === 'unconfirmed', tag: tag }));
      });
      return;
    }

    const sub = currentSubject();
    if (!sub) { path = path.slice(0, 2); return render(); }
    const book = sub.book || {};
    if (book.url) {
      bookEl.classList.remove('hidden');
      bookEl.href = book.url;
      bookEl.textContent = 'كتاب الوزارة: ' + (book.title_ar || 'PDF');
    }
    (sub.units || []).forEach(function (u) {
      listEl.appendChild(el('div', 'pk-unit', u.name || ''));
      const lessons = u.lessons || [];
      if (!lessons.length) {
        /* the book stops at chapter level here: offer the chapter itself */
        listEl.appendChild(row('اشرح الوحدة دي كلها', null, function () {
          start(u.name, sub);
        }, { tag: 'وحدة' }));
        return;
      }
      lessons.forEach(function (l) {
        listEl.appendChild(row(l, null, function () { start(l, sub); }));
      });
    });
  }

  function start(lessonTitle, sub) {
    close();
    const s = currentSystem(), t = currentTrack();
    B.lesson.runLesson(lessonTitle, {
      subject: (sub.subject && sub.subject.name_ar) || '',
      track: (t && t.name_ar) || '',
      system: (s && s.name_ar) || ''
    });
  }

  function back() {
    if (!path.length) return close();
    path = path.slice(0, -1);
    render();
  }

  document.getElementById('btn-curriculum').addEventListener('click', function (e) {
    e.stopPropagation();
    if (sheet.classList.contains('hidden')) open(); else close();
  });
  document.getElementById('pk-close').addEventListener('click', close);
  document.getElementById('pk-back').addEventListener('click', back);
  sheet.addEventListener('click', function (e) { if (e.target === sheet) close(); });
  window.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !sheet.classList.contains('hidden')) close();
  });
})();
