'use strict';
// A three-character tag with a colour, shown in the top bar of every screen and in the tab title, so several windows
// (for example the deployed one for personal things and the local one for work) are told apart at a glance.
// It is kept in this browser only: every instance has its own address, so each one keeps its own tag.
(function () {
  const KEY = 'idtag';
  const BASE = 'AI Console';
  const COLORS = [
    ['pink', 'Rosa'], ['red', 'Rojo'], ['orange', 'Naranja'], ['yellow', 'Amarillo'], ['green', 'Verde'],
    ['teal', 'Turquesa'], ['blue', 'Azul'], ['purple', 'Violeta'], ['gray', 'Gris'],
  ];
  const TEXT_RE = /^[A-Z0-9]{1,3}$/;
  const $ = (id) => document.getElementById(id);
  let draft = 'blue';

  function read() {
    try {
      const v = JSON.parse(localStorage.getItem(KEY));
      if (v && TEXT_RE.test(v.t) && COLORS.some((c) => c[0] === v.c)) return v;
    } catch (e) {
      /* no tag, or unreadable */
    }
    return null;
  }

  function paint() {
    const tag = read();
    for (const el of document.querySelectorAll('.idtag[title]')) {
      el.hidden = !tag;
      if (tag) {
        el.textContent = tag.t;
        el.dataset.c = tag.c;
      }
    }
    // keep the "(2) " count the consoles put in front of the title
    const count = (document.title.match(/^\(\d+\) /) || [''])[0];
    document.title = count + (tag ? `${tag.t} · ${BASE}` : BASE);
  }

  function select(color) {
    draft = color;
    for (const b of $('idt-colors').children) b.setAttribute('aria-checked', String(b.dataset.c === color));
    preview();
  }
  function preview() {
    const p = $('idt-preview');
    p.textContent = $('idt-text').value || '···';
    p.dataset.c = draft;
  }

  for (const [c, name] of COLORS) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'swatch';
    b.dataset.c = c;
    b.setAttribute('role', 'radio');
    b.setAttribute('aria-label', name);
    b.title = name;
    b.onclick = () => select(c);
    $('idt-colors').append(b);
  }

  function open() {
    $('plus-menu').hidden = true;
    const tag = read();
    $('idt-text').value = tag ? tag.t : '';
    $('idt-clear').hidden = !tag;
    select(tag ? tag.c : 'blue');
    $('dlg-idtag').showModal();
    $('idt-text').focus();
  }

  $('idt-text').oninput = () => {
    const v = $('idt-text').value.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 3);
    $('idt-text').value = v;
    preview();
  };
  $('idt-save').onclick = () => {
    const t = $('idt-text').value;
    if (!TEXT_RE.test(t)) {
      $('idt-text').focus();
      return;
    }
    try {
      localStorage.setItem(KEY, JSON.stringify({ t, c: draft }));
    } catch (e) {
      /* storage blocked: the tag lasts until reload */
    }
    paint();
    $('dlg-idtag').close();
  };
  $('idt-clear').onclick = () => {
    try {
      localStorage.removeItem(KEY);
    } catch (e) {
      /* nothing to remove */
    }
    paint();
    $('dlg-idtag').close();
  };
  $('btn-idtag').onclick = open;
  for (const el of document.querySelectorAll('.idtag[title]')) el.onclick = open;
  paint();
})();
