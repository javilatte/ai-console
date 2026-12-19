import { useState, type FormEvent } from "react";
import { Fingerprint } from "lucide-react";
import { api, ApiError, setCsrf } from "@/api";
import { passkeyLogin, passkeyMessage, passkeysAvailable } from "@/passkeys";
import { LeafShadow } from "@/components/knowns/leaf-shadow";
import { LabelInput } from "@/components/spell/label-input";
import { RichButton } from "@/components/spell/rich-button";
import { Spinner } from "@/components/spell/spinner";

export function Login({ setup, onIn }: { setup: boolean; onIn: (user: string) => void }) {
  const [user, setUser] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<"" | "password" | "passkey">("");
  const withPasskeys = passkeysAvailable();

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setBusy("password");
    try {
      const r = await api<{ user: string; csrf: string }>("/api/login", { user, password, code });
      setCsrf(r.csrf);
      onIn(r.user);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function withPasskey() {
    setError("");
    setBusy("passkey");
    try {
      const r = await passkeyLogin();
      setCsrf(r.csrf);
      onIn(r.user);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : passkeyMessage(err));
    } finally {
      setBusy("");
    }
  }

  return (
    <main className="min-h-dvh grid place-items-center p-4 sm:p-8">
      <section className="w-full max-w-4xl overflow-hidden rounded-3xl border border-border bg-card shadow-2xl shadow-black/10 dark:shadow-black/40 grid md:grid-cols-2">
        {/* Decorative: dappled leaf shadows, still under reduced motion, paused when offscreen */}
        <LeafShadow
          variant="grass"
          edge="bleed"
          wind={1}
          density={0.58}
          softness={0.55}
          angle={-35}
          seed={13}
          interactive={false}
          className="h-40 md:h-auto md:min-h-[560px]"
        >
          <div className="absolute inset-x-0 bottom-0 p-6 sm:p-8 bg-gradient-to-t from-black/55 via-black/20 to-transparent text-white max-md:hidden">
            <h1 className="text-4xl leading-tight">AI Console</h1>
            <p className="text-sm text-white/85 mt-1">Tu carpeta de conocimiento, desde cualquier sitio.</p>
          </div>
        </LeafShadow>

        <div className="flex flex-col justify-center px-6 py-8 sm:px-10 sm:py-12">
          <img src="/icon.svg" alt="" className="size-10 mb-5" />
          <h2 className="text-3xl mb-1">Entrar</h2>
          <p className="text-sm text-muted-foreground mb-7 md:hidden">AI Console · tu carpeta de conocimiento.</p>
          <p className="text-sm text-muted-foreground mb-7 max-md:hidden">Con tu passkey, o con tu contraseña y el código de tu app.</p>

          {setup ? (
            <p className="text-sm rounded-lg bg-muted p-4">
              Aún no hay ningún usuario. En el ordenador que sirve esta página, ejecuta{" "}
              <code className="font-mono">python3 -I _tools/portal-user.py add &lt;usuario&gt;</code> y teclea tú la contraseña.
            </p>
          ) : (
            <>
              {withPasskeys && (
                <>
                  <RichButton type="button" size="lg" className="w-full" onClick={withPasskey} disabled={busy !== ""}>
                    {busy === "passkey" ? <Spinner size="sm" /> : <Fingerprint size={18} />}
                    Entrar con passkey
                  </RichButton>
                  <div className="flex items-center gap-3 my-6 text-xs text-muted-foreground" aria-hidden="true">
                    <span className="h-px flex-1 bg-border" />o con contraseña<span className="h-px flex-1 bg-border" />
                  </div>
                </>
              )}
              <form onSubmit={submit} className="flex flex-col gap-4">
                <LabelInput label="Usuario" autoComplete="username" value={user} onChange={(e) => setUser(e.target.value)} required />
                <LabelInput label="Contraseña" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
                <LabelInput label="Código de 6 cifras" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9 ]{6,7}" value={code} onChange={(e) => setCode(e.target.value)} required />
                <RichButton type="submit" size="lg" color={withPasskeys ? "neutral" : undefined} className="w-full" disabled={busy !== ""}>
                  {busy === "password" ? <Spinner size="sm" /> : null}
                  Entrar
                </RichButton>
              </form>
            </>
          )}
          <p role="alert" className="text-sm text-red-600 dark:text-red-400 min-h-5 mt-4">{error}</p>
        </div>
      </section>
    </main>
  );
}
