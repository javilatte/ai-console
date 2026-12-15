'use strict';
// Scheduled prompts. Shares `$`, `el`, `api` with app.js. Times are the server's (the runner's) clock, which is
// the one that decides when a run starts: the clock shown here is that one, not the phone's.

const sched = { data: null, editing: null, skew: 0, offsetMin: 0, tz: '', timer: null };

function tickClock() {
  const t = new Date(Date.now() + sched.skew + sched.offsetMin * 60000);
  const p = (n) => String(n).padStart(2, '0');
  const hm = `${p(t.getUTCHours())}:${p(t.getUTCMinutes())}`;
  $('sched-clock').textContent = `${hm} ${sched.tz}`;
  const big = el('div', 'clock', `${hm}:${p(t.getUTCSeconds())}`);
  big.append(el('small', null, `${sched.tz} · hora del servidor`));
  $('clock').replaceChildren(...big.childNodes);
}

function setClock(c) {
  sched.skew = c.epoch * 1000 - Date.now();
  const m = /^([+-])(\d\d)(\d\d)$/.exec(c.offset || '+0000');
  sched.offsetMin = m ? (m[1] === '-' ? -1 : 1) * (Number(m[2]) * 60 + Number(m[3])) : 0;
  sched.tz = c.tz || '';
  tickClock();
  if (!sched.timer) sched.timer = setInterval(() => { if (!$('sched').hidden) tickClock(); }, 1000);
}

async function loadSchedules() {
  try {
    sched.data = await api('/api/schedules');
  } catch (e) {
    $('sched-off').hidden = false;
    $('sched-off').textContent = e.message;
    $('btn-sched-new').disabled = true;
    $('sched-list').replaceChildren();
    return;
  }
  $('sched-off').hidden = !!sched.data.pdf;
  $('sched-off').textContent = 'No hay Chrome ni Chromium en este equipo: los informes se entregarán en HTML, sin PDF.';
  $('btn-sched-new').disabled = false;
  setClock(sched.data.clock);
  drawSchedules();
}

function daysLabel(days) {
  if (days.length === 7) return 'cada día';
  if (days.join() === '0,1,2,3,4') return 'de lunes a viernes';
  if (days.join() === '5,6') return 'fines de semana';
  return days.map((d) => sched.data.days[d]).join(', ');
}

function drawSchedules() {
  const host = $('sched-list');
  const { items } = sched.data;
  if (!items.length) {
    const box = el('div', 'know-empty');
    box.append(el('h2', null, 'Nada programado'), el('p', null, 'Programa un prompt a una hora, por ejemplo «a las 7:00 un PDF con las noticias más importantes del día». Claude lo hace solo y te deja el informe aquí.'));
    return host.replaceChildren(box);
  }
  host.replaceChildren(...items.map(card));
}

function card(it) {
  const box = el('article', 'sch');
  const h = el('h3', null, it.name);
  if (!it.enabled) h.append(el('span', 'off', 'en pausa'));
  box.append(h, el('p', 'when', `${it.time} · ${daysLabel(it.days)}${it.project ? ' · ' + it.project : ''} · ${it.keep ? 'guarda ' + it.keep + ' d' : 'guarda siempre'}${it.artifact ? ' · republica «' + it.artifact + '»' : ''}`));
  if (it.running) box.append(el('p', 'res run', 'En marcha ahora. Míralo en Consolas.'));
  else if (it.last && it.last.status === 'ok') box.append(el('p', 'res ok', `Último informe: ${it.last.date} ${it.last.at}`));
  else if (it.last && it.last.status === 'error') box.append(el('p', 'res error', `Falló el ${it.last.date}: ${it.last.note}`));
  else if (it.last && it.last.status === 'skipped') box.append(el('p', 'res', `Se saltó el ${it.last.date}: ${it.last.note}`));
  const row = el('div', 'row');
  const list = el('div', 'files');
  list.hidden = true;
  if (it.last && it.last.status === 'ok') {
    const view = el('button', 'primary', 'Archivos');
    view.onclick = async () => {
      if (!list.hidden) return (list.hidden = true);
      view.disabled = true;
      try { fillFiles(list, it, (await api(`/api/schedules/files?id=${it.id}&date=${it.last.date}`)).files); } catch (e) { alert(e.message); }
      view.disabled = false;
      list.hidden = false;
    };
    row.append(view);
  }
  const run = el('button', null, 'Ejecutar ahora');
  run.disabled = it.running;
  run.onclick = async () => {
    run.disabled = true;
    try { await api('/api/schedules/run', { id: it.id }); } catch (e) { alert(e.message); }
    loadSchedules();
  };
  const edit = el('button', 'ghost', 'Editar');
  edit.onclick = () => openForm(it);
  const pause = el('button', 'ghost', it.enabled ? 'Pausar' : 'Reanudar');
  pause.onclick = async () => {
    const { id, name, prompt, time, days, project, account, model, pdf, keep } = it;
    await api('/api/schedules', { id, name, prompt, time, days, project, account, model, pdf, keep, enabled: !it.enabled });
    loadSchedules();
  };
  const del = el('button', 'ghost danger', 'Eliminar');
  del.onclick = async () => {
    if (!confirm(`¿Eliminar «${it.name}»? Los informes ya hechos se quedan en _propuestas/programadas/.`)) return;
    await api('/api/schedules/delete', { id: it.id });
    loadSchedules();
  };
  row.append(run, edit, pause, del);
  box.append(row, list);
  return box;
}

const OPEN_IN_TAB = new Set(['application/pdf', 'image/png', 'image/jpeg', 'image/gif', 'image/webp', 'text/plain']);
const IN_VIEWER = new Set(['text/html', 'image/svg+xml']);

function size(n) { return n < 1024 ? `${n} B` : n < 1048576 ? `${Math.round(n / 1024)} KB` : `${(n / 1048576).toFixed(1)} MB`; }

function fillFiles(host, it, files) {
  if (!files.length) return host.replaceChildren(el('p', 'dim', 'No quedan archivos de esa ejecución (no dejó ninguno o ya caducaron).'));
  host.replaceChildren(...files.map((f) => {
    const b = el('button', 'ghost file', `${f.name} · ${size(f.size)}`);
    b.onclick = () => openReport(it, f, b);
    return b;
  }));
}

// A page the model wrote must never run with this site's session: HTML and SVG open in an iframe with no
// permissions (no scripts, opaque origin); only types a browser shows without running code open in a tab; the rest download.
async function openReport(it, f, button) {
  button.disabled = true;
  try {
    const parts = [];
    let offset = 0;
    for (;;) {
      const r = await api(`/api/schedules/file?id=${it.id}&date=${it.last.date}&name=${encodeURIComponent(f.name)}&offset=${offset}`);
      const bin = atob(r.data);
      parts.push(Uint8Array.from(bin, (c) => c.charCodeAt(0)));
      offset += bin.length;
      if (r.done) break;
    }
    if (IN_VIEWER.has(f.type)) {
      const url = URL.createObjectURL(new Blob(parts, { type: f.type }));
      const frame = $('view-frame');
      frame.setAttribute('sandbox', '');
      frame.src = url;
      $('view-name').textContent = f.name;
      $('dlg-view').showModal();
      $('dlg-view').addEventListener('close', () => { frame.src = 'about:blank'; URL.revokeObjectURL(url); }, { once: true });
      return;
    }
    const safe = OPEN_IN_TAB.has(f.type);
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob(parts, { type: safe ? f.type : 'application/octet-stream' }));
    if (safe) { a.target = '_blank'; a.rel = 'noopener'; } else a.download = f.name;
    a.click();
  } catch (e) {
    alert(e.message);
  } finally {
    button.disabled = false;
  }
}

function openForm(it) {
  sched.editing = it || null;
  $('s-title').textContent = it ? 'Editar programación' : 'Nueva programación';
  $('s-err').textContent = '';
  $('s-name').value = it ? it.name : '';
  $('s-prompt').value = it ? it.prompt : '';
  $('s-time').value = it ? it.time : '07:00';
  $('s-pdf').checked = it ? it.pdf : true;
  $('s-keep').value = String(it ? it.keep : 7);
  if ($('s-keep').value === '') $('s-keep').add(new Option(`${it.keep} días`, String(it.keep)), null), $('s-keep').value = String(it.keep);
  const days = it ? it.days : [0, 1, 2, 3, 4, 5, 6];
  $('s-days').replaceChildren(...sched.data.days.map((label, i) => {
    const l = el('label');
    const box = el('input');
    box.type = 'checkbox';
    box.value = i;
    box.checked = days.includes(i);
    l.append(box, el('span', null, label));
    return l;
  }));
  api('/api/consoles/options').then((o) => {
    $('s-project').replaceChildren(new Option('Sin proyecto (general)', ''), ...o.projects.map((s) => new Option(s, s)));
    $('s-account').replaceChildren(...o.accounts.map((a) => new Option((a.label || a.name) + (a.logged_in ? '' : ' (sin sesión)'), a.name)));
    if (it) { $('s-project').value = it.project; $('s-account').value = it.account; }
  }).catch((e) => { $('s-err').textContent = e.message; });
  // only artifacts that are published and marked to be republished by themselves can be a target
  $('s-art').replaceChildren(new Option('Ninguno', ''));
  $('s-art-hint').hidden = true;
  api('/api/artifacts').then((r) => {
    for (const a of r.items.filter((x) => x.auto && x.published || (it && x.slug === it.artifact))) $('s-art').add(new Option(`${a.title || a.slug} (${a.visibility === 'publico' ? 'público' : a.visibility === 'login' ? 'con login' : 'enlace privado'})`, a.slug));
    $('s-art').value = it && it.artifact ? it.artifact : '';
    $('s-art-hint').hidden = !$('s-art').value;
  }).catch(() => { /* artifacts are optional: the form still works */ });
  $('dlg-sched').showModal();
}
$('s-art').onchange = () => { $('s-art-hint').hidden = !$('s-art').value; };

$('btn-sched-new').onclick = () => openForm(null);
$('btn-menu4').onclick = () => document.body.classList.toggle('menu');
$('form-sched').addEventListener('submit', async (ev) => {
  if (ev.submitter && ev.submitter.value !== 'save') return;
  ev.preventDefault();
  $('s-err').textContent = '';
  const days = [...$('s-days').querySelectorAll('input')].filter((b) => b.checked).map((b) => Number(b.value));
  const it = sched.editing;
  try {
    await api('/api/schedules', { id: it ? it.id : undefined, name: $('s-name').value, prompt: $('s-prompt').value, time: $('s-time').value, days, project: $('s-project').value, account: $('s-account').value || 'default', model: it ? it.model : '', pdf: $('s-pdf').checked, artifact: $('s-art').value, keep: Number($('s-keep').value), enabled: it ? it.enabled : true });
    $('dlg-sched').close();
    loadSchedules();
  } catch (e) {
    $('s-err').textContent = e.message;
  }
});

// a run that finishes while the page is open shows up without reloading
setInterval(() => { if (!document.hidden && !$('sched').hidden) loadSchedules(); }, 20000);
