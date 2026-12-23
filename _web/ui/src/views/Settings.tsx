import { useEffect, useState } from "react";
import { api, ApiError } from "@/api";
import { passkeyMessage, passkeyRegister, passkeysAvailable } from "@/passkeys";
import { RichButton } from "@/components/spell/rich-button";
import { GhostButton, Modal } from "@/components/ui";
import { cn } from "@/lib/utils";
import { ask } from "@/components/confirm";

export type Theme = "auto" | "light" | "dark";

export function applyTheme(t: Theme) {
  const dark = t === "dark" || (t === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
}

type Passkey = { id: string; label: string; created: number; last_used: number | null };

export function Settings({ user, theme, setTheme, onLogout, onClose }: { user: string; theme: Theme; setTheme: (t: Theme) => void; onLogout: () => void; onClose: () => void }) {
  const [keys, setKeys] = useState<Passkey[] | null>(null);
  const [label, setLabel] = useState("");
  const [error, setError] = useState("");
  const load = () => api<{ passkeys: Passkey[] }>("/api/passkeys").then((r) => setKeys(r.passkeys)).catch((e) => setError((e as Error).message));
  useEffect(() => { load(); }, []);

  async function add() {
    setError("");
    try {
      await passkeyRegister(label);
      setLabel("");
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : passkeyMessage(e));
    }
  }

  async function remove(p: Passkey) {
    if (!(await ask({ title: "Quitar la passkey", action: "Quitar", danger: true,
      body: <p>«{p.label}» dejará de servir para entrar. Podrás añadirla de nuevo cuando quieras.</p> }))) return;
    await api("/api/passkey/remove", { id: p.id }).catch((e) => setError((e as Error).message));
    load();
  }

  return (
    <Modal title="Ajustes" onClose={onClose}>
      <p className="text-sm text-muted-foreground mb-5">Has entrado como <strong className="text-foreground">{user}</strong>.</p>

      <h3 className="text-lg mb-2">Tema</h3>
      <div className="inline-flex rounded-lg bg-muted p-1 text-sm mb-6">
        {(["auto", "light", "dark"] as const).map((t) => (
          <button key={t} type="button" onClick={() => setTheme(t)} className={cn("px-3 h-8 rounded-md", theme === t ? "bg-card shadow-sm" : "text-muted-foreground")}>
            {t === "auto" ? "Automático" : t === "light" ? "Claro" : "Oscuro"}
          </button>
        ))}
      </div>

      <h3 className="text-lg mb-2">Passkeys</h3>
      <ul className="flex flex-col gap-1.5 mb-3">
        {keys?.length === 0 && <li className="text-sm text-muted-foreground">Aún no hay ninguna.</li>}
        {keys?.map((p) => (
          <li key={p.id} className="flex items-center gap-2 text-sm">
            <span className="flex-1 truncate">{p.label}</span>
            <span className="text-xs text-muted-foreground">{p.last_used ? "usada el " + new Date(p.last_used * 1000).toLocaleDateString("es-ES") : "sin usar"}</span>
            <GhostButton onClick={() => remove(p)}>Quitar</GhostButton>
          </li>
        ))}
      </ul>
      {passkeysAvailable() ? (
        <div className="flex gap-2 mb-2">
          <input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Nombre (p. ej. iPhone)" className="flex-1 h-9 rounded-lg border border-input bg-card px-3 text-sm outline-none focus:ring-2 focus:ring-ring" />
          <RichButton size="sm" onClick={add}>Añadir</RichButton>
        </div>
      ) : <p className="text-xs text-muted-foreground mb-2">Este navegador o esta dirección no permite passkeys (hace falta https).</p>}
      {error && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{error}</p>}

      <div className="flex justify-end mt-6"><RichButton color="red" size="sm" onClick={onLogout}>Salir</RichButton></div>
    </Modal>
  );
}
