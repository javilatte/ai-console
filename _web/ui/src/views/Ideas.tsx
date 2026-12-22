import { useCallback, useEffect, useState } from "react";
import { Lightbulb } from "lucide-react";
import { api, type Idea } from "@/api";
import { Badge } from "@/components/spell/badge";
import { RichButton } from "@/components/spell/rich-button";
import { Spinner } from "@/components/spell/spinner";
import { GhostButton, Notice } from "@/components/ui";
import { cn } from "@/lib/utils";

const STATES: Record<string, { label: string; variant: "blue" | "amber" | "green" | "secondary" | "purple" }> = {
  "nueva": { label: "Nueva", variant: "blue" },
  "en-revision": { label: "En revisión", variant: "amber" },
  "aceptada": { label: "Aceptada", variant: "green" },
  "descartada": { label: "Descartada", variant: "secondary" },
  "incorporada": { label: "Incorporada al plan", variant: "purple" },
};

export function Ideas({ onProposals }: { onProposals: () => void }) {
  const [ideas, setIdeas] = useState<Idea[] | null>(null);
  const [filter, setFilter] = useState("todas");
  const [message, setMessage] = useState<{ tone: "ok" | "warn" | "bad"; text: string } | null>(null);
  const [targets, setTargets] = useState<Record<string, string>>({});

  const load = useCallback(() => {
    api<{ ideas: Idea[] }>("/api/ideas").then((r) => setIdeas(r.ideas))
      .catch((e) => setMessage({ tone: "bad", text: (e as Error).message }));
  }, []);
  useEffect(load, [load]);

  async function setState(idea: Idea, estado: string) {
    setMessage(null);
    try {
      await api("/api/ideas/state", { path: idea.path, estado });
      load();
    } catch (e) {
      setMessage({ tone: "bad", text: (e as Error).message });
    }
  }

  async function incorporate(idea: Idea) {
    const target = (targets[idea.path] ?? (idea.proyecto ? `proyectos/${idea.proyecto}/plan.md` : "")).trim();
    if (!target) { setMessage({ tone: "warn", text: "Di a qué plan va la idea: la ruta del archivo del proyecto." }); return; }
    setMessage(null);
    try {
      const r = await api<{ proposal: string }>("/api/ideas/incorporate", { path: idea.path, target });
      setMessage({ tone: "ok", text: `Propuesta «${r.proposal}» creada sobre ${target}. El plan no se ha tocado: revísala en Propuestas y aplícala si te convence.` });
      onProposals();
      load();
    } catch (e) {
      setMessage({ tone: "bad", text: (e as Error).message });
    }
  }

  const shown = (ideas ?? []).filter((i) => filter === "todas" || i.estado === filter);
  const counts = (ideas ?? []).reduce<Record<string, number>>((acc, i) => ({ ...acc, [i.estado]: (acc[i.estado] ?? 0) + 1 }), {});

  return (
    <div className="flex-1 overflow-y-auto px-5 sm:px-10 py-8">
      <div className="max-w-3xl mx-auto">
        <h1 className="text-4xl mb-1">Ideas</h1>
        <p className="text-sm text-muted-foreground mb-6 max-w-xl">
          Lo que vas pasando en conversación con «añade esto a ideas». Una idea aceptada entra en el plan
          de su proyecto solo como propuesta revisable, nunca editando el plan directamente.
        </p>
        {message && <div className="mb-6"><Notice tone={message.tone}>{message.text}</Notice></div>}
        {!ideas && !message && <div className="py-16 grid place-items-center"><Spinner /></div>}
        {ideas && (
          <>
            <div className="flex flex-wrap gap-1.5 mb-6" role="tablist" aria-label="Filtrar por estado">
              {["todas", ...Object.keys(STATES)].map((s) => (
                <button key={s} type="button" role="tab" aria-selected={filter === s} onClick={() => setFilter(s)}
                  className={cn("rounded-lg px-2.5 h-8 text-sm", filter === s ? "bg-muted text-foreground" : "text-muted-foreground hover:text-foreground")}>
                  {s === "todas" ? "Todas" : STATES[s].label}
                  {s !== "todas" && counts[s] ? <span className="ml-1.5 text-xs text-muted-foreground">{counts[s]}</span> : null}
                </button>
              ))}
            </div>
            {!shown.length && (
              <div className="rounded-2xl border border-dashed border-border p-8 text-center">
                <Lightbulb className="mx-auto mb-3 text-muted-foreground" size={28} />
                <p className="text-sm font-medium mb-1">{ideas.length ? "Ninguna idea en este estado" : "Todavía no hay ideas"}</p>
                <p className="text-sm text-muted-foreground">
                  {ideas.length ? "Prueba con otro filtro." : "Di «añade esto a ideas» en una conversación, o usa el cliente: cliente.py idea add."}
                </p>
              </div>
            )}
            <div className="flex flex-col gap-3">
              {shown.map((idea) => {
                const s = STATES[idea.estado] ?? STATES.nueva;
                const body = idea.text.replace(/^#.*$/m, "").trim();
                return (
                  <article key={idea.path} className="rounded-2xl border border-border bg-card p-5">
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-2 mb-2">
                      <h2 className="text-xl leading-tight">{idea.title}</h2>
                      <Badge variant={s.variant}>{s.label}</Badge>
                      {idea.proyecto && <Badge variant="secondary">{idea.proyecto}</Badge>}
                      <span className="ml-auto text-xs text-muted-foreground">
                        {idea.fecha ? new Date(idea.fecha + "T12:00:00").toLocaleDateString("es-ES", { day: "numeric", month: "short", year: "numeric" }) : ""}{idea.origen ? ` · desde ${idea.origen}` : ""}
                      </span>
                    </div>
                    {body && <p className="text-sm leading-relaxed text-muted-foreground whitespace-pre-wrap mb-4">{body}</p>}
                    <div className="flex flex-wrap items-center gap-1.5">
                      {idea.estado !== "aceptada" && idea.estado !== "incorporada" && (
                        <RichButton size="sm" color="emerald" onClick={() => setState(idea, "aceptada")}>Aceptar</RichButton>
                      )}
                      {idea.estado === "nueva" && <GhostButton onClick={() => setState(idea, "en-revision")}>En revisión</GhostButton>}
                      {idea.estado !== "descartada" && idea.estado !== "incorporada" && (
                        <GhostButton onClick={() => setState(idea, "descartada")}>Descartar</GhostButton>
                      )}
                      {idea.estado === "descartada" && <GhostButton onClick={() => setState(idea, "nueva")}>Recuperar</GhostButton>}
                    </div>
                    {(idea.estado === "aceptada" || idea.estado === "en-revision") && (
                      <div className="flex flex-wrap gap-2 mt-4 pt-4 border-t border-border/70">
                        <input value={targets[idea.path] ?? (idea.proyecto ? `proyectos/${idea.proyecto}/plan.md` : "")}
                          onChange={(e) => setTargets({ ...targets, [idea.path]: e.target.value })}
                          placeholder="Plan destino (p. ej. proyectos/optimia/plan.md)"
                          className="flex-1 min-w-56 h-9 rounded-lg border border-input bg-background px-3 font-mono text-[13px] outline-none focus:ring-2 focus:ring-ring" />
                        <RichButton size="sm" onClick={() => incorporate(idea)}>Incorporar al plan como propuesta</RichButton>
                      </div>
                    )}
                  </article>
                );
              })}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
