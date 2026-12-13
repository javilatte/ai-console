'use strict';
// New-project wizard. Shares `$`, `el`, `api` with app.js. The server checks everything again:
// this form only makes the choices easy.

const proj = { opts: null, slugTouched: false, created: null };

function slugify(text) {
  return text.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 48);
}

function showProjectMode() {
  const mode = $('p-mode').value;
  $('p-folder-row').hidden = mode === 'existente';
  $('p-existing-row').hidden = mode !== 'existente';
  $('p-url-row').hidden = mode !== 'clonar';
  fillExisting();
}

function currentBase() {
  return proj.opts.bases.find((b) => b.id === $('p-base').value);
}

function fillExisting() {
  const base = currentBase();
  if (!base) return;
  $('p-where').textContent = base.path + (base.exists ? '' : ' (se creará)');
  const free = base.folders;
  $('p-existing').replaceChildren(...(free.length ? free.map((f) => new Option(f, f)) : [new Option('No hay carpetas libres aquí', '')]));
  pickExisting();
}

function pickExisting() {
  if ($('p-mode').value !== 'existente') return;
  const folder = $('p-existing').value;
  if (folder && !$('p-name').value) $('p-name').value = folder;
  if (folder && !proj.slugTouched) $('p-slug').value = slugify(folder);
}

$('btn-newproj').onclick = async () => {
  $('p-err').textContent = '';
  $('p-done').hidden = true;
  proj.created = null;
  proj.slugTouched = false;
  try {
    proj.opts = await api('/api/project/options');
  } catch (e) {
    $('p-err').textContent = e.message;
    return $('dlg-project').showModal();
  }
  $('form-project').reset();
  $('p-base').replaceChildren(...proj.opts.bases.map((b) => new Option(b.id, b.id)));
  showProjectMode();
  $('dlg-project').showModal();
  $('p-name').focus();
};

$('p-mode').onchange = showProjectMode;
$('p-base').onchange = fillExisting;
$('p-existing').onchange = pickExisting;
$('p-name').addEventListener('input', () => {
  if (!proj.slugTouched) $('p-slug').value = slugify($('p-name').value);
  if ($('p-mode').value !== 'existente' && !$('p-folder').dataset.touched) $('p-folder').value = $('p-slug').value;
});
$('p-slug').addEventListener('input', () => {
  proj.slugTouched = true;
  if ($('p-mode').value !== 'existente' && !$('p-folder').dataset.touched) $('p-folder').value = $('p-slug').value;
});
$('p-folder').addEventListener('input', () => {
  $('p-folder').dataset.touched = '1';
});

$('form-project').addEventListener('submit', async (ev) => {
  if (!ev.submitter || ev.submitter.value !== 'create') return;
  ev.preventDefault();
  $('p-err').textContent = '';
  const mode = $('p-mode').value;
  const slug = $('p-slug').value.trim();
  const body = {
    modo: mode, base: $('p-base').value, slug, nombre: $('p-name').value.trim() || slug, descripcion: $('p-what').value.trim(),
    tipo: $('p-kind').value, aprendizaje: $('p-level').value,
    carpeta: mode === 'existente' ? $('p-existing').value : ($('p-folder').value.trim() || slug),
  };
  if (mode === 'clonar') body.url = $('p-url').value.trim();
  const submit = ev.submitter;
  submit.disabled = true;
  try {
    proj.created = await api('/api/project', body);
    $('p-done-msg').textContent = `Listo. La carpeta está en ${proj.created.folder}.`;
    $('p-done').hidden = false;
    loadDir('', $('tree'), 0);
  } catch (e) {
    $('p-err').textContent = e.message;
  } finally {
    submit.disabled = false;
  }
});

$('p-code').onclick = async () => {
  const slug = proj.created && proj.created.slug;
  $('dlg-project').close();
  setMode('cons');
  await openNewConsole(slug);
};
$('p-card').onclick = async () => {
  const path = proj.created && proj.created.path;
  $('dlg-project').close();
  setMode('files');
  if (path) await openFile(path, true);
};

$('p-guide').onclick = async () => {
  const slug = proj.created && proj.created.slug;
  $('dlg-project').close();
  if (slug) await startGuide('proyecto', slug, '', 'Configurar ' + slug);
};
