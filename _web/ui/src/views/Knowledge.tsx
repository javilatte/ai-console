import { useEffect, useMemo, useState } from "react";
import { api, type Concept, type Knowledge as KnowledgeData } from "@/api";
import { Badge } from "@/components/spell/badge";
import { Spinner } from "@/components/spell/spinner";
import { Notice } from "@/components/ui";
import { cn } from "@/lib/utils";

const STATE: Record<string, { label: string; variant: "amber" | "sky" | "emerald" | "violet" }> = {
  nuevo: { label: "Nuevo", variant: "amber" },
  visto: { label: "Visto", variant: "sky" },
  comprendido: { label: "Comprendido", variant: "emerald" },
  dominado: { label: "Dominado", variant: "violet" },
};

function ConceptCard({ c, byId, onOpen }: { c: Concept; byId: Map<string, Concept>; onOpen: () => void }) {
  const s = STATE[c.estado] ?? STATE.nuevo;
  return (
    <button type="button" onClick={onOpen} className={cn("w-full text-left rounded-xl border bg-card p-3.5 hover:shadow-md transition-shadow", c.debt ? "border-amber-300 dark:border-amber-800" : "border-border")}>
      <div className="flex items-center gap-2 mb-1.5">
        <Badge variant={s.variant}>{s.label}</Badge>
        {c.due && <Badge variant="rose">Toca repasar</Badge>}
      </div>
      <div className="text-sm font-medium leading-snug">{c.title}</div>
      {c.premisas.length > 0 && (
        <div className="text-xs text-muted-foreground mt-1.5">Se apoya en: {c.premisas.map((p) => byId.get(p)?.title ?? p).join(", ")}</div>
      )}
    </button>
  );
}

export function Knowledge({ onOpenFile }: { onOpenFile: (path: string) => void }) {
  const [data, setData] = useState<KnowledgeData | null>(null);
  const [error, setError] = useState("");
  const [view, setView] = useState<"debt" | "map">("debt");
  useEffect(() => {
    api<KnowledgeData>("/api/knowledge").then(setData).catch((e) => setError((e as Error).message));
  }, []);
  const byId = useMemo(() => new Map((data?.nodes ?? []).map((n) => [n.id, n])), [data]);
  const levels = useMemo(() => {
    const out: Concept[][] = [];
    for (const n of data?.nodes ?? []) (out[n.nivel] ??= []).push(n);
    return out.filter(Boolean);
  }, [data]);

  if (error) return <div className="p-8"><Notice tone="bad">{error}</Notice></div>;
  if (!data) return <div className="p-8"><Spinner /></div>;
  const debt = data.debt.map((id) => byId.get(id)).filter((c): c is Concept => !!c);
  const open = (c: Concept) => onOpenFile(`aprendizaje/mapa/${c.id}.md`);

  return (
    <div className="flex-1 overflow-y-auto px-5 sm:px-10 py-8">
      <header className="flex flex-wrap items-end justify-between gap-4 mb-8">
        <div>
          <h1 className="text-4xl mb-1">Conocimiento</h1>
          <p className="text-sm text-muted-foreground">
            {data.nodes.length} conceptos · {data.debt.length} en deuda{data.due.length ? ` · ${data.due.length} por repasar` : ""}
          </p>
        </div>
        <div className="inline-flex rounded-lg bg-muted p-1 text-sm">
          {(["debt", "map"] as const).map((v) => (
            <button key={v} type="button" onClick={() => setView(v)} className={cn("px-3 h-8 rounded-md", view === v ? "bg-card shadow-sm" : "text-muted-foreground")}>
              {v === "debt" ? "Deuda" : "Mapa"}
            </button>
          ))}
        </div>
      </header>
      {data.nodes.length === 0 ? (
        <div className="max-w-md text-sm text-muted-foreground">
          <h2 className="text-2xl text-foreground mb-2">Aún no hay conceptos</h2>
          Cada vez que una tarea introduce algo que todavía no has entendido, aparece aquí como deuda. Se salda con «enséñame esto» o con un repaso.
        </div>
      ) : view === "debt" ? (
        debt.length ? (
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3 max-w-5xl">{debt.map((c) => <ConceptCard key={c.id} c={c} byId={byId} onOpen={() => open(c)} />)}</div>
        ) : <Notice tone="ok">Sin deuda: entiendes todo lo que ha entrado en tus proyectos.</Notice>
      ) : (
        <div className="flex gap-5 overflow-x-auto pb-4">
          {levels.map((lvl, i) => (
            <div key={i} className="w-64 shrink-0 flex flex-col gap-3">
              <div className="text-xs uppercase tracking-wide text-muted-foreground">{i === 0 ? "Base" : `Nivel ${i}`}</div>
              {lvl.map((c) => <ConceptCard key={c.id} c={c} byId={byId} onOpen={() => open(c)} />)}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
