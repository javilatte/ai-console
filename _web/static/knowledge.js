'use strict';
// Knowledge view. Shares `$`, `el`, `api` with app.js. The concept tree is drawn as SVG with
// plain DOM calls and textContent only: a note's text can never run as script.

const know = { data: null, view: null, selected: null };
const SVG = 'http://www.w3.org/2000/svg';
const NODE_W = 176, NODE_H = 46, GAP_X = 70, GAP_Y = 18;
const STATE_LABEL = { nuevo: 'Nuevo', visto: 'Visto', comprendido: 'Comprendido', dominado: 'Dominado' };

function svg(tag, attrs, text) {
  const n = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, v);
  if (text !== undefined) n.textContent = text;
  return n;
}

function clip(text, max) {
  return text.length > max ? text.slice(0, max - 1) + '…' : text;
}

async function loadKnowledge() {
  const view = know.view || (window.innerWidth < 760 ? 'debt' : 'tree');
  try {
    know.data = await api('/api/knowledge');
  } catch (e) {
    know.data = null;
    $('know-tree').replaceChildren(el('p', 'know-empty', e.message));
    $('know-debt').replaceChildren();
    return showKnowView(view);
  }
  const d = know.data;
  const parts = [`${d.debt.length} pendientes`];
  if (d.due.length) parts.push(`${d.due.length} por repasar`);
  $('know-sum').textContent = d.nodes.length ? parts.join(' · ') : 'Sin conceptos';
  drawTree();
  drawDebt();
  showKnowView(view);
}

function showKnowView(view) {
  know.view = view;
  $('kv-tree').classList.toggle('on', view === 'tree');
  $('kv-debt').classList.toggle('on', view === 'debt');
  $('know-tree').hidden = view !== 'tree';
  $('know-debt').hidden = view !== 'debt';
  if (view === 'debt') closeCard();
}
$('kv-tree').onclick = () => showKnowView('tree');
$('kv-debt').onclick = () => showKnowView('debt');
$('btn-menu3').onclick = () => document.body.classList.toggle('menu');

function emptyNote() {
  const box = el('div', 'know-empty');
  box.append(el('h2', null, 'Aún no hay conceptos'), el('p', null, 'Cada vez que una tarea de código introduce algo que todavía no has entendido, aparece aquí como deuda. Se salda con «enséñame esto» o con un repaso, y poco a poco se forma tu árbol.'));
  return box;
}

function layout(nodes) {
  const levels = [];
  for (const n of nodes) (levels[n.nivel] = levels[n.nivel] || []).push(n);
  const row = new Map();
  levels.forEach((col, i) => {
    if (!col) return;
    col.sort((a, b) => {
      const bary = (n) => (n.premisas.length ? n.premisas.reduce((s, p) => s + (row.get(p) ?? 0), 0) / n.premisas.length : 0);
      return bary(a) - bary(b) || a.id.localeCompare(b.id);
    });
    col.forEach((n, r) => row.set(n.id, r));
  });
  const pos = new Map();
  let rows = 0;
  levels.forEach((col, i) => {
    if (!col) return;
    rows = Math.max(rows, col.length);
    col.forEach((n, r) => pos.set(n.id, { x: 16 + i * (NODE_W + GAP_X), y: 16 + r * (NODE_H + GAP_Y) }));
  });
  return { pos, width: 32 + levels.length * (NODE_W + GAP_X), height: 32 + rows * (NODE_H + GAP_Y) };
}

function drawTree() {
  const host = $('know-tree');
  const { nodes, edges } = know.data;
  if (!nodes.length) return host.replaceChildren(emptyNote());
  const { pos, width, height } = layout(nodes);
  const root = svg('svg', { width, height, viewBox: `0 0 ${width} ${height}`, role: 'img', 'aria-label': 'Árbol de conceptos' });
  for (const e of edges) {
    const a = pos.get(e.from), b = pos.get(e.to);
    if (!a || !b) continue;
    const x1 = a.x + NODE_W, y1 = a.y + NODE_H / 2, x2 = b.x, y2 = b.y + NODE_H / 2, mid = (x1 + x2) / 2;
    root.append(svg('path', { class: 'k-edge', d: `M${x1},${y1} C${mid},${y1} ${mid},${y2} ${x2},${y2}` }));
  }
  for (const n of nodes) {
    const p = pos.get(n.id);
    const g = svg('g', { class: `k-node estado-${n.estado}`, transform: `translate(${p.x},${p.y})`, tabindex: 0, role: 'button', 'aria-label': `${n.title}. ${STATE_LABEL[n.estado] || n.estado}` });
    g.dataset.id = n.id;
    g.append(svg('rect', { width: NODE_W, height: NODE_H, rx: 12 }), svg('text', { x: 12, y: 20 }, clip(n.title, 24)), svg('text', { x: 12, y: 36, 'font-size': 11, opacity: 0.65 }, (STATE_LABEL[n.estado] || n.estado) + (n.due ? ' · repasar' : '')));
    if (n.due) g.append(svg('circle', { class: 'due', cx: NODE_W - 12, cy: 12, r: 4.5 }));
    g.onclick = () => selectNode(n.id);
    g.onkeydown = (ev) => (ev.key === 'Enter' || ev.key === ' ') && (ev.preventDefault(), selectNode(n.id));
    root.append(g);
  }
  const legend = el('div', 'legend');
  for (const [cls, label] of [['estado-nuevo', 'Nuevo (deuda)'], ['estado-visto', 'Visto (deuda)'], ['estado-comprendido', 'Comprendido'], ['estado-dominado', 'Dominado']]) {
    const item = el('span', null, label);
    const swatch = el('i');
    swatch.style.borderColor = cls === 'estado-nuevo' ? 'var(--danger)' : cls === 'estado-visto' ? '#d99a00' : 'var(--ok)';
    swatch.style.borderStyle = cls === 'estado-nuevo' || cls === 'estado-visto' ? 'dashed' : 'solid';
    item.prepend(swatch);
    legend.append(item);
  }
  host.replaceChildren(legend, root);
}

function drawDebt() {
  const host = $('know-debt');
  const byId = new Map(know.data.nodes.map((n) => [n.id, n]));
  if (!know.data.debt.length) {
    const box = el('div', 'know-empty');
    box.append(el('h2', null, 'Sin deuda'), el('p', null, know.data.nodes.length ? 'Has entendido todo lo que se ha construido hasta ahora.' : 'Todavía no hay conceptos.'));
    return host.replaceChildren(box);
  }
  const list = el('ul', 'know-list');
  for (const id of know.data.debt) {
    const n = byId.get(id);
    const li = el('li');
    li.append(el('b', null, n.title), el('span', null, [STATE_LABEL[n.estado], n.visto && 'desde ' + n.visto, n.origen && n.origen !== 'sesion' ? n.origen : ''].filter(Boolean).join(' · ')));
    li.onclick = () => selectNode(id);
    list.append(li);
  }
  host.replaceChildren(list);
}

function closeCard() {
  know.selected = null;
  $('know-card').hidden = true;
  document.querySelectorAll('.k-node.on').forEach((n) => n.classList.remove('on'));
}

function selectNode(id) {
  const n = know.data.nodes.find((x) => x.id === id);
  if (!n) return;
  know.selected = id;
  document.querySelectorAll('.k-node').forEach((g) => g.classList.toggle('on', g.dataset.id === id));
  const card = $('know-card');
  const row = el('div', 'row');
  const open = el('button', 'primary', 'Abrir la nota');
  open.onclick = async () => {
    setMode('files');
    await openFile(`aprendizaje/mapa/${id}.md`);
  };
  const close = el('button', 'ghost', 'Cerrar');
  close.onclick = closeCard;
  row.append(open);
  if (typeof teachConcept === 'function') {
    const teach = el('button', null, 'Enséñame esto');
    teach.onclick = () => teachConcept(id, n.title);
    row.append(teach);
  }
  const del = el('button', 'danger', 'Eliminar');
  del.onclick = async () => {
    if (!confirm(`¿Eliminar «${n.title}» del árbol? La nota va a la papelera (_local/papelera/).`)) return;
    try {
      await api('/api/delete', { path: `aprendizaje/mapa/${id}.md` });
    } catch (e) {
      return alert(e.message);
    }
    closeCard();
    loadKnowledge();
  };
  row.append(del, close);
  const premises = n.premisas.map((p) => (know.data.nodes.find((x) => x.id === p) || { title: p }).title);
  card.replaceChildren(el('h3', null, n.title), el('p', null, [STATE_LABEL[n.estado] + (n.due ? ' · toca repasar' : ''), n.revisar && n.estado !== 'nuevo' ? 'repasar el ' + n.revisar : '', premises.length ? 'Depende de: ' + premises.join(', ') : ''].filter(Boolean).join(' · ')), row);
  card.hidden = false;
}
