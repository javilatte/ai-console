'use strict';
// "Documentar": drop files, write instructions, and open a console that follows the documentation flow.
// Files go up in 512 KB chunks (the runner link carries 1 MiB per message). The server checks every chunk.

const CHUNK = 512 * 1024;
const docs = { busy: false };

function toBase64(bytes) {
  let bin = '';
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

async function uploadFile(project, file, onProgress) {
  let offset = 0;
  do {
    const part = new Uint8Array(await file.slice(offset, offset + CHUNK).arrayBuffer());
    const last = offset + part.length >= file.size;
    await api('/api/documents/upload', { proyecto: project, name: file.name, offset, last, data: toBase64(part) });
    offset += part.length;
    onProgress(Math.min(100, Math.round((offset / Math.max(file.size, 1)) * 100)));
  } while (offset < file.size);
}

async function refreshDocList() {
  const project = $('d-project').value;
  const box = $('d-existing');
  box.replaceChildren();
  try {
    const { files } = await api('/api/documents?proyecto=' + encodeURIComponent(project));
    for (const f of files) {
      const row = el('div', 'row tight');
      const drop = el('button', 'ghost small', 'Quitar');
      drop.type = 'button';
      drop.onclick = async () => {
        await api('/api/documents/remove', { proyecto: project, name: f.name });
        refreshDocList();
      };
      row.append(el('span', 'grow', `${f.name} · ${Math.max(1, Math.round(f.size / 1024))} KB`), drop);
      box.append(row);
    }
    if (files.length) box.prepend(el('p', 'hint', 'Ya subidos a este destino:'));
  } catch (e) {
    box.append(el('p', 'err', e.message));
  }
}

$('btn-doc').onclick = async () => {
  $('d-err').textContent = '';
  $('d-progress').textContent = '';
  try {
    cons.opts = await api('/api/consoles/options');
  } catch (e) {
    $('d-err').textContent = e.message;
  }
  const projects = (cons.opts && cons.opts.projects) || [];
  $('d-project').replaceChildren(new Option('Personal (sin proyecto)', ''), ...projects.map((p) => new Option(p, p)));
  $('d-files').value = '';
  $('d-text').value = '';
  refreshDocList();
  $('dlg-doc').showModal();
};
$('d-project').onchange = refreshDocList;

$('form-doc').addEventListener('submit', async (ev) => {
  if (!ev.submitter || ev.submitter.value !== 'go') return;
  ev.preventDefault();
  if (docs.busy) return;
  const text = $('d-text').value.trim();
  const files = [...$('d-files').files];
  if (!text) return ($('d-err').textContent = 'Escribe qué quieres que haga con los documentos.');
  docs.busy = true;
  $('d-err').textContent = '';
  const project = $('d-project').value;
  try {
    for (const [i, file] of files.entries()) await uploadFile(project, file, (pct) => ($('d-progress').textContent = `Subiendo ${i + 1} de ${files.length}: ${file.name} ${pct}%`));
    await api('/api/documents/instructions', { proyecto: project, text });
    $('d-progress').textContent = '';
    $('dlg-doc').close();
    await startGuide('documentar', project, '', 'Documentar' + (project ? ': ' + project : ''));
  } catch (e) {
    $('d-err').textContent = e.message;
  } finally {
    docs.busy = false;
  }
});
