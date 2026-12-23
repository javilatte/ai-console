import { useCallback, useEffect, useState } from "react";
import { BookOpen, FolderTree, Inbox, Lightbulb, MonitorSmartphone, Settings as SettingsIcon } from "lucide-react";
import { api, setCsrf, whenLoggedOut, type GitState, type ProposalSet } from "@/api";
import { Badge } from "@/components/spell/badge";
import { Spinner } from "@/components/spell/spinner";
import { cn } from "@/lib/utils";
import { Files } from "@/views/Files";
import { GitPanel, gitSummary } from "@/views/GitPanel";
import { Knowledge } from "@/views/Knowledge";
import { Login } from "@/views/Login";
import { Devices } from "@/views/Devices";
import { Ideas } from "@/views/Ideas";
import { Proposals } from "@/views/Proposals";
import { applyTheme, Settings, type Theme } from "@/views/Settings";
import { ConfirmHost } from "@/components/confirm";

type Tab = "files" | "knowledge" | "proposals" | "ideas" | "devices";
type Session = { authenticated: boolean; user?: string; csrf?: string; setup?: boolean };

export function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [tab, setTab] = useState<Tab>("files");
  const [openPath, setOpenPath] = useState<string | null>(null);
  const [git, setGit] = useState<GitState | null>(null);
  const [pending, setPending] = useState(0);
  const [panel, setPanel] = useState<"git" | "settings" | null>(null);
  const [theme, setThemeState] = useState<Theme>(() => (localStorage.getItem("theme") as Theme) || "auto");

  const setTheme = (t: Theme) => { localStorage.setItem("theme", t); setThemeState(t); };
  useEffect(() => {
    applyTheme(theme);
    const mq = matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => applyTheme(theme);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [theme]);

  const check = useCallback(() => {
    api<Session>("/api/session").then((s) => { if (s.csrf) setCsrf(s.csrf); setSession(s); }).catch(() => setSession({ authenticated: false }));
  }, []);
  useEffect(() => { whenLoggedOut(() => setSession({ authenticated: false })); check(); }, [check]);

  const refreshProposals = useCallback(() => {
    api<{ sets: ProposalSet[] }>("/api/proposals").then((r) => setPending(r.sets.length)).catch(() => {});
  }, []);

  useEffect(() => {
    if (!session?.authenticated) return;
    refreshProposals();
    api<GitState>("/api/git/pull", {}).then(setGit).catch(() => api<GitState>("/api/git/status").then(setGit).catch(() => {}));
  }, [session?.authenticated, refreshProposals]);

  if (!session) return <div className="min-h-dvh grid place-items-center"><Spinner /></div>;
  if (!session.authenticated) return <Login setup={!!session.setup} onIn={(user) => setSession({ authenticated: true, user })} />;

  const openFile = (path: string) => { setOpenPath(null); setTab("files"); setTimeout(() => setOpenPath(path), 0); };
  const s = gitSummary(git);
  type TabItem = { id: Tab; label: string; icon: React.ReactNode; count?: number };
  const tabs = ([
    { id: "files", label: "Carpeta", icon: <FolderTree size={16} /> },
    { id: "knowledge", label: "Conocimiento", icon: <BookOpen size={16} /> },
    { id: "proposals", label: "Propuestas", icon: <Inbox size={16} />, count: pending },
    { id: "ideas", label: "Ideas", icon: <Lightbulb size={16} /> },
    { id: "devices", label: "Dispositivos", icon: <MonitorSmartphone size={16} /> },
  ] as TabItem[]);

  return (
    <div className="h-dvh flex flex-col">
      <header className="h-14 shrink-0 border-b border-border flex items-center gap-3 px-4">
        <img src="/icon.svg" alt="" className="size-7" />
        <span className="title text-xl max-sm:hidden">AI Console</span>
        <nav className="flex items-center gap-1 ml-2 sm:ml-6">
          {tabs.map((t) => (
            <button key={t.id} type="button" onClick={() => setTab(t.id)} aria-current={tab === t.id ? "page" : undefined}
              className={cn("inline-flex items-center gap-1.5 rounded-lg px-2.5 h-9 text-sm", tab === t.id ? "bg-muted text-foreground" : "text-muted-foreground hover:text-foreground")}>
              {t.icon}<span className="max-sm:hidden">{t.label}</span>
              {!!t.count && <Badge variant="amber" size="sm">{t.count}</Badge>}
            </button>
          ))}
        </nav>
        <div className="ml-auto flex items-center gap-2">
          <button type="button" onClick={() => setPanel("git")} title="Estado de Git"><Badge variant={s.variant}>{s.label}</Badge></button>
          <button type="button" onClick={() => setPanel("settings")} aria-label="Ajustes" className="rounded-lg p-2 text-muted-foreground hover:bg-muted hover:text-foreground"><SettingsIcon size={18} /></button>
        </div>
      </header>
      <div className="flex-1 min-h-0 flex">
        {tab === "files" && <Files openPath={openPath} onGit={setGit} />}
        {tab === "knowledge" && <Knowledge onOpenFile={openFile} />}
        {tab === "proposals" && <Proposals onOpenFile={openFile} onChanged={refreshProposals} onGit={setGit} />}
        {tab === "ideas" && <Ideas onProposals={refreshProposals} />}
        {tab === "devices" && <Devices />}
      </div>
      {panel === "git" && <GitPanel git={git} onGit={setGit} onClose={() => setPanel(null)} />}
      {panel === "settings" && (
        <Settings user={session.user ?? ""} theme={theme} setTheme={setTheme} onClose={() => setPanel(null)}
          onLogout={async () => { await api("/api/logout", {}).catch(() => {}); setPanel(null); setSession({ authenticated: false }); }} />
      )}
      <ConfirmHost />
    </div>
  );
}
