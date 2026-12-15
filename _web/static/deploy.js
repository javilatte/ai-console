'use strict';
// Publishes a project's folder to its server. The runner does the work and never from inside a console:
// first it lists what would change (and returns a digest), then it only uploads what was just shown.
// Shares `$`, `api`, `cons` with app.js / consoles.js.
const deploy = { slug: null, digest: null };

// the menu entry only shows for a project the owner prepared in _local/despliegue.toml
async function showDeploy(slug) {
  try {
    if (!cons.opts) cons.opts = await api('/api/consoles/options');
  } catch (e) {
    return;
  }
  if (cons.project === slug && (cons.opts.deploy || []).includes(slug)) $('btn-cons-deploy').hidden = false;
}

function deployView(rows, bust) {
  const ul = $('d-list');
  ul.replaceChildren(...rows.map((r) => {
    const li = document.createElement('li');
    li.textContent = (r.new ? 'nuevo · ' : 'cambia · ') + r.path;
    return li;
  }));
  $('d-bust').hidden = !bust.length;
  $('d-bust').textContent = bust.length ? 'Se actualizará la versión de la caché (?v=) en: ' + bust.join(', ') + '.' : '';
}

$('btn-cons-deploy').onclick = async () => {
  closeConsMenu();
  deploy.slug = cons.project;
  deploy.digest = null;
  $('d-title').textContent = 'Publicar ' + deploy.slug;
  $('d-status').textContent = 'Mirando qué cambiaría…';
  $('d-err').textContent = '';
  $('d-go').hidden = true;
  deployView([], []);
  $('dlg-deploy').showModal();
  try {
    const p = await api('/api/deploy?slug=' + encodeURIComponent(deploy.slug));
    deployView(p.changes, p.bust);
    if (!p.total && !p.bust.length) return void ($('d-status').textContent = 'El servidor ya está al día: no hay nada que subir.');
    deploy.digest = p.digest;
    $('d-status').textContent = p.total + (p.total === 1 ? ' archivo' : ' archivos') + ' hacia ' + p.destino + '. Nada se borra en el servidor.' + (p.total > p.changes.length ? ' Se muestran los primeros ' + p.changes.length + '.' : '');
    $('d-go').hidden = false;
  } catch (e) {
    $('d-status').textContent = 'No puedo preparar la publicación.';
    $('d-err').textContent = e.message;
  }
};

$('d-go').onclick = async () => {
  $('d-go').hidden = true;
  $('d-err').textContent = '';
  $('d-status').textContent = 'Subiendo…';
  try {
    const r = await api('/api/deploy', { slug: deploy.slug, digest: deploy.digest });
    $('d-status').textContent = 'Publicado: ' + r.uploaded + (r.uploaded === 1 ? ' archivo subido.' : ' archivos subidos.');
    deployView([], []);
  } catch (e) {
    $('d-status').textContent = 'No se ha publicado.';
    $('d-err').textContent = e.message;
  }
};
