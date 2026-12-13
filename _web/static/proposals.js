'use strict';
// Proposals: what a console left in _propuestas/ for the owner to review and apply.
// The server checks every file again when applying; this only shows the choice.

const props = { data: null };
const STATUS = { nuevo: 'nuevo', cambia: 'cambia', igual: 'igual' };

async function refreshProposals() {
  try {
    props.data = await api('/api/proposals');
  } catch (e) {
    return;
  }
  const n = props.data.sets.length;
  $('btn-props').hidden = n === 0;
  $('btn-props').textContent = n === 1 ? '1 propuesta por revisar' : `${n} propuestas por revisar`;
}

function drawProposals() {
  const box = $('props-list');
  box.replaceChildren();
  if (!props.data.sets.length) box.append(el('p', 'dim', 'No hay propuestas pendientes.'));
  for (const set of props.data.sets) {
    const card = el('div', 'prop');
    card.append(el('h3', null, set.name));
    const list = el('ul', 'prop-files');
    for (const f of set.files) {
      const li = el('li');
      const label = f.error ? 'no se puede: ' + f.error : STATUS[f.status] || f.status;
      li.append(el('span', 'chip' + (f.error ? ' bad' : f.sensitive ? ' warn' : ''), label), el('span', null, f.path));
      if (f.sensitive && !f.error) li.append(el('span', 'dim', ' · cambia reglas o instrucciones'));
      li.onclick = async () => {
        $('dlg-props').close();
        setMode('files');
        await openFile(`_propuestas/${set.name}/${f.path}`, true);
      };
      list.append(li);
    }
    const blocked = set.files.some((f) => f.error) || !set.files.length;
    const apply = el('button', 'primary', 'Aplicar');
    apply.disabled = blocked;
    apply.onclick = async () => {
      const changing = set.files.filter((f) => f.status !== 'igual').map((f) => (f.sensitive ? '⚠ ' : '') + f.path).join('\n');
      const warn = set.files.some((f) => f.sensitive && f.status !== 'igual') ? '\n\n⚠ = cambia reglas o instrucciones que seguirán todas las consolas. Ábrelo antes (pulsa el archivo) y léelo.' : '';
      if (!confirm(`Se escribirán estos archivos en Optimia:\n\n${changing}${warn}\n\n¿Aplicar?`)) return;
      try {
        await api('/api/proposals/apply', { name: set.name, digest: set.digest });
        await finishProposal();
      } catch (e) {
        $('props-err').textContent = e.message;
      }
    };
    const drop = el('button', 'ghost', 'Descartar');
    drop.onclick = async () => {
      if (!confirm(`¿Descartar «${set.name}»? Se borra la propuesta.`)) return;
      try {
        await api('/api/proposals/discard', { name: set.name });
        await finishProposal();
      } catch (e) {
        $('props-err').textContent = e.message;
      }
    };
    const row = el('div', 'row');
    row.append(apply, drop);
    card.append(list, row);
    box.append(card);
  }
}

async function finishProposal() {
  $('props-err').textContent = '';
  await refreshProposals();
  drawProposals();
  loadDir('', $('tree'), 0);
}

$('btn-props').onclick = async () => {
  $('props-err').textContent = '';
  await refreshProposals();
  drawProposals();
  $('dlg-props').showModal();
};
