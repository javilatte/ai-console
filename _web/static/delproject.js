'use strict';
// Delete a project: one dialog, one red button. Nothing is destroyed (the server moves things into
// _local/papelera/), so the only extra step is a tick when unsaved work would be moved too.
// Shares `$`, `el`, `api`, `state`, `loadRoot` with app.js.

const dp = { info: null };

async function openDeleteProject(slug) {
  $('dp-msg').textContent = '';
  let projects = [];
  try {
    projects = (await api('/api/tree?dir=proyectos')).entries.filter((e) => e.type === 'dir' && !e.name.startsWith('_') && e.name !== 'empresa').map((e) => e.name);
  } catch (e) {
    $('dp-msg').textContent = e.message;
  }
  $('dp-slug').replaceChildren(...projects.map((p) => new Option(p, p)));
  if (slug && projects.includes(slug)) $('dp-slug').value = slug;
  $('dlg-delproj').showModal();
  await describeDeletion();
}

async function describeDeletion() {
  const slug = $('dp-slug').value;
  dp.info = null;
  $('dp-go').disabled = !slug;
  $('dp-folder').checked = false;
  $('dp-sure').checked = false;
  $('dp-sure-row').hidden = true;
  $('dp-folder').parentElement.hidden = true;
  if (!slug) {
    $('dp-what').textContent = 'No hay proyectos.';
    return;
  }
  try {
    const i = (dp.info = await api('/api/project/delete-info?slug=' + encodeURIComponent(slug)));
    $('dp-what').textContent = 'Se quita la ficha «' + slug + '» (contexto, decisiones, tareas) y su ruta. ' + (i.repo ? 'El código sigue en ' + i.repo + '.' : 'No tiene carpeta de código registrada.');
    $('dp-folder').parentElement.hidden = !i.canMoveRepo;
    const risk = [];
    if (i.dirty) risk.push(i.dirty + (i.dirty === 1 ? ' archivo' : ' archivos') + ' sin guardar en Git');
    if (i.unpushed) risk.push(i.unpushed + (i.unpushed === 1 ? ' commit' : ' commits') + ' que no están en ningún remoto');
    if (i.unsure) risk.push('un Git que no he querido abrir (puede haber trabajo sin guardar)');
    dp.risk = risk.length > 0;
    if (risk.length) $('dp-what').textContent += ' Ojo: la carpeta tiene ' + risk.join(' y ') + '.';
  } catch (e) {
    $('dp-msg').textContent = e.message;
  }
}

$('dp-slug').onchange = describeDeletion;
$('dp-folder').onchange = () => {
  $('dp-sure-row').hidden = !($('dp-folder').checked && dp.risk);
  $('dp-sure').checked = false;
};
$('btn-delproj').onclick = () => openDeleteProject(null);
$('btn-repo-del').onclick = () => openDeleteProject(state.repo);

$('dp-go').onclick = async () => {
  if ($('dp-folder').checked && dp.risk && !$('dp-sure').checked) {
    $('dp-msg').textContent = 'Marca la casilla de abajo para mover también la carpeta con trabajo sin guardar.';
    return;
  }
  $('dp-go').disabled = true;
  try {
    const slug = $('dp-slug').value;
    await api('/api/project/delete', { slug, folder: $('dp-folder').checked });
    $('dlg-delproj').close();
    if (state.repo === slug) state.repo = null;
    state.open.clear();
    await loadRoot();
    refreshChanges();
  } catch (e) {
    $('dp-msg').textContent = e.message;
    $('dp-go').disabled = false;
  }
};
