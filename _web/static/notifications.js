'use strict';
// "Avisos y app": install the console as an app and get a push when a console needs you or a scheduled task runs.
// The push arrives through the service worker (sw.js) even with the app closed. Shares `$`, `el`, `api` with app.js.

const notif = { reg: null, sub: null, key: '', installEvent: null };

function urlBase64ToBytes(b64) {
  const pad = '='.repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, '+').replace(/_/g, '/'));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

const standalone = () => window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
const isIOS = () => /iphone|ipad|ipod/i.test(navigator.userAgent);

async function registerWorker() {
  if (!('serviceWorker' in navigator)) return null;
  try {
    notif.reg = await navigator.serviceWorker.register('sw.js');
    navigator.serviceWorker.addEventListener('message', (ev) => {
      if (ev.data && ev.data.open) openFromUrl(ev.data.open);
      if (ev.data && ev.data.push) { refreshAfterPush(); toast(ev.data.push.title, ev.data.push.body); }
    });
  } catch (e) {
    notif.reg = null;
  }
  return notif.reg;
}

// a notification opens the app on the thing it is about: /?open=cons:<id>, /?open=sched or /?open=art
function openFromUrl(url) {
  let spec = '';
  try { spec = new URL(url, location.origin).searchParams.get('open') || ''; } catch (_) { return; }
  if (spec === 'sched') return setMode('sched');
  if (spec === 'art') return setMode('art');
  const m = /^cons:([a-f0-9]{12})$/.exec(spec);
  if (!m) return;
  setMode('cons');
  loadConsoles().then(() => {
    const c = cons.list.find((x) => x.id === m[1]);
    if (c) openConsole(c.id, c.title);
  });
}

function toast(title, body) {
  let box = $('toast');
  if (!box) {
    box = el('div');
    box.id = 'toast';
    box.setAttribute('role', 'status');
    document.body.append(box);
  }
  box.replaceChildren(el('b', null, title || 'AI Console'), el('span', null, body || ''));
  box.classList.add('on');
  clearTimeout(box._t);
  box._t = setTimeout(() => box.classList.remove('on'), 6000);
}

function refreshAfterPush() {
  if (!$('cons').hidden || !$('cons-list').hidden) loadConsoles();
  if (!$('sched').hidden) loadSchedules();
}

window.addEventListener('beforeinstallprompt', (ev) => {
  ev.preventDefault();
  notif.installEvent = ev;
});
window.addEventListener('appinstalled', () => { notif.installEvent = null; });

async function currentSubscription() {
  if (!notif.reg || !('PushManager' in window)) return null;
  return notif.reg.pushManager.getSubscription();
}

async function paintNotif() {
  $('n-err').textContent = '';
  const supported = !!notif.reg && 'PushManager' in window && 'Notification' in window;
  const toggle = $('n-toggle'), test = $('n-test'), state = $('n-state');
  let info = { available: false, subscribed: false, prefs: { attention: true, tasks: true } };
  notif.sub = supported ? await currentSubscription() : null;
  try {
    info = await api('/api/push' + (notif.sub ? '?endpoint=' + encodeURIComponent(notif.sub.endpoint) : ''));
  } catch (e) {
    state.textContent = e.message;
  }
  notif.key = info.key;
  const subscribed = !!notif.sub && info.subscribed;
  $('n-attention').checked = info.prefs.attention;
  $('n-tasks').checked = info.prefs.tasks;
  $('n-attention').disabled = $('n-tasks').disabled = !subscribed;
  toggle.hidden = false;
  test.hidden = !subscribed;
  toggle.textContent = subscribed ? 'Desactivar avisos' : 'Activar avisos';
  if (!supported) {
    toggle.hidden = true;
    state.textContent = isIOS() && !standalone()
      ? 'En iPhone los avisos solo funcionan con la app instalada: pulsa Compartir y «Añadir a pantalla de inicio», y ábrela desde ahí.'
      : 'Este navegador no admite avisos.';
  } else if (!info.available) {
    toggle.hidden = true;
    state.textContent = 'El servidor no tiene instalado python3-cryptography, que hace falta para los avisos.';
  } else if (Notification.permission === 'denied') {
    toggle.hidden = true;
    state.textContent = 'Has bloqueado las notificaciones de este sitio. Actívalas en los ajustes del navegador (el candado junto a la dirección).';
  } else {
    state.textContent = subscribed ? 'Avisos activados en este dispositivo.' : 'Los avisos llegan aunque tengas la app cerrada. Cada dispositivo se activa por separado.';
  }
  const diag = await installDiagnosis();
  const btn = $('n-install-btn');
  btn.hidden = !notif.installEvent;
  $('n-install').textContent = standalone()
    ? 'Ya estás usando la app instalada.'
    : notif.installEvent
      ? 'Se añade a tu pantalla de inicio y se abre a pantalla completa.'
      : isIOS()
        ? 'En Safari: Compartir → «Añadir a pantalla de inicio».'
        : 'En Chrome: menú ⋮ y desliza hacia abajo hasta «Instalar aplicación» o «Añadir a la pantalla de inicio» (está tras «Traducir…»).';
  if (!standalone() && diag) $('n-install').textContent += ' ' + diag;
}

// Why a browser might not offer to install: a manifest that does not load (a proxy asking for a login instead) or no worker.
async function installDiagnosis() {
  if (standalone()) return '';
  try {
    const link = document.querySelector('link[rel=manifest]');
    const res = await fetch(link.href, { credentials: 'include', cache: 'no-store' });
    const type = res.headers.get('content-type') || '';
    if (!res.ok || !/json/.test(type)) return `Diagnóstico: el manifiesto no carga (${res.status}, ${type || 'sin tipo'}). Si hay un acceso previo (Cloudflare Access), esa ruta debe quedar dentro de la misma aplicación protegida.`;
    const m = await res.json();
    if (!notif.reg) return 'Diagnóstico: el navegador no ha podido registrar el service worker.';
    if (!notif.reg.active) return 'Diagnóstico: el service worker aún se está activando; recarga la página y vuelve a abrir esto.';
    if (!m.icons || m.icons.length < 2) return 'Diagnóstico: el manifiesto no trae los iconos.';
    return notif.installEvent ? '' : 'Diagnóstico: todo en orden por parte de la web; si Chrome no lo ofrece, ya está instalada o la descartaste hace poco.';
  } catch (e) {
    return `Diagnóstico: ${e.message}`;
  }
}

async function enableNotif() {
  $('n-err').textContent = '';
  try {
    const perm = await Notification.requestPermission();
    if (perm !== 'granted') return paintNotif();
    const sub = (await currentSubscription()) || await notif.reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlBase64ToBytes(notif.key) });
    await api('/api/push/subscribe', { subscription: sub.toJSON(), prefs: { attention: $('n-attention').checked, tasks: $('n-tasks').checked } });
  } catch (e) {
    $('n-err').textContent = e.message;
  }
  paintNotif();
}

async function disableNotif() {
  try {
    const sub = await currentSubscription();
    if (sub) {
      await api('/api/push/unsubscribe', { endpoint: sub.endpoint });
      await sub.unsubscribe();
    }
  } catch (e) {
    $('n-err').textContent = e.message;
  }
  paintNotif();
}

async function savePrefs() {
  const sub = await currentSubscription();
  if (!sub) return;
  try {
    await api('/api/push/prefs', { endpoint: sub.endpoint, prefs: { attention: $('n-attention').checked, tasks: $('n-tasks').checked } });
  } catch (e) {
    $('n-err').textContent = e.message;
  }
}

$('btn-notif').onclick = async () => {
  $('plus-menu').hidden = true;
  $('dlg-notif').showModal();
  await paintNotif();
};
$('n-toggle').onclick = () => (notif.sub ? disableNotif() : enableNotif());
$('n-attention').onchange = $('n-tasks').onchange = savePrefs;
$('n-test').onclick = async () => {
  $('n-err').textContent = '';
  $('n-state').textContent = 'Enviando…';
  try {
    const r = await api('/api/push/test', {});
    $('n-state').textContent = r.results.length
      ? `${r.results.join('. ')}. Si no ves el aviso en unos segundos, mira que el móvil no tenga Chrome o este sitio en silencio.`
      : 'Este usuario no tiene ningún dispositivo con avisos activados.';
  } catch (e) {
    $('n-state').textContent = '';
    $('n-err').textContent = e.message;
  }
};
$('n-install-btn').onclick = async () => {
  const ev = notif.installEvent;
  if (!ev) return;
  ev.prompt();
  await ev.userChoice;
  notif.installEvent = null;
  paintNotif();
};

registerWorker().then(() => {
  const open = new URLSearchParams(location.search).get('open');
  if (open) {
    history.replaceState(null, '', '/');
    // wait for the login check of app.js: openFromUrl needs the app to be visible
    const wait = setInterval(() => { if (!$('app').hidden) { clearInterval(wait); openFromUrl('/?open=' + open); } }, 300);
    setTimeout(() => clearInterval(wait), 15000);
  }
});
