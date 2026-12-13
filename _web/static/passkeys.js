'use strict';
// Passkeys (WebAuthn): sign in without password and code, and manage them. Shares `$`, `el`, `api`,
// `enter` with app.js. The browser asks for Touch ID / Face ID / PIN; nothing secret reaches us.

const pk = {
  ok: !!(window.PublicKeyCredential && navigator.credentials),
  enc: (buf) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, ''),
  dec: (text) => Uint8Array.from(atob(text.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0)),
};

function pkMessage(e) {
  if (e && e.name === 'NotAllowedError') return 'Se canceló o se agotó el tiempo.';
  if (e && e.name === 'InvalidStateError') return 'Este dispositivo ya tiene una passkey registrada aquí.';
  if (e && e.name === 'SecurityError') return 'Las passkeys solo funcionan por https (o en localhost).';
  return (e && e.message) || 'No se pudo.';
}

// sign in
if (pk.ok && window.isSecureContext) $('pk-login').hidden = false;

$('btn-pk-login').onclick = async () => {
  $('login-err').textContent = '';
  try {
    const o = await api('/api/passkey/options', {});
    const cred = await navigator.credentials.get({ publicKey: { challenge: pk.dec(o.challenge), rpId: o.rpId, userVerification: 'required', timeout: 60000 } });
    const r = await api('/api/passkey/login', { ticket: o.ticket, id: pk.enc(cred.rawId), clientDataJSON: pk.enc(cred.response.clientDataJSON), authenticatorData: pk.enc(cred.response.authenticatorData), signature: pk.enc(cred.response.signature) });
    csrf = r.csrf;
    enter();
  } catch (e) {
    $('login-err').textContent = e.status ? e.message : pkMessage(e);
  }
};

// manage
async function listPasskeys() {
  const box = $('pk-list');
  box.replaceChildren();
  const { passkeys } = await api('/api/passkeys');
  if (!passkeys.length) box.append(el('p', 'dim', 'Aún no hay ninguna.'));
  for (const p of passkeys) {
    const row = el('div', 'pk-row');
    const when = p.last_used ? 'usada el ' + new Date(p.last_used * 1000).toLocaleDateString('es-ES') : 'sin usar';
    const del = el('button', 'ghost small', 'Quitar');
    del.type = 'button';
    del.onclick = async () => {
      if (!confirm('¿Quitar la passkey «' + p.label + '»?')) return;
      await api('/api/passkey/remove', { id: p.id });
      listPasskeys();
    };
    row.append(el('span', null, p.label), el('span', 'dim', when), del);
    box.append(row);
  }
}

$('btn-passkeys').onclick = async () => {
  $('pk-err').textContent = '';
  $('btn-pk-add').disabled = !(pk.ok && window.isSecureContext);
  if ($('btn-pk-add').disabled) $('pk-err').textContent = 'Este navegador o esta dirección no permite passkeys (hace falta https).';
  $('dlg-passkeys').showModal();
  try {
    await listPasskeys();
  } catch (e) {
    $('pk-err').textContent = e.message;
  }
};

$('btn-pk-add').onclick = async () => {
  $('pk-err').textContent = '';
  try {
    const o = await api('/api/passkey/register/options', {});
    const cred = await navigator.credentials.create({ publicKey: {
      challenge: pk.dec(o.challenge),
      rp: { name: 'AI Console', id: o.rpId },
      user: { id: pk.dec(o.user.id), name: o.user.name, displayName: o.user.name },
      pubKeyCredParams: [{ type: 'public-key', alg: -7 }],
      excludeCredentials: o.exclude.map((id) => ({ type: 'public-key', id: pk.dec(id) })),
      authenticatorSelection: { residentKey: 'required', requireResidentKey: true, userVerification: 'required' },
      attestation: 'none',
      timeout: 60000,
    } });
    await api('/api/passkey/register', { ticket: o.ticket, label: $('pk-label').value, clientDataJSON: pk.enc(cred.response.clientDataJSON), attestationObject: pk.enc(cred.response.attestationObject) });
    $('pk-label').value = '';
    await listPasskeys();
  } catch (e) {
    $('pk-err').textContent = e.status ? e.message : pkMessage(e);
  }
};
