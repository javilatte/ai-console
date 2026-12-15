'use strict';
// Artifacts tab. Shares `$`, `el`, `api` with app.js. The store lives on the runner; this only asks it to change.
// An artifact is published from a folder a console prepared in _propuestas/artifacts/<name>/.

const arts = { data: null, sure: null };
const VIS = { publico: 'Público', login: 'Con login', enlace: 'Enlace privado' };

function artUrl(it) {
  if (!it.published) return '';
  return location.origin + (it.visibility === 'enlace' ? `/artifacts/p/${it.token}/` : `/artifacts/${it.slug}/`);
}

// pages a console prepared that are waiting to be published (the same place the proposals notice lives)
async function refreshArtBadge() {
  let r;
  try { r = await api('/api/artifacts'); } catch (_) { $('btn-arts').hidden = true; return; }
  const n = r.pending.length;
  $('btn-arts').hidden = n === 0;
  $('btn-arts').textContent = n === 1 ? '1 página lista para publicar' : `${n} páginas listas para publicar`;
}
$('btn-arts').onclick = () => setMode('art');

async function loadArtifacts() {
  try {
    arts.data = await api('/api/artifacts');
    arts.data.sources.sort((a, b) => Number(arts.data.pending.includes(b)) - Number(arts.data.pending.includes(a)));  // new ones first
  } catch (e) {
    $('art-list').replaceChildren(el('p', 'err', e.message));
    $('btn-art-new').disabled = true;
    return;
  }
  $('btn-art-new').disabled = false;
  drawArtifacts();
}

async function artDo(path, body, btn) {
  if (btn) btn.disabled = true;
  try {
    await api('/api/artifacts' + path, body);
    arts.sure = null;
    await loadArtifacts();
  } catch (e) {
    alert(e.message);
    if (btn) btn.disabled = false;
  }
}

function drawArtifacts() {
  const host = $('art-list');
  const { items, sources } = arts.data;
  if (!items.length) {
    const box = el('div', 'know-empty');
    box.append(el('h2', null, 'Ningún artifact'), el('p', null, sources.length ? 'Hay páginas preparadas esperando: pulsa «Publicar carpeta».' : 'Pulsa «Crear con Claude»: te hace unas preguntas, prepara la página y luego la publicas desde aquí.'));
    return host.replaceChildren(box);
  }
  host.replaceChildren(...items.map(artCard));
}

function artCard(it) {
  const box = el('article', 'sch');
  const h = el('h3', null, it.title || it.slug);
  h.append(el('span', it.visibility === 'publico' && it.published ? 'tag warn' : 'tag', VIS[it.visibility]));
  if (!it.published) h.append(el('span', 'tag', 'sin publicar'));
  box.append(h);
  const url = artUrl(it);
  const last = it.versions.length ? it.versions[it.versions.length - 1] : null;
  box.append(el('p', 'when', `/${it.slug} · ${it.published ? 'versión ' + it.published : 'ninguna publicada'} · ${it.versions.length} guardadas${last ? ' · ' + last.files + ' archivos' : ''}${it.auto ? ' · se republica sola' : ''}`));
  if (url) box.append(el('p', 'url', url));
  const row = el('div', 'row');
  const btn = (text, cls, fn) => { const b = el('button', cls, text); b.onclick = () => fn(b); row.append(b); return b; };
  if (url) {
    btn('Abrir', 'primary', () => window.open(url, '_blank', 'noopener,noreferrer'));
    btn('Copiar enlace', null, async (b) => {
      try { await navigator.clipboard.writeText(url); b.textContent = 'Copiado'; } catch (_) { b.textContent = 'Cópialo de arriba'; }
      setTimeout(() => { b.textContent = 'Copiar enlace'; }, 2000);
    });
  }
  const vis = el('select');
  vis.setAttribute('aria-label', 'Quién puede verlo');
  for (const v of arts.data.visibility) { const o = el('option', null, VIS[v]); o.value = v; o.selected = v === it.visibility; vis.append(o); }
  vis.onchange = () => {
    if (vis.value === 'publico' && !confirm('Será público: cualquiera con la dirección lo verá, sin iniciar sesión. ¿Seguro?')) return (vis.value = it.visibility);
    artDo('/update', { slug: it.slug, visibility: vis.value });
  };
  row.append(vis);
  if (it.visibility === 'enlace') btn('Nuevo enlace', null, (b) => artDo('/token', { slug: it.slug }, b)).title = 'El enlace anterior dejará de funcionar';
  if (arts.data.sources.length) {
    const src = el('select');
    src.setAttribute('aria-label', 'Carpeta preparada');
    for (const s of arts.data.sources) src.append(Object.assign(el('option', null, s + (arts.data.pending.includes(s) ? ' · nueva' : '')), { value: s }));
    row.append(src);
    btn('Subir versión', null, (b) => artDo('/version', { slug: it.slug, source: src.value, publish: true }, b));
  }
  if (it.versions.length > 1) {
    const old = el('select');
    old.setAttribute('aria-label', 'Versión guardada');
    for (const v of [...it.versions].reverse()) old.append(Object.assign(el('option', null, `v${v.n}${v.n === it.published ? ' (publicada)' : ''} · ${new Date(v.created * 1000).toLocaleString('es', { dateStyle: 'short', timeStyle: 'short' })}${v.source && v.source !== 'manual' ? ' · ' + v.source : ''}`), { value: String(v.n) }));
    row.append(old);
    btn('Publicar esa', null, (b) => artDo('/publish', { slug: it.slug, n: Number(old.value) }, b));
  }
  if (it.published) btn('Despublicar', null, (b) => artDo('/unpublish', { slug: it.slug }, b));
  else if (it.versions.length) btn('Publicar la última', null, (b) => artDo('/publish', { slug: it.slug, n: last.n }, b));
  const auto = el('label', 'check');
  const cb = el('input');
  cb.type = 'checkbox';
  cb.checked = it.auto;
  cb.onchange = () => {
    if (cb.checked && it.visibility === 'publico' && !confirm('Es público: lo que una programada genere se publicará sin que lo revises antes. ¿Seguro?')) return (cb.checked = false);
    artDo('/update', { slug: it.slug, auto: cb.checked });
  };
  auto.append(cb, ' Republicar desde programadas');
  const del = btn('Borrar', 'danger', () => {
    if (arts.sure !== it.slug) { arts.sure = it.slug; del.textContent = 'Seguro: borra todo'; return; }
    artDo('/delete', { slug: it.slug }, del);
  });
  box.append(row, auto);
  return box;
}

function slugOf(text) {
  return text.toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40);
}

$('btn-art-new').onclick = () => {
  const { sources } = arts.data;
  $('a-err').textContent = sources.length ? '' : 'No hay carpetas preparadas en _propuestas/artifacts/. Pídele a Claude que prepare una.';
  $('a-source').replaceChildren(...sources.map((s) => Object.assign(el('option', null, s + (arts.data.pending.includes(s) ? ' · nueva' : '')), { value: s })));
  $('a-slug').value = sources[0] ? slugOf(sources[0]) : '';
  $('a-title').value = '';
  $('a-vis').value = 'login';
  $('a-auto').checked = false;
  $('a-warn').hidden = true;
  $('a-go').disabled = !sources.length;
  $('dlg-art').showModal();
};
$('a-source').onchange = () => { $('a-slug').value = slugOf($('a-source').value); };
$('a-vis').onchange = () => { $('a-warn').hidden = $('a-vis').value !== 'publico'; };
$('a-go').onclick = async () => {
  $('a-go').disabled = true;
  try {
    await api('/api/artifacts', { slug: $('a-slug').value.trim(), title: $('a-title').value.trim() || $('a-slug').value.trim(), visibility: $('a-vis').value, auto: $('a-auto').checked, source: $('a-source').value, publish: true });
    $('dlg-art').close();
    await loadArtifacts();
  } catch (e) {
    $('a-err').textContent = e.message;
  }
  $('a-go').disabled = false;
};
$('btn-art-make').onclick = () => startGuide('artifact', '', '', 'Crear un artifact');
$('btn-menu5').onclick = () => document.body.classList.toggle('menu');
