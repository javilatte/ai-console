// WebAuthn helpers: the browser asks for Touch ID, Face ID or a PIN; nothing secret reaches the server.
import { api } from "@/api";

export const passkeysAvailable = () => !!(window.PublicKeyCredential && navigator.credentials) && window.isSecureContext;

const enc = (buf: ArrayBuffer) => btoa(String.fromCharCode(...new Uint8Array(buf))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const dec = (text: string) => Uint8Array.from(atob(text.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));

export function passkeyMessage(e: unknown): string {
  const name = (e as { name?: string })?.name;
  if (name === "NotAllowedError") return "Se canceló o se agotó el tiempo.";
  if (name === "InvalidStateError") return "Este dispositivo ya tiene una passkey registrada aquí.";
  if (name === "SecurityError") return "Las passkeys solo funcionan por https (o en localhost).";
  return (e as Error)?.message || "No se pudo.";
}

export async function passkeyLogin(): Promise<{ user: string; csrf: string }> {
  const o = await api<{ ticket: string; challenge: string; rpId: string }>("/api/passkey/options", {});
  const cred = (await navigator.credentials.get({
    publicKey: { challenge: dec(o.challenge), rpId: o.rpId, userVerification: "required", timeout: 60000 },
  })) as PublicKeyCredential;
  const r = cred.response as AuthenticatorAssertionResponse;
  return api("/api/passkey/login", {
    ticket: o.ticket,
    id: enc(cred.rawId),
    clientDataJSON: enc(r.clientDataJSON),
    authenticatorData: enc(r.authenticatorData),
    signature: enc(r.signature),
  });
}

export async function passkeyRegister(label: string) {
  const o = await api<{ ticket: string; challenge: string; rpId: string; user: { id: string; name: string }; exclude: string[] }>("/api/passkey/register/options", {});
  const cred = (await navigator.credentials.create({
    publicKey: {
      challenge: dec(o.challenge),
      rp: { name: "AI Console", id: o.rpId },
      user: { id: dec(o.user.id), name: o.user.name, displayName: o.user.name },
      pubKeyCredParams: [{ type: "public-key", alg: -7 }],
      excludeCredentials: o.exclude.map((id) => ({ type: "public-key" as const, id: dec(id) })),
      authenticatorSelection: { residentKey: "required", requireResidentKey: true, userVerification: "required" },
      attestation: "none",
      timeout: 60000,
    },
  })) as PublicKeyCredential;
  const r = cred.response as AuthenticatorAttestationResponse;
  await api("/api/passkey/register", { ticket: o.ticket, label, clientDataJSON: enc(r.clientDataJSON), attestationObject: enc(r.attestationObject) });
}
