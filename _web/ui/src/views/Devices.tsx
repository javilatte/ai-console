import { useCallback, useEffect, useState } from "react";
import { Building2, Check, Copy, Download, Laptop, Lightbulb, MonitorSmartphone, TriangleAlert } from "lucide-react";
import { api, hace, type Activity, type Device, type DevicesPanel } from "@/api";
import { Badge } from "@/components/spell/badge";
import { RichButton } from "@/components/spell/rich-button";
import { Spinner } from "@/components/spell/spinner";
import { GhostButton, Modal, Notice } from "@/components/ui";
import { cn } from "@/lib/utils";
import { ask } from "@/components/confirm";

type Profile = "propio" | "empresa" | "ideas";

const PROFILE = {
  propio: { label: "Propio", badge: "blue", icon: Laptop, can: "Lee y escribe común y personal." },
  empresa: { label: "Empresa", badge: "amber", icon: Building2, can: "Lee común y personal; no escribe nada en la consola." },
  ideas: { label: "Solo ideas", badge: "purple", icon: Lightbulb, can: "No lee nada. Sus ideas esperan en Propuestas hasta que las apliques." },
} as const;

function estado(d: Device): { label: string; variant: "green" | "amber" | "red" | "secondary" } {
  if (d.revoked) return { label: "Revocado", variant: "red" };
  if (d.disabled) return { label: "Apagado", variant: "secondary" };
  if (d.expires && d.expires * 1000 < Date.now()) return { label: "Caducado", variant: "amber" };
  return { label: "Activo", variant: "green" };
}

function TokenOnce({ name, token, onClose }: { name: string; token: string; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <Modal title={`Token de ${name}`} onClose={onClose}>
      <div className="flex flex-col gap-4">
        <Notice tone="warn">
          Este token se enseña <strong>solo ahora</strong>. Tecéalo en el equipo al darlo de alta con el cliente;
          en el servidor solo queda su huella, así que si lo pierdes tendrás que rotarlo.
        </Notice>
        <code className="block break-all rounded-xl border border-border bg-muted/60 px-4 py-3 font-mono text-[13px] leading-relaxed select-all">{token}</code>
        <div className="flex items-center justify-between gap-2">
          <GhostButton onClick={async () => { await navigator.clipboard.writeText(token).catch(() => {}); setCopied(true); }}>
            {copied ? <Check size={15} /> : <Copy size={15} />} {copied ? "Copiado" : "Copiar"}
          </GhostButton>
          <RichButton size="sm" onClick={onClose}>Ya lo he guardado</RichButton>
        </div>
      </div>
    </Modal>
  );
}

function ActivityRow({ a, onDiff }: { a: Activity; onDiff: (a: Activity) => void }) {
  const ok = (a.status ?? 0) < 400;
  const verb = a.event.includes("/changes") ? "subió"
    : a.event.includes("/file") ? "bajó"
    : a.event.includes("/ideas") ? "capturó la idea"
    : a.event.includes("/proposals") ? "subió una propuesta"
    : a.event.includes("/session/end") ? "cerró la sesión"
    : a.event.includes("/session") ? "abrió sesión"
    : a.event.includes("/manifest") ? "pidió el manifiesto"
    : a.event.includes("/skill") ? "bajó la skill"
    : a.event;
  const what = a.proposal ? `propuesta «${a.proposal}»`
    : a.skill ? `skill ${a.skill} (bajo demanda)`
    : a.paths?.length ? `${verb} ${a.paths.join(", ")}`
    : a.files !== undefined ? `manifiesto: ${a.files} archivos, catálogo de ${a.skills ?? 0} skills`
    : verb;
  const results = a.results ? [...new Set(Object.values(a.results))].join(", ") : "";
  return (
    <li className="flex items-baseline gap-2.5 py-2 border-b border-border/60 last:border-0 text-sm">
      <Badge variant={ok ? "green" : a.status === 409 ? "amber" : "red"} size="sm">{a.status ?? "—"}</Badge>
      <span className="font-medium shrink-0">{a.device || "sin dispositivo"}</span>
      <span className="min-w-0 flex-1 truncate text-muted-foreground" title={what}>
        {what}{results ? ` · ${results}` : ""}{a.error ? ` · ${a.error}` : ""}
      </span>
      {a.commit && a.paths?.length ? (
        <button type="button" onClick={() => onDiff(a)} className="shrink-0 text-xs font-medium text-muted-foreground hover:text-foreground hover:underline">
          Ver diff
        </button>
      ) : null}
      <span className="shrink-0 text-xs text-muted-foreground tabular-nums">{new Date(a.t).toLocaleDateString("es-ES", { day: "numeric", month: "short" })} · {a.t.slice(11, 16)}</span>
    </li>
  );
}

export function Devices() {
  const [panel, setPanel] = useState<DevicesPanel | null>(null);
  const [message, setMessage] = useState<{ tone: "ok" | "warn" | "bad"; text: string } | null>(null);
  const [name, setName] = useState("");
  const [profile, setProfile] = useState<Profile | null>(null);
  const [busy, setBusy] = useState(false);
  const [token, setToken] = useState<{ name: string; token: string } | null>(null);
  const [diff, setDiff] = useState<{ title: string; text: string } | null>(null);
  const [slug, setSlug] = useState("");

  const load = useCallback(() => {
    api<DevicesPanel>("/api/devices").then(setPanel).catch((e) => setMessage({ tone: "bad", text: (e as Error).message }));
  }, []);
  useEffect(load, [load]);

  async function act(path: string, body: Record<string, unknown>, done?: (r: Record<string, unknown>) => void) {
    setBusy(true);
    setMessage(null);
    try {
      const r = await api<Record<string, unknown>>(path, body);
      done?.(r);
      load();
      return r;
    } catch (e) {
      setMessage({ tone: "bad", text: `${(e as Error).message} Revisa el nombre y vuelve a intentarlo.` });
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function create() {
    if (!profile) { setMessage({ tone: "warn", text: "Elige primero si el equipo es tuyo o de la empresa: de eso depende qué puede escribir." }); return; }
    if (!name.trim()) { setMessage({ tone: "warn", text: "Ponle un nombre al equipo, p. ej. portatil o oficina." }); return; }
    const r = await act("/api/devices/create", { name: name.trim(), profile });
    if (r) { setToken({ name: name.trim().toLowerCase(), token: String(r.token) }); setName(""); setProfile(null); }
  }

  async function showDiff(a: Activity) {
    try {
      const r = await api<{ diff: string }>(`/api/devices/diff?path=${encodeURIComponent(a.paths![0])}&commit=${a.commit}`);
      setDiff({ title: `${a.paths![0]} · ${a.device}`, text: r.diff });
    } catch (e) {
      setMessage({ tone: "bad", text: (e as Error).message });
    }
  }

  const downloadClient = async () => {
    try {
      const c = await api<{ name: string; content: string; sha256: string }>("/api/devices/client");
      const link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([c.content], { type: "text/x-python" }));
      link.download = c.name;
      link.click();
      URL.revokeObjectURL(link.href);
      setMessage({ tone: "ok", text: `Descargado ${c.name}. Su huella empieza por ${c.sha256.slice(0, 12)}: compruébala en el equipo con sha256sum.` });
    } catch (e) {
      setMessage({ tone: "bad", text: (e as Error).message });
    }
  };

  const profileCard = (value: Profile, icon: React.ReactNode, title: string, text: string) => (
    <button type="button" aria-pressed={profile === value} onClick={() => setProfile(value)}
      className={cn("flex-1 text-left rounded-xl border p-3.5 transition-colors",
        profile === value ? "border-foreground/60 bg-muted/70" : "border-border hover:border-foreground/30")}>
      <span className="flex items-center gap-2 font-medium text-sm">{icon}{title}
        {profile === value && <Check size={15} className="ml-auto" />}</span>
      <span className="block mt-1 text-xs leading-relaxed text-muted-foreground">{text}</span>
    </button>
  );

  return (
    <div className="flex-1 overflow-y-auto px-5 sm:px-10 py-8">
      <div className="max-w-3xl mx-auto">
        <h1 className="text-4xl mb-1">Dispositivos</h1>
        <p className="text-sm text-muted-foreground mb-8 max-w-xl">
          Cada equipo que sincroniza conocimiento con esta consola, con su token revocable.
          Un equipo de empresa lee lo común y lo personal, pero no escribe nada de vuelta.
        </p>
        {message && <div className="mb-6"><Notice tone={message.tone}>{message.text}</Notice></div>}
        {!panel && !message && <div className="py-16 grid place-items-center"><Spinner /></div>}

        {panel && (
          <>
            <section aria-label="Dar de alta un equipo" className="rounded-2xl border border-border bg-card p-5 mb-6">
              <h2 className="text-xl mb-1">Dar de alta un equipo</h2>
              <p className="text-xs text-muted-foreground mb-4">El perfil se elige ahora y queda ligado al token. No hay defecto: si dudas, no des de alta todavía.</p>
              <div className="flex flex-col sm:flex-row gap-3 mb-4">
                {profileCard("propio", <Laptop size={16} />, "Es mío", "Lee y escribe conocimiento común y personal. Para casa y tu portátil.")}
                {profileCard("empresa", <Building2 size={16} />, "Es de la empresa", "Solo lee. Nada de la empresa sube; solo una lección genérica aprobada por ti, como propuesta.")}
                {profileCard("ideas", <Lightbulb size={16} />, "Un asistente de fuera", "Como Muse. No lee nada; solo propone ideas, que revisas antes de que entren.")}
              </div>
              <div className="flex gap-2">
                <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Nombre del equipo (p. ej. portatil, oficina)"
                  className="flex-1 min-w-0 h-10 rounded-lg border border-input bg-background px-3 text-sm outline-none focus:ring-2 focus:ring-ring" />
                <RichButton onClick={create} disabled={busy}>{busy && <Spinner size="sm" />}Dar de alta</RichButton>
              </div>
              <div className="mt-4 pt-4 border-t border-border/60 flex flex-col sm:flex-row sm:items-center gap-3 justify-between">
                <div className="min-w-0 text-xs leading-relaxed text-muted-foreground">
                  <p>En el equipo nuevo, guarda el cliente en la carpeta de conocimiento y, desde ella, ejecuta (sin Git, solo HTTPS):</p>
                  <code className="block mt-1.5 rounded-md bg-muted/60 px-2.5 py-1.5 font-mono text-foreground/80 break-all">python3 -I cliente.py enroll --url {location.origin}</code>
                </div>
                <GhostButton className="shrink-0 self-start sm:self-center" onClick={downloadClient}><Download size={15} /> Descargar el cliente</GhostButton>
              </div>
            </section>

            <section aria-label="Equipos dados de alta" className="mb-8">
              <h2 className="text-xl mb-3">Equipos</h2>
              {!panel.devices.length && (
                <div className="rounded-2xl border border-dashed border-border p-8 text-center">
                  <MonitorSmartphone className="mx-auto mb-3 text-muted-foreground" size={28} />
                  <p className="text-sm font-medium mb-1">Todavía no hay ningún equipo</p>
                  <p className="text-sm text-muted-foreground">Da de alta el primero arriba: elige si es tuyo o de la empresa y teclea su token en ese equipo.</p>
                </div>
              )}
              <div className="flex flex-col gap-3">
                {panel.devices.map((d) => {
                  const s = estado(d);
                  const live = panel.sessions.filter((x) => x.device === d.name);
                  return (
                    <article key={d.id} className="rounded-2xl border border-border bg-card p-5">
                      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                        {(() => { const Icon = PROFILE[d.profile].icon; return <Icon size={18} className="text-muted-foreground" />; })()}
                        <h3 className="text-lg leading-none">{d.name}</h3>
                        <Badge variant={PROFILE[d.profile].badge}>{PROFILE[d.profile].label}</Badge>
                        <Badge variant={s.variant}>{s.label}</Badge>
                        {live.length > 0 && <Badge variant="green">Sincronizando ahora</Badge>}
                        <span className="ml-auto text-xs text-muted-foreground">
                          Último acceso: {hace(d.last_seen)}
                          {d.expires ? ` · caduca el ${new Date(d.expires * 1000).toLocaleDateString("es-ES")}` : " · sin caducidad"}
                        </span>
                      </div>
                      <p className="text-xs text-muted-foreground mt-2">
                        {PROFILE[d.profile].can}
                        {live.length > 0 && ` Sesión abierta ${hace(live[0].created)}${live[0].client ? ` (${live[0].client})` : ""}.`}
                      </p>
                      <div className="flex flex-wrap gap-1.5 mt-4">
                        <GhostButton disabled={busy} onClick={async () => {
                          if (!(await ask({ title: `Rotar el token de ${d.name}`, action: "Rotar", danger: true,
                            body: <p>El token actual y las sesiones abiertas dejan de valer al instante. El nuevo se enseña una sola vez y hay que teclearlo en el equipo.</p> }))) return;
                          const r = await act("/api/devices/rotate", { name: d.name });
                          if (r) setToken({ name: d.name, token: String(r.token) });
                        }}>Rotar token</GhostButton>
                        {!d.revoked && (
                          <GhostButton disabled={busy} onClick={async () => {
                            if (await ask({ title: `Revocar ${d.name}`, action: "Revocar", danger: true,
                              body: <p>Deja de sincronizar al instante. Para volver a usarlo habrá que rotar el token.</p> }))
                              act("/api/devices/revoke", { name: d.name }, () => setMessage({ tone: "ok", text: `«${d.name}» revocado. Ya no puede sincronizar.` }));
                          }}>Revocar</GhostButton>
                        )}
                        <GhostButton disabled={busy} onClick={async () => {
                          const next = !d.disabled;
                          if (next && !(await ask({ title: `Apagar ${d.name}`, action: "Apagar", danger: true,
                            body: <p>Sus sesiones terminan ahora. Podrás encenderlo cuando quieras, con el mismo token.</p> }))) return;
                          act("/api/devices/disable", { name: d.name, disabled: next });
                        }}>{d.disabled ? "Encender" : "Apagar"}</GhostButton>
                      </div>
                    </article>
                  );
                })}
              </div>
            </section>

            <section aria-label="Proyectos" className="rounded-2xl border border-border bg-card p-5 mb-8">
              <h2 className="text-xl mb-1">Proyectos</h2>
              <p className="text-xs text-muted-foreground mb-4">
                De quién es el conocimiento de cada proyecto. Lo de un proyecto de empresa nunca sale del equipo de trabajo;
                un proyecto nuevo pregunta antes de subir nada.
              </p>
              {panel.projects.pending.length > 0 && (
                <div className="mb-4"><Notice tone="warn">
                  <span className="inline-flex items-center gap-1.5"><TriangleAlert size={15} />
                  Esperando tu respuesta: {panel.projects.pending.join(", ")}. Nada de esos proyectos ha subido todavía.</span>
                </Notice></div>
              )}
              <div className="grid sm:grid-cols-2 gap-4 text-sm">
                {(["personal", "empresa"] as const).map((scope) => (
                  <div key={scope}>
                    <h3 className="font-medium mb-2">{scope === "personal" ? "Personales" : "De empresa"}</h3>
                    {panel.projects[scope].length ? (
                      <ul className="flex flex-col gap-1">
                        {panel.projects[scope].map((p) => (
                          <li key={p} className="flex items-center gap-2">
                            <code className="font-mono text-[13px] flex-1 truncate">{p}</code>
                            <GhostButton disabled={busy} onClick={() => act("/api/projects/remove", { slug: p })}>Quitar</GhostButton>
                          </li>
                        ))}
                      </ul>
                    ) : <p className="text-muted-foreground text-xs">Ninguno registrado.</p>}
                  </div>
                ))}
              </div>
              <div className="flex flex-wrap gap-2 mt-5">
                <input value={slug} onChange={(e) => setSlug(e.target.value)} placeholder="Slug del proyecto (p. ej. optimia)"
                  className="flex-1 min-w-44 h-9 rounded-lg border border-input bg-background px-3 text-sm outline-none focus:ring-2 focus:ring-ring" />
                <GhostButton disabled={busy || !slug.trim()} onClick={() => act("/api/projects/decide", { slug: slug.trim(), scope: "personal" }, () => setSlug(""))}>Es personal</GhostButton>
                <GhostButton disabled={busy || !slug.trim()} onClick={() => act("/api/projects/decide", { slug: slug.trim(), scope: "empresa" }, () => setSlug(""))}>Es de empresa</GhostButton>
              </div>
            </section>

            <section aria-label="Actividad" className="mb-4">
              <h2 className="text-xl mb-1">Actividad</h2>
              <p className="text-xs text-muted-foreground mb-3">Qué ha hecho cada equipo, sin contenidos ni tokens. Los lotes aceptados enseñan su diff.</p>
              {panel.activity.length ? (
                <ul className="rounded-2xl border border-border bg-card px-5 py-2">
                  {panel.activity.slice(0, 40).map((a, i) => <ActivityRow key={i} a={a} onDiff={showDiff} />)}
                </ul>
              ) : (
                <p className="text-sm text-muted-foreground rounded-2xl border border-dashed border-border p-6 text-center">
                  Sin actividad todavía. Cuando un equipo sincronice, aquí verás qué bajó, qué subió y qué se rechazó.
                </p>
              )}
            </section>
          </>
        )}
      </div>
      {token && <TokenOnce name={token.name} token={token.token} onClose={() => setToken(null)} />}
      {diff && (
        <Modal title={diff.title} wide onClose={() => setDiff(null)}>
          <pre className="overflow-x-auto rounded-xl bg-muted/60 border border-border p-4 font-mono text-xs leading-relaxed whitespace-pre">{diff.text}</pre>
        </Modal>
      )}
    </div>
  );
}
