import { useState } from "react";
import { api, ApiError, type GitState } from "@/api";
import { Badge } from "@/components/spell/badge";
import { RichButton } from "@/components/spell/rich-button";
import { Spinner } from "@/components/spell/spinner";
import { Modal, Notice } from "@/components/ui";

export function gitSummary(g: GitState | null): { label: string; variant: "green" | "amber" | "red" | "secondary" } {
  if (!g) return { label: "Git…", variant: "secondary" };
  if (g.stuck) return { label: "Git bloqueado", variant: "red" };
  if (!g.hasRemote) return { label: "Sin remoto", variant: "secondary" };
  if (g.offline) return { label: "Sin conexión", variant: "amber" };
  if (g.ahead) return { label: `${g.ahead} sin subir`, variant: "amber" };
  if (g.behind) return { label: `${g.behind} por traer`, variant: "amber" };
  return { label: "Al día", variant: "green" };
}

export function GitPanel({ git, onGit, onClose }: { git: GitState | null; onGit: (g: GitState) => void; onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "ok" | "warn" | "bad"; text: string } | null>(null);

  async function run(path: "/api/git/pull" | "/api/git/push") {
    setBusy(true);
    setMessage(null);
    try {
      const g = await api<GitState>(path, {});
      onGit(g);
      if (path === "/api/git/push") setMessage(g.pushed ? { tone: "ok", text: "Subido." } : g.pushError ? { tone: "warn", text: `No se pudo subir: ${g.pushError}` } : { tone: "ok", text: "No había nada que subir." });
      else setMessage(g.offline ? { tone: "warn", text: "Sin conexión con el remoto." } : { tone: "ok", text: "Al día con el remoto." });
    } catch (e) {
      const files = e instanceof ApiError ? ((e.data.files as string[] | undefined) ?? []) : [];
      setMessage({ tone: "bad", text: (e as Error).message + (files.length ? ` Archivos: ${files.join(", ")}.` : "") });
    } finally {
      setBusy(false);
    }
  }

  const s = gitSummary(git);
  return (
    <Modal title="Git" onClose={onClose}>
      {git && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm mb-4">
          <dt className="text-muted-foreground">Estado</dt><dd><Badge variant={s.variant}>{s.label}</Badge></dd>
          <dt className="text-muted-foreground">Rama</dt><dd className="font-mono">{git.branch}{git.upstream ? ` → ${git.upstream}` : ""}</dd>
          <dt className="text-muted-foreground">Por subir</dt><dd>{git.ahead}</dd>
          <dt className="text-muted-foreground">Por traer</dt><dd>{git.behind}</dd>
        </dl>
      )}
      {git?.stuck && <div className="mb-4"><Notice tone="bad">Git está a medio fusionar en el ordenador de la carpeta. La web no edita hasta que lo resuelvas a mano (<code className="font-mono">git status</code>).</Notice></div>}
      {git && git.changes.length > 0 && (
        <div className="mb-4">
          <h3 className="text-lg mb-1.5">Cambios sin commit</h3>
          <p className="text-xs text-muted-foreground mb-2">Los dejó otra herramienta o un agente. La web no los mezcla con los tuyos: la sincronización periódica o tú decidís qué hacer con ellos.</p>
          <ul className="font-mono text-xs flex flex-col gap-1 max-h-48 overflow-y-auto">
            {git.changes.map((c) => <li key={c.path}><span className="text-muted-foreground w-6 inline-block">{c.state}</span>{c.path}</li>)}
          </ul>
        </div>
      )}
      {message && <div className="mb-4"><Notice tone={message.tone}>{message.text}</Notice></div>}
      <div className="flex gap-2 justify-end">
        <RichButton size="sm" color="neutral" disabled={busy || !git?.hasRemote} onClick={() => run("/api/git/pull")}>{busy && <Spinner size="sm" />}Traer cambios</RichButton>
        <RichButton size="sm" disabled={busy || !git?.hasRemote} onClick={() => run("/api/git/push")}>Subir</RichButton>
      </div>
    </Modal>
  );
}
