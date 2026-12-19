import { useState, type FormEvent } from "react";
import { api, ApiError, setCsrf } from "@/api";
import { passkeyLogin, passkeyMessage, passkeysAvailable } from "@/passkeys";
import { LabelInput } from "@/components/spell/label-input";
import { RichButton } from "@/components/spell/rich-button";
import { Spinner } from "@/components/spell/spinner";

export function Login({ setup, onIn }: { setup: boolean; onIn: (user: string) => void }) {
  const [user, setUser] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const r = await api<{ user: string; csrf: string }>("/api/login", { user, password, code });
      setCsrf(r.csrf);
      onIn(r.user);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function withPasskey() {
    setError("");
    try {
      const r = await passkeyLogin();
      setCsrf(r.csrf);
      onIn(r.user);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : passkeyMessage(err));
    }
  }

  return (
    <main className="min-h-dvh grid place-items-center px-5">
      <div className="w-full max-w-sm">
        <img src="/icon.svg" alt="" className="size-12 mb-6" />
        <h1 className="text-4xl mb-1">AI Console</h1>
        <p className="text-muted-foreground mb-8 text-sm">Tu carpeta de conocimiento, desde cualquier sitio.</p>
        {setup ? (
          <p className="text-sm rounded-lg bg-muted p-4">
            Aún no hay ningún usuario. En el ordenador que sirve esta página, ejecuta{" "}
            <code className="font-mono">python3 -I _tools/portal-user.py add &lt;usuario&gt;</code> y teclea tú la contraseña.
          </p>
        ) : (
          <form onSubmit={submit} className="flex flex-col gap-5">
            <LabelInput label="Usuario" autoComplete="username" value={user} onChange={(e) => setUser(e.target.value)} required />
            <LabelInput label="Contraseña" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            <LabelInput label="Código de 6 cifras" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9 ]{6,7}" value={code} onChange={(e) => setCode(e.target.value)} required />
            <RichButton type="submit" size="lg" disabled={busy}>
              {busy ? <Spinner size="sm" /> : null}
              Entrar
            </RichButton>
            {passkeysAvailable() && (
              <button type="button" onClick={withPasskey} className="text-sm text-muted-foreground hover:text-foreground underline underline-offset-4">
                Entrar con passkey
              </button>
            )}
            <p role="alert" className="text-sm text-red-600 dark:text-red-400 min-h-5">{error}</p>
          </form>
        )}
      </div>
    </main>
  );
}
