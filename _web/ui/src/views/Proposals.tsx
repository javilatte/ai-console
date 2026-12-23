import { useEffect, useState } from "react";
import { api, hace, type GitState, type ProposalSet, type Saved } from "@/api";
import { Badge } from "@/components/spell/badge";
import { RichButton } from "@/components/spell/rich-button";
import { GhostButton, Notice } from "@/components/ui";
import { ask } from "@/components/confirm";

export function Proposals({ onOpenFile, onChanged, onGit }: { onOpenFile: (path: string) => void; onChanged: () => void; onGit: (g: GitState) => void }) {
  const [sets, setSets] = useState<ProposalSet[] | null>(null);
  const [message, setMessage] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const load = () => api<{ sets: ProposalSet[] }>("/api/proposals").then((r) => setSets(r.sets)).catch((e) => setMessage({ tone: "bad", text: (e as Error).message }));
  useEffect(() => { load(); }, []);

  async function apply(set: ProposalSet) {
    const usable = set.files.filter((f) => !f.error);
    const refused = set.files.filter((f) => f.error);
    const changed = usable.filter((f) => f.status !== "igual");
    const sensitive = changed.some((f) => f.sensitive);
    if (!(await ask({ title: `Aplicar «${set.name}»`, action: "Aplicar y subir", body: <>
      <p>Se escribirán estos archivos, se hará commit y se subirán:</p>
      <ul className="font-mono text-xs text-foreground flex flex-col gap-1">
        {changed.map((f) => <li key={f.path} className="break-all">{f.sensitive && <span className="text-amber-600 dark:text-amber-400">⚠ </span>}{f.path}</li>)}
      </ul>
      {sensitive && <Notice tone="warn">⚠ cambia reglas o instrucciones que seguirán los agentes. Léelo antes de aplicar.</Notice>}
      {refused.length > 0 && <p>{refused.length} archivo(s) no se pueden aplicar y se borrarán con la propuesta.</p>}
    </> }))) return;
    try {
      const r = await api<Saved & { applied: string[] }>("/api/proposals/apply", { name: set.name, digest: set.digest, skip: refused.length > 0 });
      onGit(r.git);
      setMessage({ tone: "ok", text: `Aplicada «${set.name}»: ${r.applied.length} archivo(s).` });
      onChanged();
      load();
    } catch (e) {
      setMessage({ tone: "bad", text: (e as Error).message });
    }
  }

  async function discard(set: ProposalSet) {
    if (!(await ask({ title: `Descartar «${set.name}»`, action: "Descartar", danger: true,
      body: <p>Se borra la propuesta sin aplicar nada.</p> }))) return;
    try {
      await api("/api/proposals/discard", { name: set.name });
      onChanged();
      load();
    } catch (e) {
      setMessage({ tone: "bad", text: (e as Error).message });
    }
  }

  return (
    <div className="flex-1 overflow-y-auto px-5 sm:px-10 py-8 max-w-3xl">
      <h1 className="text-4xl mb-1">Propuestas</h1>
      <p className="text-sm text-muted-foreground mb-8">Cambios que un agente dejó para que los revises, con su origen. Nada entra en tu carpeta hasta que lo apliques; puedes abrir cada archivo y editarlo antes.</p>
      {message && <div className="mb-6"><Notice tone={message.tone}>{message.text}</Notice></div>}
      {sets && !sets.length && (
        <div className="rounded-2xl border border-dashed border-border p-8 text-center">
          <p className="text-sm font-medium mb-1">Nada pendiente de revisar</p>
          <p className="text-sm text-muted-foreground">Cuando un agente proponga conocimiento al cerrar una sesión, aparecerá aquí con su origen.</p>
        </div>
      )}
      <div className="flex flex-col gap-4">
        {sets?.map((set) => {
          const usable = set.files.filter((f) => !f.error).length;
          const refused = set.files.length - usable;
          return (
            <article key={set.name} className="rounded-2xl border border-border bg-card p-5">
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2 mb-1">
                <h2 className="text-2xl">{set.origin?.title || set.name}</h2>
                {set.stale && <Badge variant="amber">Sin revisar desde hace {set.age_days} días</Badge>}
              </div>
              <p className="text-xs text-muted-foreground mb-4">
                {set.origin
                  ? <>Desde <strong className="text-foreground">{set.origin.device}</strong> ({set.origin.profile === "empresa" ? "empresa: aprobada a mano allí, sin revisar aquí"
                    : set.origin.profile === "ideas" ? "asistente de fuera: solo ideas, sin revisar aquí" : "propio"})
                    {set.origin.projects?.length ? <> · proyecto {set.origin.projects.join(", ")}</> : null}
                    {set.origin.scopes?.length ? <> · ámbito {set.origin.scopes.join(", ")}</> : null}
                    {" · "}{hace(set.origin.t)}{set.origin.reason ? <> · {set.origin.reason}</> : null}</>
                  : <>Dejada en este equipo, {set.age_days ? `hace ${set.age_days} días` : "hoy"}.</>}
              </p>
              <ul className="flex flex-col gap-1.5 mb-4">
                {set.files.map((f) => (
                  <li key={f.path} className="flex items-center gap-2 text-sm">
                    <Badge variant={f.error ? "red" : f.sensitive ? "amber" : f.status === "nuevo" ? "green" : "secondary"}>{f.error ? "no se puede" : f.status}</Badge>
                    <button type="button" title="Abrir y editar antes de aplicar" onClick={() => onOpenFile(`_propuestas/${set.name}/${f.path}`)} className="font-mono text-[13px] truncate hover:underline">{f.path}</button>
                    <span className="text-xs text-muted-foreground shrink-0">editar</span>
                    {f.error && <span className="text-xs text-muted-foreground truncate">{f.error}</span>}
                  </li>
                ))}
              </ul>
              {!usable && <p className="text-sm text-muted-foreground mb-3">Nada de esto se puede aplicar desde la web. Si ya no lo quieres, descártalo; si sí, muévelo a mano.</p>}
              <div className="flex gap-2">
                {usable > 0 && <RichButton size="sm" color="emerald" onClick={() => apply(set)}>{refused ? `Aplicar ${usable} y dejar ${refused} fuera` : "Aplicar"}</RichButton>}
                <GhostButton onClick={() => discard(set)}>Descartar</GhostButton>
              </div>
            </article>
          );
        })}
      </div>
    </div>
  );
}
