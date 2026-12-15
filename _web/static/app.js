'use strict';
// AI Console front end. No build step, no dependencies. Text goes into the page with
// textContent only, never innerHTML, so a file's content cannot run as script.

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
};

let csrf = '';

async function api(path, body, method) {
  const opts = { headers: {} };
  if (body !== undefined) {
    opts.method = method || 'POST';
    opts.headers['Content-Type'] = 'application/json';
    opts.headers['X-CSRF'] = csrf;
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && path !== '/api/login') showLogin();
  if (!res.ok) throw Object.assign(new Error(data.error || res.statusText), { status: res.status, data });
  return data;
}

const state = { repo: null, internal: localStorage.getItem('internal') === '1', file: null, base: null, dirty: false, editable: false, preview: false, open: new Set() };

// ---------- tree ----------
async function loadDir(dir, into, depth) {
  const { entries } = await api('/api/tree?dir=' + encodeURIComponent(dir));
  into.replaceChildren();
  for (const e of entries) {
    if (depth === 0 && !state.repo && !state.internal && /^[_.]/.test(e.name)) continue;  // system folders stay out of the way
    const row = el('div', 'node' + (e.type === 'file' && !e.editable ? ' ro' : ''));
    row.append(el('span', 'tw', e.type === 'dir' ? '▶' : ''), el('span', null, e.name));
    row.title = e.path;
    const slug = e.type === 'dir' && !state.repo ? (e.path.match(/^proyectos\/([a-z0-9]+(?:-[a-z0-9]+)*)$/) || [])[1] : null;
    if (slug && slug !== 'empresa' && typeof openDeleteProject === 'function') {
      const del = el('button', 'row-del', 'Borrar');
      del.type = 'button';
      del.title = 'Borrar el proyecto «' + slug + '»';
      del.onclick = (ev) => {
        ev.stopPropagation();
        openDeleteProject(slug);
      };
      row.append(del);
    }
    row.dataset.path = e.path;
    into.append(row);
    if (e.type === 'dir') {
      const kids = el('div', 'kids');
      kids.hidden = true;
      into.append(kids);
      const toggle = async () => {
        const open = kids.hidden;
        kids.hidden = !open;
        row.classList.toggle('open', open);
        if (open) {
          state.open.add(e.path);
          if (!kids.childElementCount) await loadDir(e.path, kids, depth + 1);
        } else state.open.delete(e.path);
      };
      row.addEventListener('click', toggle);
      if (state.open.has(e.path)) toggle();
    } else {
      row.addEventListener('click', () => openFile(e.path));
    }
  }
  markCurrent();
}

function markCurrent() {
  document.querySelectorAll('.node').forEach((n) => n.classList.toggle('on', n.dataset.path === state.file));
}

// The tree shows the workspace, or (read-only) the repository of a project: paths "@slug/...".
async function loadRoot() {
  $('repo-bar').hidden = !state.repo;
  if (state.repo) $('repo-name').textContent = 'Repo: ' + state.repo;
  await loadDir(state.repo ? '@' + state.repo : '', $('tree'), 0);
}
async function showRepo(slug, file) {
  if (state.dirty && !confirm('Hay cambios sin guardar. ¿Descartarlos?')) return;
  state.dirty = false;
  state.repo = slug || null;
  state.open.clear();
  setMode('files');
  await loadRoot();
  if (file) openFile(file, true);
}
$('btn-repo-back').onclick = () => showRepo(null);

// ---------- editor ----------
function setBadge() {
  const b = $('badge');
  b.hidden = !state.file;
  b.className = 'badge' + (state.dirty ? ' dirty' : '');
  b.textContent = state.dirty ? 'Sin guardar' : state.editable ? 'Guardado' : 'Solo lectura';
  $('btn-save').disabled = !(state.editable && state.dirty);
}

function banner(text, info, action) {
  const b = $('banner');
  b.hidden = !text;
  b.className = 'banner' + (info ? ' info' : '');
  b.replaceChildren(document.createTextNode(text || ''));
  if (action) {
    const btn = el('button', 'ghost', action.label);
    btn.onclick = action.run;
    b.append(btn);
  }
}

async function openFile(path, force) {
  if (!force && state.dirty && !confirm('Hay cambios sin guardar. ¿Descartarlos?')) return;
  try {
    const f = await api('/api/file?path=' + encodeURIComponent(path));
    state.file = f.path;
    state.base = f.sha;
    state.editable = f.editable;
    state.dirty = false;
    $('editor').value = f.content;
    $('editor').readOnly = !f.editable;
    $('editor').hidden = false;
    $('empty').hidden = true;
    $('crumb').textContent = f.path;
    banner(f.third ? 'Es de un tercero y está fijada por hash: se lee, no se edita aquí.' : f.generated ? 'Se genera sola; no se edita.' : !f.editable ? 'Código o archivo que no se edita desde la web.' : '', true);
    const md = f.path.endsWith('.md');
    $('btn-preview').hidden = !md;
    setPreview(false);
    document.body.classList.remove('menu');
    markCurrent();
    setBadge();
  } catch (e) {
    banner(e.message);
  }
}

async function save() {
  if (!state.editable || !state.dirty) return;
  try {
    const r = await api('/api/file', { path: state.file, content: $('editor').value, base: state.base }, 'PUT');
    state.base = r.sha;
    state.dirty = false;
    banner(r.warning || '', !r.warning);
    setBadge();
    refreshChanges();
  } catch (e) {
    if (e.status === 409) {
      banner('El archivo cambió en disco (otra sincronización o un agente) desde que lo abriste.', false, { label: 'Cargar la versión del disco', run: () => openFile(state.file, true) });
    } else banner(e.message);
  }
}

$('editor').addEventListener('input', () => {
  state.dirty = true;
  setBadge();
});
$('btn-save').onclick = save;
addEventListener('keydown', (ev) => {
  if ((ev.ctrlKey || ev.metaKey) && ev.key === 's') {
    ev.preventDefault();
    save();
  }
});
addEventListener('beforeunload', (ev) => {
  if (state.dirty) ev.preventDefault();
});

// ---------- markdown preview (DOM only) ----------
function inline(parent, text) {
  const re = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\[[^\]]+\]\([^)\s]+\))|(\*[^*\s][^*]*\*)/g;
  let last = 0, mt;
  while ((mt = re.exec(text))) {
    if (mt.index > last) parent.append(text.slice(last, mt.index));
    const s = mt[0];
    if (mt[1]) parent.append(el('code', null, s.slice(1, -1)));
    else if (mt[2]) parent.append(el('strong', null, s.slice(2, -2)));
    else if (mt[4]) parent.append(el('em', null, s.slice(1, -1)));
    else {
      const lm = /\[([^\]]+)\]\(([^)\s]+)\)/.exec(s);
      const a = el('a', null, lm[1]);
      if (/^https?:\/\//.test(lm[2])) {
        a.href = lm[2];
        a.target = '_blank';
        a.rel = 'noopener noreferrer';
      } else if (!/^[a-z]+:/i.test(lm[2])) {
        const dir = state.file.includes('/') ? state.file.slice(0, state.file.lastIndexOf('/')) : '';
        const parts = (dir ? dir.split('/') : []).concat(lm[2].split('#')[0].split('/'));
        const out = [];
        for (const p of parts) p === '..' ? out.pop() : p && p !== '.' && out.push(p);
        a.addEventListener('click', () => openFile(out.join('/')));
      }
      parent.append(a);
    }
    last = mt.index + s.length;
  }
  if (last < text.length) parent.append(text.slice(last));
}

function renderMarkdown(src) {
  const root = document.createDocumentFragment();
  let lines = src.replace(/^---\n[\s\S]*?\n---\n?/, '').split('\n');
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    let mt;
    if (/^```/.test(line)) {
      const buf = [];
      i++;
      while (i < lines.length && !/^```/.test(lines[i])) buf.push(lines[i++]);
      i++;
      const pre = el('pre');
      pre.append(el('code', null, buf.join('\n')));
      root.append(pre);
    } else if ((mt = /^(#{1,3})\s+(.*)/.exec(line))) {
      const h = el('h' + mt[1].length);
      inline(h, mt[2]);
      root.append(h);
      i++;
    } else if (/^---+\s*$/.test(line)) {
      root.append(el('hr'));
      i++;
    } else if (/^>\s?/.test(line)) {
      const q = el('blockquote');
      const buf = [];
      while (i < lines.length && /^>\s?/.test(lines[i])) buf.push(lines[i++].replace(/^>\s?/, ''));
      inline(q, buf.join(' '));
      root.append(q);
    } else if (/^\s*([-*]|\d+\.)\s+/.test(line)) {
      const ordered = /^\s*\d+\./.test(line);
      const list = el(ordered ? 'ol' : 'ul');
      while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) {
        const li = el('li');
        inline(li, lines[i++].replace(/^\s*([-*]|\d+\.)\s+/, ''));
        list.append(li);
      }
      root.append(list);
    } else if (/^\|/.test(line)) {
      const rows = [];
      while (i < lines.length && /^\|/.test(lines[i])) rows.push(lines[i++]);
      const table = el('table');
      rows.filter((r) => !/^\|[\s:|-]+\|?\s*$/.test(r)).forEach((r, idx) => {
        const tr = el('tr');
        r.replace(/^\||\|\s*$/g, '').split('|').forEach((c) => {
          const cell = el(idx === 0 ? 'th' : 'td');
          inline(cell, c.trim());
          tr.append(cell);
        });
        table.append(tr);
      });
      root.append(table);
    } else if (!line.trim()) {
      i++;
    } else {
      const buf = [];
      while (i < lines.length && lines[i].trim() && !/^(#{1,3}\s|```|>|\s*([-*]|\d+\.)\s|\|)/.test(lines[i])) buf.push(lines[i++]);
      const p = el('p');
      inline(p, buf.join(' '));
      root.append(p);
    }
  }
  return root;
}

function setPreview(on) {
  state.preview = on;
  $('preview').hidden = !on;
  $('editor').hidden = on || !state.file;
  $('btn-preview').textContent = on ? 'Editar' : 'Vista previa';
  if (on) $('preview').replaceChildren(renderMarkdown($('editor').value));
}
$('btn-preview').onclick = () => setPreview(!state.preview);

// ---------- sync ----------
// "Sincronizar" commits what changed (the script writes the message), pulls and pushes. See _tools/sync.sh.
async function refreshChanges() {
  try {
    const s = await api('/api/git/status');
    const n = s.changes.length;
    $('sync-state').textContent = n ? `${n} ${n === 1 ? 'cambio' : 'cambios'} sin sincronizar` : s.hasRemote ? 'Todo sincronizado' : 'Todo guardado en este equipo';
    if (!s.hasRemote) $('sync-state').textContent += ' · sin remoto Git, no se copia a otros equipos';
    $('btn-sync').hidden = !s.hasRemote;
    $('btn-remote-setup').hidden = s.hasRemote;
    $('btn-sync').disabled = !s.hasRemote;
    $('btn-sync').title = s.hasRemote ? 'Guarda en Git y sincroniza con tus otros equipos' : 'Aún no hay remoto: ver _sync/portal-host-remoto.md';
  } catch (e) {
    $('sync-state').textContent = e.message;
  }
}

$('btn-sync').onclick = async () => {
  if (state.dirty && !confirm('Hay un archivo sin guardar que no se sincronizará. ¿Seguir?')) return;
  $('sync-out').textContent = 'Sincronizando…';
  try {
    const r = await api('/api/git/sync', {});
    $('sync-out').textContent = (r.ok ? '' : 'No se pudo: ') + r.output.split('\n').slice(-3).join(' · ');
  } catch (e) {
    $('sync-out').textContent = e.message;
  }
  refreshChanges();
};

// ---------- git remote ----------
async function openRemote() {
  $('remote-msg').textContent = '';
  try {
    $('remote-url').value = (await api('/api/git/remote')).url;
  } catch (e) {
    $('remote-msg').textContent = e.message;
  }
  $('dlg-remote').showModal();
}
$('btn-remote').onclick = openRemote;
$('btn-remote-setup').onclick = openRemote;
async function saveRemote(url) {
  $('remote-msg').classList.add('err');
  $('remote-msg').textContent = url ? 'Probando y enviando… puede tardar.' : '';
  $('btn-remote-save').disabled = $('btn-remote-clear').disabled = true;
  try {
    const r = await api('/api/git/remote', { url });
    $('remote-msg').textContent = r.message;
    $('remote-msg').classList.toggle('err', !r.ok);
    if (!url) $('remote-url').value = '';
  } catch (e) {
    $('remote-msg').textContent = e.message;
  }
  $('btn-remote-save').disabled = $('btn-remote-clear').disabled = false;
  refreshChanges();
}
$('btn-remote-save').onclick = () => saveRemote($('remote-url').value.trim());
$('btn-remote-clear').onclick = () => confirm('¿Quitar el remoto? Dejará de sincronizarse con otros equipos.') && saveRemote('');

// ---------- new file ----------
$('btn-new').onclick = () => {
  $('new-err').textContent = '';
  $('dlg-new').showModal();
};
$('form-new').addEventListener('submit', async (ev) => {
  const kind = ev.submitter && ev.submitter.value;
  if (kind !== 'file') return;
  ev.preventDefault();
  try {
    const r = await api('/api/new', { path: $('new-path').value.trim() });
    $('dlg-new').close();
    await loadRoot();
    openFile(r.path, true);
    refreshChanges();
  } catch (e) {
    $('new-err').textContent = e.message;
  }
});

$('btn-menu').onclick = () => document.body.classList.toggle('menu');

// ---------- login ----------
function showLogin(note) {
  $('app').hidden = true;
  $('login').hidden = false;
  $('l-pass').value = '';
  $('l-code').value = '';
  $('login-note').textContent = note || '';
  $('l-user').focus();
}

$('login-form').addEventListener('submit', async (ev) => {
  ev.preventDefault();
  $('login-err').textContent = '';
  try {
    const r = await api('/api/login', { user: $('l-user').value, password: $('l-pass').value, code: $('l-code').value });
    csrf = r.csrf;
    $('l-pass').value = '';
    $('l-code').value = '';
    enter();
  } catch (e) {
    $('login-err').textContent = e.message;
    $('l-code').value = '';
  }
});

$('btn-logout').onclick = async () => {
  if (state.dirty && !confirm('Hay cambios sin guardar. ¿Salir igualmente?')) return;
  state.dirty = false;
  try {
    await api('/api/logout', {});
  } catch (e) {
    /* the session is already gone */
  }
  csrf = '';
  showLogin('Sesión cerrada.');
};

// ---------- start ----------
async function enter() {
  // someone sent to the login by an artifact that needs a session goes back to it
  const next = new URLSearchParams(location.search).get('next');
  if (next && /^\/artifacts\/[A-Za-z0-9\/._-]*$/.test(next) && !next.includes('//')) { location.replace(next); return; }
  $('login').hidden = true;
  $('app').hidden = false;
  try {
    await loadRoot();
    refreshChanges();
    if (typeof refreshProposals === 'function') refreshProposals();
  } catch (e) {
    banner(e.message);
  }
  // back to the view you were in (a notification that opens a console decides its own view afterwards)
  const last = localStorage.getItem('mode');
  if (['cons', 'know', 'sched', 'art'].includes(last) && typeof setMode === 'function') setMode(last);
}

(async function start() {
  try {
    const s = await api('/api/session');
    if (s.authenticated) {
      csrf = s.csrf;
      enter();
    } else showLogin(s.setup ? 'Aún no hay usuarios. En el equipo, ejecuta: python3 -I _tools/portal-user.py add <usuario>' : undefined);
  } catch (e) {
    showLogin(e.message);
  }
})();

// ---------- system folders on/off ----------
function showInternalLabel() {
  $('btn-internal').textContent = state.internal ? 'Ocultar internos' : 'Mostrar internos';
}
$('btn-internal').onclick = () => {
  state.internal = !state.internal;
  localStorage.setItem('internal', state.internal ? '1' : '0');
  showInternalLabel();
  loadRoot();
};
showInternalLabel();

// ---- phone: close the drawer with a swipe, and keep the layout above the on-screen keyboard ----
(() => {
  const vv = window.visualViewport;
  if (vv) {
    // measure again while the keyboard and the browser bars are still sliding, and once more when they stop
    const fit = () => document.documentElement.style.setProperty('--vvh', `${Math.round(vv.height + vv.offsetTop)}px`);
    let timer = null;
    const settle = () => { fit(); clearTimeout(timer); timer = setTimeout(fit, 250); };
    vv.addEventListener('resize', settle);
    vv.addEventListener('scroll', settle);
    fit();
  }
  let x0 = null, y0 = 0;
  document.addEventListener('touchstart', (e) => { const t = e.touches[0]; x0 = e.touches.length === 1 ? t.clientX : null; y0 = t.clientY; }, { passive: true });
  document.addEventListener('touchend', (e) => {
    if (x0 === null) return;
    const t = e.changedTouches[0], dx = t.clientX - x0, dy = Math.abs(t.clientY - y0);
    const open = document.body.classList.contains('menu');
    if (open && dx < -60 && dy < 40) document.body.classList.remove('menu');
    else if (!open && x0 < 20 && dx > 70 && dy < 40 && window.innerWidth < 761) document.body.classList.add('menu');
    x0 = null;
  }, { passive: true });
  // a tap on the dimmed area closes the drawer
  document.addEventListener('click', (e) => {
    if (document.body.classList.contains('menu') && !e.target.closest('#side') && !e.target.closest('[id^="btn-menu"]')) document.body.classList.remove('menu');
  });
})();
