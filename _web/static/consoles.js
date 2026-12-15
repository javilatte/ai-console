'use strict';
// Consoles view. Shares `$`, `el`, `api`, `state` with app.js. The terminal is xterm.js; the bytes
// travel over a WebSocket to a tmux session on the server (see _web/consoles.py).

const cons = { project: null, list: [], active: null, term: null, fit: null, ws: null, ctrl: false, tries: 0, opts: null, off: false };

function setMode(mode) {
  try { localStorage.setItem('mode', mode); } catch (_) { /* private mode */ }
  const files = mode === 'files', consoles = mode === 'cons', know = mode === 'know', sched = mode === 'sched', artm = mode === 'art';
  $('mode-files').classList.toggle('on', files);
  $('mode-cons').classList.toggle('on', consoles);
  $('mode-know').classList.toggle('on', know);
  $('mode-sched').classList.toggle('on', sched);
  $('sched').hidden = !sched;
  $('art').hidden = !artm;
  $('art-side').hidden = !artm;
  $('mode-art').classList.toggle('on', artm);
  $('sched-side').hidden = !sched;
  if (files && typeof refreshProposals === 'function') refreshProposals();
  $('tree').hidden = !files;
  $('cons-list').hidden = !consoles;
  $('main').hidden = !files;
  $('cons').hidden = !consoles;
  $('know').hidden = !know;
  $('know-side').hidden = !know;
  if (consoles) loadConsoles();
  if (know) {
    document.body.classList.remove('menu');
    loadKnowledge();
  }
  if (sched) {
    document.body.classList.remove('menu');
    loadSchedules();
  }
  if (artm) {
    document.body.classList.remove('menu');
    loadArtifacts();
  }
}
$('mode-files').onclick = () => setMode('files');
$('mode-cons').onclick = () => setMode('cons');
$('mode-know').onclick = () => setMode('know');
$('mode-sched').onclick = () => setMode('sched');
$('mode-art').onclick = () => setMode('art');
$('btn-menu2').onclick = () => document.body.classList.toggle('menu');

async function loadConsoles() {
  try {
    const { consoles } = await api('/api/consoles');
    cons.list = consoles;
    cons.off = false;
    $('cons-off').hidden = true;
    $('btn-cons-new').disabled = false;
  } catch (e) {
    cons.off = true;
    cons.list = [];
    $('cons-off').hidden = false;
    $('cons-off').textContent = e.message;
    $('btn-cons-new').disabled = true;
  }
  const box = $('cons-list');
  box.replaceChildren();
  if (!cons.off) {
    const add = el('button', 'row-new', '+ Nueva consola');
    add.type = 'button';
    add.onclick = () => openNewConsole();
    box.append(add);
  }
  for (const c of cons.list) {
    const row = el('div', 'node' + (c.id === cons.active ? ' on' : ''));
    const waits = c.waiting && c.id !== cons.active;
    row.append(el('span', 'dot' + (c.alive ? '' : ' dead') + (waits ? ' wait' : '')), el('span', 'ttl', c.title), el('span', 'sub', [c.project || 'General', c.engine === 'local' ? 'local' : c.account && c.account !== 'default' ? c.account : '', c.model || ''].filter(Boolean).join(' · ')));
    if (waits) row.append(el('span', 'badge', 'Te espera'));
    const x = el('button', 'row-x', '×');
    x.type = 'button';
    x.title = x.ariaLabel = `Cerrar «${c.title}»`;
    x.onclick = (ev) => { ev.stopPropagation(); closeConsole(c.id, c.title); };
    row.append(x);
    row.onclick = () => openConsole(c.id, c.title);
    box.append(row);
  }
  if (!cons.list.length && !cons.off) box.append(el('p', 'dim', 'Aún no hay consolas.'));
  const n = cons.list.filter((c) => c.waiting && c.id !== cons.active).length;
  $('mode-cons').classList.toggle('alert', n > 0);
  document.title = (n ? `(${n}) ` : '') + document.title.replace(/^\(\d+\) /, '');
}

// keeps the list (and the tab badge) fresh while the page is open, so a console that asks something shows up
setInterval(() => { if (!document.hidden && !cons.off) loadConsoles(); }, 6000);

// On a phone the grid never changes size: the on-screen keyboard and the browser bars only change how much of it
// shows (the view follows the cursor). Resizing the grid with them made the program inside repaint half-way,
// which left garbled text. The font is sized once so FIXED.cols columns fill the screen width.
const FIXED = { cols: 60, rows: 36 };
const fixedGrid = () => cons.fixed;

function glyphRatio() {
  const g = document.createElement('canvas').getContext('2d');
  g.font = '100px ui-monospace, "SF Mono", Menlo, Consolas, monospace';
  return g.measureText('M').width / 100 || 0.6;
}

function fitFixed() {
  const wrap = $('term-wrap');
  const avail = wrap.clientWidth - 14;
  if (avail <= 0) return;
  let fs = Math.max(8, Math.min(16, Math.floor(avail / (FIXED.cols * glyphRatio()))));
  const apply = () => { if (cons.term.options.fontSize !== fs) cons.term.options.fontSize = fs; };
  apply();
  if (cons.term.cols !== FIXED.cols || cons.term.rows !== FIXED.rows) cons.term.resize(FIXED.cols, FIXED.rows);
  const screen = $('term').querySelector('.xterm-screen');
  while (screen && screen.offsetWidth > avail && fs > 8) { fs -= 1; apply(); }
  followCursor();
}

function gridSize() {
  if (fixedGrid()) return { cols: FIXED.cols, rows: FIXED.rows };
  return cons.fit.proposeDimensions() || {};
}

function layoutTerm() {
  if (fixedGrid()) fitFixed();
  else cons.fit.fit();
}

let followQueued = false;
function followCursor() {
  if (!fixedGrid() || followQueued) return;
  followQueued = true;
  requestAnimationFrame(() => {
    followQueued = false;
    const wrap = $('term-scroll'), screen = $('term').querySelector('.xterm-screen');
    if (!screen || !cons.term) return;
    const cell = screen.offsetHeight / cons.term.rows;
    const top = $('term').offsetTop + cons.term.buffer.active.cursorY * cell;
    const bottom = top + 2 * cell;  // the cursor row and one more under it
    if (bottom > wrap.scrollTop + wrap.clientHeight) wrap.scrollTop = bottom - wrap.clientHeight;
    else if (top < wrap.scrollTop) wrap.scrollTop = Math.max(0, top - cell);
  });
}

function ensureTerm() {
  if (cons.term) return;
  cons.fixed = window.innerWidth < 760;
  document.body.classList.toggle('fixed-grid', cons.fixed);
  cons.term = new Terminal({ fontSize: window.innerWidth < 760 ? 12 : 14, cursorBlink: true, scrollback: 5000, fontFamily: 'ui-monospace, "SF Mono", Menlo, Consolas, monospace', theme: { background: '#0b0b0d' }, allowProposedApi: true });
  cons.fit = new FitAddon.FitAddon();
  cons.term.loadAddon(cons.fit);
  cons.term.loadAddon(new Unicode11Addon.Unicode11Addon());
  cons.term.unicode.activeVersion = '11';
  cons.term.open($('term'));
  cons.term.registerLinkProvider({ provideLinks: (y, cb) => cb(findLinks(y)) });
  cons.term.onData((d) => {
    if (cons.ctrl && d.length === 1) {
      const c = d.toLowerCase().charCodeAt(0);
      if (c >= 97 && c <= 122) d = String.fromCharCode(c - 96);
      setCtrl(false);
    }
    send({ t: 'i', d });
  });
  touchScroll($('term'));
  if (fixedGrid()) {
    // the grid stays put: only the font follows the screen width (rotation), and the view follows the cursor
    cons.term.onWriteParsed(followCursor);
    cons.term.onCursorMove(followCursor);
    let t = null;
    const settle = () => { clearTimeout(t); t = setTimeout(() => { if (!$('cons').hidden) fitFixed(); }, 150); };
    window.addEventListener('resize', settle);
    if (window.visualViewport) window.visualViewport.addEventListener('resize', settle);
    new ResizeObserver(settle).observe($('term-wrap'));
    return;
  }
  // desktop: the visible area changes with the window, so refit the grid. One refit once the size stops changing.
  let refitTimer = null;
  const refit = () => {
    clearTimeout(refitTimer);
    refitTimer = setTimeout(() => {
      if ($('cons').hidden || !cons.active) return;
      const before = `${cons.term.cols}x${cons.term.rows}`;
      cons.fit.fit();
      if (`${cons.term.cols}x${cons.term.rows}` === before) return;
      send({ t: 'r', c: cons.term.cols, r: cons.term.rows });
    }, 200);
  };
  window.addEventListener('resize', refit);
  if (window.visualViewport) window.visualViewport.addEventListener('resize', refit);
  new ResizeObserver(refit).observe($('term'));
}

// Touch screens fire no wheel events, so a finger drag is turned into the mouse-wheel sequences
// tmux (mouse on) already understands: it enters copy mode and scrolls its history.
function touchScroll(box) {
  let y = null, acc = 0;
  box.addEventListener('touchstart', (e) => { y = e.touches.length === 1 ? e.touches[0].clientY : null; acc = 0; }, { passive: true });
  box.addEventListener('touchmove', (e) => {
    if (y === null || e.touches.length !== 1) return;
    e.preventDefault();
    const line = Math.max(8, box.clientHeight / (cons.term.rows || 24));
    const now = e.touches[0].clientY;
    acc += now - y;
    y = now;
    const n = Math.trunc(acc / line);
    if (!n) return;
    acc -= n * line;
    // finger down = look at older output = wheel up (64); finger up = wheel down (65)
    send({ t: 'i', d: `\x1b[<${n > 0 ? 64 : 65};1;1M`.repeat(Math.min(Math.abs(n), 10)) });
  }, { passive: false });
  box.addEventListener('touchend', () => { y = null; }, { passive: true });
}

function send(msg) {
  if (cons.ws && cons.ws.readyState === 1) cons.ws.send(JSON.stringify(msg));
}

function setCtrl(on) {
  cons.ctrl = on;
  $('key-ctrl').classList.toggle('on', on);
}

async function openConsole(id, title, keepTries) {
  ensureTerm();
  closeSocket();
  cons.active = id;
  cons.project = (cons.list.find((x) => x.id === id) || {}).project || null;
  if (!keepTries) cons.tries = 0;
  $('term-empty').hidden = true;
  $('term-lost').hidden = true;
  $('keys').hidden = false;
  setConsActions(true);
  if (title) $('cons-title').textContent = title;
  document.body.classList.remove('menu');
  cons.term.reset();
  layoutTerm();
  let ticket;
  try {
    ticket = (await api(`/api/consoles/${id}/ticket`, {})).ticket;
  } catch (e) {
    return lost(e.message, false);
  }
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  const ws = new WebSocket(`${proto}//${location.host}/api/consoles/${id}/ws?ticket=${encodeURIComponent(ticket)}&cols=${cons.term.cols}&rows=${cons.term.rows}`);
  ws.binaryType = 'arraybuffer';
  cons.ws = ws;
  ws.onopen = () => {
    cons.tries = 0;
    cons.term.focus();
    send({ t: 'r', c: cons.term.cols, r: cons.term.rows });
  };
  ws.onmessage = (ev) => cons.term.write(new Uint8Array(ev.data));
  ws.onclose = (ev) => {
    if (cons.ws !== ws) return;
    if (ev.code === 1000) return lost('La consola terminó. Puedes cerrarla o abrir otra.', false);
    if (ev.code === 4401) return showLogin('La sesión caducó.');
    if (cons.tries < 4 && !document.hidden) {
      cons.tries += 1;
      setTimeout(() => cons.active === id && openConsole(id, null, true), 600 * cons.tries);
    } else lost('Conexión perdida.', true);
  };
}

function closeSocket() {
  const ws = cons.ws;
  cons.ws = null;
  if (ws) ws.close();
}

function lost(msg, canRetry) {
  $('term-lost-msg').textContent = msg;
  $('btn-reconnect').hidden = !canRetry;
  $('term-lost').hidden = false;
}
$('btn-reconnect').onclick = () => cons.active && openConsole(cons.active, null);

// Closing ends whatever the console is doing, so it always asks first (from the bar menu or from the list).
async function closeConsole(id, title) {
  if (!id || !confirm(`¿Cerrar «${title || 'esta consola'}»? Se acaba lo que esté haciendo y no se puede recuperar.`)) return;
  if (id === cons.active) {
    closeSocket();
    cons.active = null;
    $('term-empty').hidden = false;
    $('term-lost').hidden = true;
    $('keys').hidden = true;
    setConsActions(false);
    $('cons-title').textContent = 'Consolas';
    cons.term.reset();
  }
  try {
    await api(`/api/consoles/${id}/close`, {});
  } catch (e) {
    /* already gone */
  }
  loadConsoles();
}
$('btn-cons-close').onclick = () => {
  const c = cons.list.find((x) => x.id === cons.active);
  closeConsole(cons.active, c ? c.title : $('cons-title').textContent);
};

// the actions of the open console live in one "..." menu
function setConsActions(open) {
  $('btn-cons-close').hidden = !open;
  $('btn-cons-files').hidden = !open;
  $('cons-menu-sep').hidden = !open;
  $('btn-cons-deploy').hidden = true;
  if (open && cons.project) showDeploy(cons.project);
}
function closeConsMenu() {
  $('cons-menu').hidden = true;
  $('btn-cons-more').setAttribute('aria-expanded', 'false');
}
$('btn-cons-more').onclick = (ev) => {
  ev.stopPropagation();
  const open = $('cons-menu').hidden;
  $('cons-menu').hidden = !open;
  $('btn-cons-more').setAttribute('aria-expanded', String(open));
  if (open) $('cons-menu').querySelector('button:not([hidden])').focus();
};
$('cons-menu').addEventListener('click', closeConsMenu);
document.addEventListener('click', (ev) => {
  if (!$('cons-menu').hidden && !ev.target.closest('.menu-wrap')) closeConsMenu();
});
document.addEventListener('keydown', (ev) => {
  if (ev.key === 'Escape' && !$('cons-menu').hidden) {
    closeConsMenu();
    $('btn-cons-more').focus();
  }
});

async function openNewConsole(preselect) {
  $('c-err').textContent = '';
  try {
    cons.opts = await api('/api/consoles/options');
  } catch (e) {
    $('c-err').textContent = e.message;
    return;
  }
  const p = $('c-project');
  p.replaceChildren(new Option('Sin proyecto (general)', ''), ...cons.opts.projects.map((s) => new Option(s, s)));
  if (preselect && cons.opts.projects.includes(preselect)) p.value = preselect;
  const showTools = () => {
    const t = (cons.opts.tools || {})[p.value];
    const names = { node: 'Node', deno: 'Deno', bun: 'Bun', java: 'Java/Android', c: 'C/C++', rust: 'Rust', go: 'Go', python: 'Python', ruby: 'Ruby', php: 'PHP', dotnet: '.NET' };
    const parts = [];
    if (!p.value) parts.push('Sin proyecto: Claude conoce tu forma de trabajar (Optimia, solo lectura) y deja lo que escriba en _propuestas. Elige un proyecto si quieres que edite su código.');
    if (t && t.found.length) parts.push('Herramientas dentro: ' + t.found.map((n) => (t.labels && t.labels[n]) || names[n] || n).join(', ') + '.');
    if (t && t.missing.length) parts.push('No están instaladas en este equipo: ' + t.missing.map((n) => names[n] || n).join(', ') + '.');
    $('c-tools').textContent = parts.join(' ');
  };
  p.onchange = showTools;
  showTools();
  $('c-engine').replaceChildren(...cons.opts.engines.map((e) => new Option(e.label, e.id)));
  fillAccounts();
  $('c-model').replaceChildren(...cons.opts.models.map((m) => new Option(m || 'El de la cuenta', m)));
  $('c-engine').onchange = showEngine;
  showEngine();
  $('dlg-console').showModal();
}
$('btn-cons-new').onclick = () => openNewConsole();

function fillAccounts(selected) {
  const sel = $('c-account');
  sel.replaceChildren(...cons.opts.accounts.map((a) => new Option((a.label || a.name) + (a.logged_in ? '' : ' (sin sesión)'), a.name)), new Option('+ Nueva cuenta…', '__new'));
  if (selected) sel.value = selected;
  sel.onchange = () => {
    $('c-account-new').hidden = sel.value !== '__new';
    if (sel.value === '__new') $('c-account-name').focus();
    showAccount();
  };
  $('c-account-new').hidden = true;
  showAccount();
}

$('c-account-make').onclick = async () => {
  $('c-err').textContent = '';
  try {
    const { name } = await api('/api/accounts', { name: $('c-account-name').value });
    cons.opts = await api('/api/consoles/options');
    $('c-account-name').value = '';
    fillAccounts(name);
  } catch (e) {
    $('c-err').textContent = e.message;
  }
};

function showAccount() {
  const a = cons.opts.accounts.find((x) => x.name === $('c-account').value);
  const pending = !!(a && !a.logged_in);
  $('c-account-hint').textContent = pending ? 'Esta cuenta aún no ha iniciado sesión. Inícialo aquí, o Claude te lo pedirá dentro de la consola.' : '';
  $('c-account-login').hidden = !pending || $('c-engine').value !== 'claude';
}

function showEngine() {
  const claude = $('c-engine').value === 'claude';
  $('c-account-row').hidden = !claude;
  $('c-model-row').hidden = !claude;
  $('c-account-hint').hidden = !claude;
  showAccount();
}

$('form-console').addEventListener('submit', async (ev) => {
  if (!ev.submitter || ev.submitter.value !== 'create') return;
  ev.preventDefault();
  try {
    const project = $('c-project').value;
    ensureTerm();
    const size = gridSize();
    const { id } = await api('/api/consoles', { project, engine: $('c-engine').value, title: $('c-title').value, account: $('c-account').value === '__new' ? 'default' : $('c-account').value, model: $('c-model').value, cols: size.cols, rows: size.rows });
    $('dlg-console').close();
    $('c-title').value = '';
    await loadConsoles();
    const c = cons.list.find((x) => x.id === id);
    openConsole(id, c ? c.title : project || 'General');
  } catch (e) {
    $('c-err').textContent = e.message;
  }
});

const KEYS = { esc: '\x1b', tab: '\t', up: '\x1b[A', down: '\x1b[B', right: '\x1b[C', left: '\x1b[D', 'c-c': '\x03', 'c-d': '\x04', enter: '\r', pgup: '\x1b[5~', pgdn: '\x1b[6~' };
$('keys').addEventListener('click', (ev) => {
  const k = ev.target.dataset && ev.target.dataset.k;
  if (!k) return;
  if (k === 'ctrl') return setCtrl(!cons.ctrl);
  send({ t: 'i', d: KEYS[k] });
  cons.term.focus();
});

document.addEventListener('visibilitychange', () => {
  if (!document.hidden && cons.active && (!cons.ws || cons.ws.readyState > 1) && !$('cons').hidden) openConsole(cons.active, null);
});

$('c-account-name').addEventListener('keydown', (ev) => {
  if (ev.key === 'Enter') {
    ev.preventDefault();
    $('c-account-make').click();
  }
});

// A console that opens with a fixed guide (see GUIDES in consoles.py). Account and model are the defaults.
async function startGuide(guide, project, topic, title) {
  try {
    cons.opts = await api('/api/consoles/options');
    setMode('cons');
    const account = (cons.opts.accounts[0] || {}).name || 'default';
    ensureTerm();
    const size = gridSize();
    const { id } = await api('/api/consoles', { project: project || '', engine: 'claude', title, account, model: '', cols: size.cols, rows: size.rows, guide, topic: topic || '' });
    await loadConsoles();
    openConsole(id, title);
  } catch (e) {
    setMode('cons');
    $('cons-off').hidden = false;
    $('cons-off').textContent = e.message;
  }
}
function teachConcept(id, title) {
  return startGuide('ensename', '', id, 'Enséñame: ' + title.slice(0, 40));
}
$('btn-prefs').onclick = () => startGuide('preferencias', '', '', 'Cómo trabajo');

$('btn-theme').textContent = 'Tema: ' + themeLabel();
$('btn-theme').onclick = () => {
  $('btn-theme').textContent = 'Tema: ' + cycleTheme();
};

// ---- the "+" menu: every way to create something, in one place ----
function closePlusMenu() {
  $('plus-menu').hidden = true;
  $('btn-plus').setAttribute('aria-expanded', 'false');
}
$('btn-plus').onclick = (ev) => {
  ev.stopPropagation();
  const open = $('plus-menu').hidden;
  $('plus-menu').hidden = !open;
  $('btn-plus').setAttribute('aria-expanded', String(open));
  if (open) $('plus-menu').querySelector('button').focus();
};
$('plus-menu').addEventListener('click', closePlusMenu);
document.addEventListener('click', (ev) => {
  if (!$('plus-menu').hidden && !ev.target.closest('.menu-wrap')) closePlusMenu();
});
document.addEventListener('keydown', (ev) => {
  if (ev.key === 'Escape' && !$('plus-menu').hidden) {
    closePlusMenu();
    $('btn-plus').focus();
  }
});
$('m-console').onclick = () => {
  setMode('cons');
  openNewConsole();
};

// ---------- from the console to its files ----------
// Files named in the terminal become links. "/optimia/x" is the workspace; "/work/<slug>/x" and bare
// relative names are the console's project repository (read-only view); the rest are tried in the workspace.
const FILE_RE = /[\w@.\/-]+\.(?:md|toml|json|ya?ml|txt|py|js|ts|kt|kts|java|sh|css|html|gradle|xml|swift|rs|go|c|h|cpp)\b/g;

function targetOf(token) {
  let m = token.match(/^\/optimia\/(.+)$/);
  if (m) return m[1];
  m = token.match(/^\/work\/([a-z0-9-]+)\/(.+)$/);
  if (m) return '@' + m[1] + '/' + m[2];
  if (token.startsWith('/') || token.includes('..')) return null;
  token = token.replace(/^\.\//, '');
  if (cons.project && !/^(_propuestas|proyectos|memoria|aprendizaje|flujos|agentes|asistentes|skills|_[a-z]+)\//.test(token)) return '@' + cons.project + '/' + token;
  return token;
}

// A URL longer than the screen is cut into rows. tmux repaints each row on its own, so xterm does not
// mark them as wrapped: a row filled to the last column followed by a row that starts with text is read as
// the same line.
const URL_RE = /https?:\/\/[^\s<>"'`]+/g;
function urlLinks(y) {
  const buf = cons.term.buffer.active, cols = cons.term.cols;
  const full = (l) => l && l.getCell(cols - 1) && l.getCell(cols - 1).getChars() !== '';
  const starts = (l) => l && l.getCell(0) && l.getCell(0).getChars() !== '';
  const joined = (i) => { const l = buf.getLine(i); return l && i > 0 && (l.isWrapped || (full(buf.getLine(i - 1)) && starts(l))); };
  let top = y - 1;
  while (top > 0 && joined(top)) top--;
  const rows = [];
  for (let i = top; buf.getLine(i) && (i === top || joined(i)); i++) rows.push(buf.getLine(i).translateToString(false));
  const out = [];
  for (const m of rows.join('').matchAll(URL_RE)) {
    const url = m[0].replace(/[.,;:)\]]+$/, '');
    const a = m.index, b = m.index + url.length - 1;
    const r1 = top + Math.floor(a / cols), r2 = top + Math.floor(b / cols);
    if (y - 1 < r1 || y - 1 > r2) continue;
    out.push({
      range: { start: { x: (a % cols) + 1, y: r1 + 1 }, end: { x: (b % cols) + 1, y: r2 + 1 } },
      text: url,
      activate: () => window.open(url, '_blank', 'noopener,noreferrer'),
    });
  }
  return out;
}

function findLinks(y) {
  const line = cons.term.buffer.active.getLine(y - 1);
  if (!line) return [];
  const text = line.translateToString(true), out = urlLinks(y);
  for (const m of text.matchAll(FILE_RE)) {
    const target = targetOf(m[0]);
    if (!target) continue;
    out.push({
      range: { start: { x: m.index + 1, y }, end: { x: m.index + m[0].length, y } },
      text: m[0],
      activate: () => openFromConsole(target),
    });
  }
  return out;
}

async function openFromConsole(target) {
  const repo = target.startsWith('@') ? target.slice(1).split('/')[0] : null;
  try {
    await api('/api/file?path=' + encodeURIComponent(target));
  } catch (e) {
    return alert('No puedo abrir ' + target + ': ' + (e.status === 404 ? 'no existe (todavía) o está fuera de lo que se puede ver.' : e.message));
  }
  document.body.classList.remove('menu');
  await showRepo(repo, target);
}

$('btn-cons-files').onclick = () => showRepo(cons.project, null);
