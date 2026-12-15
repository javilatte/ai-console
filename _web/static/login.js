'use strict';
// Signs a Claude account in from the page. The runner keeps a hidden console running `claude auth login`;
// here the link it prints is shown whole (open or copy) and the code the page gives back is sent to it.
// Nothing secret is typed or kept here: the code is used once and the credentials stay in the account folder.
// Shares `$`, `api` and `cons` with app.js / consoles.js.
const login = { cid: null, timer: null };

function loginSet(text, err) {
  $('l-status').textContent = text;
  $('l-err').textContent = err || '';
}

function loginStop() {
  clearInterval(login.timer);
  login.timer = null;
}

async function loginPoll() {
  if (!login.cid) return;
  try {
    const st = await api('/api/consoles/' + login.cid + '/login');
    if (st.logged_in) {
      loginStop();
      $('l-link').hidden = $('l-url').hidden = $('l-code-row').hidden = $('l-send').hidden = true;
      loginSet('Sesión iniciada.');
      await api('/api/consoles/' + login.cid + '/close', {}).catch(() => {});
      login.cid = null;
      cons.opts = await api('/api/consoles/options');
      fillAccounts($('c-account').value);
      return;
    }
    if (st.failed) {
      loginStop();
      loginSet('El inicio de sesión terminó sin éxito.', 'Ciérralo y vuelve a intentarlo.');
      return;
    }
    if (st.url) {
      $('l-open').href = st.url;
      $('l-url').textContent = st.url;
      $('l-link').hidden = $('l-url').hidden = $('l-code-row').hidden = $('l-send').hidden = false;
      loginSet('1) Abre el enlace e inicia sesión. 2) Copia el código que te dé. 3) Pégalo aquí.');
    }
  } catch (e) {
    loginStop();
    loginSet('No puedo seguir el inicio de sesión.', e.message);
  }
}

$('c-login').onclick = async () => {
  const account = $('c-account').value;
  if (!account || account === '__new') return;
  $('l-link').hidden = $('l-url').hidden = $('l-code-row').hidden = $('l-send').hidden = true;
  $('l-code').value = '';
  loginSet('Preparando…');
  $('dlg-login').showModal();
  try {
    login.cid = (await api('/api/accounts/login', { account })).id;
    login.timer = setInterval(loginPoll, 1500);
    loginPoll();
  } catch (e) {
    loginSet('No puedo iniciar el proceso.', e.message);
  }
};

$('l-copy').onclick = async () => {
  const url = $('l-url').textContent;
  try {
    await navigator.clipboard.writeText(url);
    $('l-copy').textContent = 'Copiado';
  } catch (e) {
    $('l-url').hidden = false;  // no clipboard permission: the link is on screen to select
    const r = document.createRange();
    r.selectNodeContents($('l-url'));
    getSelection().removeAllRanges();
    getSelection().addRange(r);
    $('l-copy').textContent = 'Seleccionado: cópialo';
  }
  setTimeout(() => { $('l-copy').textContent = 'Copiar enlace'; }, 2500);
};

$('l-send').onclick = async () => {
  const code = $('l-code').value.trim();
  if (!code) return;
  try {
    await api('/api/consoles/' + login.cid + '/code', { code });
    $('l-code').value = '';
    loginSet('Código enviado. Comprobando…');
  } catch (e) {
    $('l-err').textContent = e.message;
  }
};

$('dlg-login').addEventListener('close', async () => {
  loginStop();
  const cid = login.cid;
  login.cid = null;
  if (cid) await api('/api/consoles/' + cid + '/close', {}).catch(() => {});
});
