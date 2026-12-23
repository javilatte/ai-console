import { useCallback, useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ChevronRight, FilePlus2, FileText, Folder, Pencil, Search, Trash2, Eye, Code2 } from "lucide-react";
import { useHotkeys } from "react-hotkeys-hook";
import { api, ApiError, type Entry, type FileData, type GitState, type Saved } from "@/api";
import { Badge } from "@/components/spell/badge";
import { RichButton } from "@/components/spell/rich-button";
import { Spinner } from "@/components/spell/spinner";
import { Kbd } from "@/components/spell/kbd";
import { GhostButton, Modal, Notice } from "@/components/ui";
import { cn } from "@/lib/utils";
import { ask } from "@/components/confirm";

type Hit = { path: string; line: number; text: string };
type Message = { tone: "ok" | "warn" | "bad" | "info"; text: string } | null;

function describeSave(r: Saved): Message {
  if (!r.committed) return { tone: "info", text: "Sin cambios: no había nada que guardar." };
  if (r.git.pushed) return { tone: "ok", text: "Guardado y subido. Los otros ordenadores lo verán en su próxima sincronización." };
  if (!r.git.hasRemote) return { tone: "info", text: "Guardado en este ordenador (la carpeta no tiene remoto de Git)." };
  return { tone: "warn", text: `Guardado en este ordenador, pero no se pudo subir: ${r.git.pushError || "sin conexión"}. Usa «Subir» en Git cuando vuelva la red.` };
}

function conflictText(e: ApiError): string {
  const files = (e.data.files as string[] | undefined) ?? [];
  return e.message + (files.length ? ` Archivos: ${files.join(", ")}.` : "");
}

function Tree({ dir, depth, showSystem, selected, onOpen, version }: { dir: string; depth: number; showSystem: boolean; selected: string | null; onOpen: (p: string) => void; version: number }) {
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [open, setOpen] = useState<Set<string>>(new Set());
  useEffect(() => {
    api<{ entries: Entry[] }>("/api/tree?dir=" + encodeURIComponent(dir)).then((r) => setEntries(r.entries)).catch(() => setEntries([]));
  }, [dir, version]);
  if (!entries) return null;
  const shown = depth === 0 && !showSystem ? entries.filter((e) => !/^[_.]/.test(e.name)) : entries;
  return (
    <ul className={cn(depth > 0 && "ml-3 border-l border-border pl-1.5")}>
      {shown.map((e) => {
        const isOpen = open.has(e.path);
        return (
          <li key={e.path}>
            <button
              type="button"
              title={e.path}
              onClick={() => {
                if (e.type === "dir") setOpen((s) => { const n = new Set(s); if (n.has(e.path)) n.delete(e.path); else n.add(e.path); return n; });
                else onOpen(e.path);
              }}
              className={cn(
                "w-full flex items-center gap-1.5 rounded-md px-1.5 py-1 text-left text-sm hover:bg-muted",
                selected === e.path && "bg-muted font-medium",
                e.type === "file" && !e.editable && "text-muted-foreground",
              )}
            >
              {e.type === "dir" ? <ChevronRight size={14} className={cn("shrink-0 transition-transform", isOpen && "rotate-90")} /> : <span className="w-3.5 shrink-0" />}
              {e.type === "dir" ? <Folder size={14} className="shrink-0 text-muted-foreground" /> : <FileText size={14} className="shrink-0 text-muted-foreground" />}
              <span className="truncate">{e.name}</span>
            </button>
            {e.type === "dir" && isOpen && <Tree dir={e.path} depth={depth + 1} showSystem={showSystem} selected={selected} onOpen={onOpen} version={version} />}
          </li>
        );
      })}
    </ul>
  );
}

export function Files({ openPath, onGit }: { openPath: string | null; onGit: (g: GitState) => void }) {
  const [selected, setSelected] = useState<string | null>(null);
  const [file, setFile] = useState<FileData | null>(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [raw, setRaw] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Message>(null);
  const [showSystem, setShowSystem] = useState(() => localStorage.getItem("showSystem") === "1");
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [treeVersion, setTreeVersion] = useState(0);
  const [creating, setCreating] = useState(false);
  const [sidebar, setSidebar] = useState(true);
  const dirty = editing && file !== null && draft !== file.content;
  const dirtyRef = useRef(dirty);
  dirtyRef.current = dirty;

  useEffect(() => {
    const guard = (e: BeforeUnloadEvent) => { if (dirtyRef.current) e.preventDefault(); };
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, []);

  const open = useCallback(async (path: string) => {
    if (dirtyRef.current && !(await ask({ title: "Cambios sin guardar", action: "Descartar", danger: true, cancel: "Seguir editando",
      body: <p>Si abres otro archivo, se pierden los cambios de este.</p> }))) return;
    setMessage(null);
    setEditing(false);
    setSelected(path);
    if (window.innerWidth < 768) setSidebar(false);
    try {
      setFile(await api<FileData>("/api/file?path=" + encodeURIComponent(path)));
    } catch (e) {
      setFile(null);
      setMessage({ tone: "bad", text: (e as Error).message });
    }
  }, []);

  useEffect(() => { if (openPath) open(openPath); }, [openPath, open]);

  async function startEditing() {
    if (!file) return;
    setBusy(true);
    setMessage(null);
    try {
      const g = await api<GitState>("/api/git/pull", {});  // bring what other computers saved before touching anything
      onGit(g);
      const fresh = await api<FileData>("/api/file?path=" + encodeURIComponent(file.path));
      setFile(fresh);
      setDraft(fresh.content);
      setEditing(true);
      if (g.offline) setMessage({ tone: "warn", text: "Sin conexión con el remoto: editas la copia de este ordenador." });
    } catch (e) {
      setMessage({ tone: "bad", text: e instanceof ApiError && e.status === 409 ? conflictText(e) : (e as Error).message });
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!file || !editing || busy) return;
    setBusy(true);
    try {
      const r = await api<Saved>("/api/file", { path: file.path, content: draft, base: file.sha }, "PUT");
      onGit(r.git);
      setFile({ ...file, content: draft, sha: r.sha ?? file.sha });
      setEditing(false);
      setMessage(r.warning ? { tone: "warn", text: r.warning } : describeSave(r));
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        setMessage({ tone: "bad", text: (e.data.conflict ? conflictText(e) : "Este archivo cambió en otro sitio mientras lo editabas.") + " Tu texto sigue en el editor: cópialo antes de recargar." });
      } else setMessage({ tone: "bad", text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!file || !(await ask({ title: "Borrar el archivo", action: "Borrar", danger: true,
      body: <p>«{file.path}» se mueve a la papelera de este ordenador y el borrado se sube con Git.</p> }))) return;
    try {
      const r = await api<Saved>("/api/delete", { path: file.path });
      onGit(r.git);
      setFile(null);
      setSelected(null);
      setTreeVersion((v) => v + 1);
      setMessage({ tone: "ok", text: "Borrado." });
    } catch (e) {
      setMessage({ tone: "bad", text: (e as Error).message });
    }
  }

  useHotkeys("mod+s", (e) => { e.preventDefault(); save(); }, { enableOnFormTags: ["textarea"], enabled: editing }, [editing, draft, file, busy]);

  useEffect(() => {
    const q = query.trim();
    if (q.length < 2) { setHits(null); return; }
    const t = setTimeout(() => {
      api<{ hits: Hit[] }>("/api/search?q=" + encodeURIComponent(q)).then((r) => setHits(r.hits)).catch(() => setHits([]));
    }, 250);
    return () => clearTimeout(t);
  }, [query]);

  const isMarkdown = file?.path.endsWith(".md") ?? false;

  return (
    <div className="flex flex-1 min-h-0">
      <aside className={cn("w-72 shrink-0 border-r border-border flex flex-col min-h-0 bg-background", !sidebar && "hidden", "max-md:fixed max-md:inset-y-0 max-md:left-0 max-md:top-14 max-md:z-30 max-md:w-[85vw] max-md:shadow-2xl")}>
        <div className="p-3 flex flex-col gap-2 border-b border-border">
          <label className="relative block">
            <Search size={15} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground" />
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Buscar en la carpeta" className="w-full h-9 rounded-lg border border-input bg-card pl-8 pr-3 text-sm outline-none focus:ring-2 focus:ring-ring" />
          </label>
          <div className="flex items-center justify-between">
            <label className="flex items-center gap-2 text-xs text-muted-foreground">
              <input type="checkbox" checked={showSystem} onChange={(e) => { setShowSystem(e.target.checked); localStorage.setItem("showSystem", e.target.checked ? "1" : "0"); }} />
              Carpetas del sistema
            </label>
            <GhostButton onClick={() => setCreating(true)} title="Nuevo archivo"><FilePlus2 size={15} /> Nuevo</GhostButton>
          </div>
        </div>
        <nav className="flex-1 overflow-y-auto p-2">
          {hits ? (
            hits.length ? (
              <ul className="flex flex-col gap-0.5">
                {hits.map((h, i) => (
                  <li key={i}>
                    <button type="button" onClick={() => open(h.path)} className="w-full text-left rounded-md px-2 py-1.5 hover:bg-muted">
                      <div className="text-xs text-muted-foreground truncate">{h.path}:{h.line}</div>
                      <div className="text-sm truncate">{h.text}</div>
                    </button>
                  </li>
                ))}
              </ul>
            ) : <p className="text-sm text-muted-foreground p-2">Nada encontrado.</p>
          ) : (
            <Tree dir="" depth={0} showSystem={showSystem} selected={selected} onOpen={open} version={treeVersion} />
          )}
        </nav>
      </aside>

      <section className="flex-1 min-w-0 overflow-y-auto">
        <div className="sticky top-0 z-10 bg-background/85 backdrop-blur border-b border-border px-5 h-12 flex items-center gap-2">
          <GhostButton onClick={() => setSidebar((s) => !s)} className="md:hidden" aria-label="Mostrar u ocultar el árbol"><Folder size={16} /></GhostButton>
          <span className="truncate text-sm text-muted-foreground flex-1">{file?.path ?? "Elige un archivo"}</span>
          {file && !file.editable && <Badge variant="secondary">{file.generated ? "generado" : file.third ? "de terceros" : "solo lectura"}</Badge>}
          {file && isMarkdown && !editing && (
            <GhostButton onClick={() => setRaw((r) => !r)} title={raw ? "Ver como texto" : "Ver el Markdown"}>{raw ? <Eye size={15} /> : <Code2 size={15} />}</GhostButton>
          )}
          {file?.editable && !editing && (
            <>
              <GhostButton onClick={remove} title="Borrar"><Trash2 size={15} /></GhostButton>
              <RichButton size="sm" onClick={startEditing} disabled={busy}>{busy ? <Spinner size="sm" /> : <Pencil size={14} />}Editar</RichButton>
            </>
          )}
          {editing && (
            <>
              <GhostButton onClick={async () => {
                if (dirty && !(await ask({ title: "Descartar los cambios", action: "Descartar", danger: true, cancel: "Seguir editando",
                  body: <p>Vuelves a la versión guardada y se pierde lo que has escrito.</p> }))) return;
                setEditing(false);
                setMessage(null);
              }}>Cancelar</GhostButton>
              <RichButton size="sm" color="emerald" onClick={save} disabled={busy || !dirty}>
                {busy ? <Spinner size="sm" /> : null}Guardar <Kbd keys={["mod", "s"].map((k) => (k === "mod" ? (navigator.platform.includes("Mac") ? "cmd" : "ctrl") : k))} className="hidden sm:inline-flex" />
              </RichButton>
            </>
          )}
        </div>
        <div className="px-5 sm:px-10 py-8">
          {message && <div className="mb-6"><Notice tone={message.tone}>{message.text}</Notice></div>}
          {!file ? (
            <div className="max-w-md text-muted-foreground">
              <h1 className="text-3xl text-foreground mb-3">Tu carpeta</h1>
              <p className="text-sm">Abre un archivo del árbol para leerlo. Al editar, la web trae antes lo que guardaron tus otros ordenadores; al guardar, hace commit de ese archivo y lo sube.</p>
            </div>
          ) : editing ? (
            <textarea
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              spellCheck
              autoFocus
              className="w-full min-h-[70dvh] resize-y rounded-xl border border-input bg-card p-4 font-mono text-[13.5px] leading-relaxed outline-none focus:ring-2 focus:ring-ring"
            />
          ) : isMarkdown && !raw ? (
            <article className="prose-note">
              <Markdown remarkPlugins={[remarkGfm]} skipHtml>{file.content.replace(/^---\n[\s\S]*?\n---\n/, "")}</Markdown>
            </article>
          ) : (
            <pre className="font-mono text-[13px] leading-relaxed whitespace-pre-wrap break-words">{file.content}</pre>
          )}
        </div>
      </section>

      {creating && <NewFile near={selected} onClose={() => setCreating(false)} onCreated={(p, g) => { setCreating(false); onGit(g); setTreeVersion((v) => v + 1); open(p); }} />}
    </div>
  );
}

function NewFile({ near, onClose, onCreated }: { near: string | null; onClose: () => void; onCreated: (path: string, git: GitState) => void }) {
  const base = near && near.includes("/") ? near.slice(0, near.lastIndexOf("/") + 1) : "";
  const [path, setPath] = useState(base);
  const [error, setError] = useState("");
  async function create() {
    setError("");
    try {
      const r = await api<Saved>("/api/new", { path: path.trim() });
      onCreated(r.path ?? path.trim(), r.git);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  return (
    <Modal title="Nuevo archivo" onClose={onClose}>
      <p className="text-sm text-muted-foreground mb-3">Antes de crear un Markdown, piensa si seguirá siendo verdad dentro de tres meses.</p>
      <input autoFocus value={path} onChange={(e) => setPath(e.target.value)} onKeyDown={(e) => e.key === "Enter" && create()} placeholder="proyectos/mi-app/decisiones/0001-titulo.md" className="w-full h-10 rounded-lg border border-input bg-card px-3 font-mono text-sm outline-none focus:ring-2 focus:ring-ring" />
      {error && <p role="alert" className="text-sm text-red-600 dark:text-red-400 mt-2">{error}</p>}
      <div className="flex justify-end mt-4"><RichButton onClick={create}>Crear</RichButton></div>
    </Modal>
  );
}
