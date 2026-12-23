// Talks to _web/server.py. Writes carry the session's CSRF token; a 401 sends you back to the login.

let csrf = "";
let onLoggedOut: () => void = () => {};

export function setCsrf(token: string) {
  csrf = token;
}

export function whenLoggedOut(fn: () => void) {
  onLoggedOut = fn;
}

export class ApiError extends Error {
  constructor(message: string, public status: number, public data: Record<string, unknown>) {
    super(message);
  }
}

export async function api<T = Record<string, unknown>>(path: string, body?: unknown, method?: "POST" | "PUT"): Promise<T> {
  const init: RequestInit = { headers: {} };
  if (body !== undefined) {
    init.method = method ?? "POST";
    init.headers = { "Content-Type": "application/json", "X-CSRF": csrf };
    init.body = JSON.stringify(body);
  }
  const res = await fetch(path, init);
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && path !== "/api/login") onLoggedOut();
  if (!res.ok) throw new ApiError((data as { error?: string }).error || res.statusText, res.status, data);
  return data as T;
}

export type Entry = { name: string; path: string; type: "dir" | "file"; editable: boolean; third: boolean };
export type FileData = { path: string; content: string; sha: string; editable: boolean; third: boolean; generated: boolean };
export type GitState = {
  branch: string;
  hasRemote: boolean;
  upstream: string;
  ahead: number;
  behind: number;
  changes: { state: string; path: string }[];
  stuck: boolean;
  offline?: boolean;
  pushed?: boolean;
  pushError?: string;
};
export type Saved = { sha?: string; warning?: string; path?: string; committed: boolean; git: GitState };
export type Concept = { id: string; title: string; estado: string; visto: string; revisar: string; origen: string; debt: boolean; due: boolean; premisas: string[]; nivel: number };
export type Knowledge = { nodes: Concept[]; edges: unknown[]; due: string[]; debt: string[] };
export type ProposalFile = { path: string; status: string; error: string; sensitive: boolean };
export type ProposalSet = { name: string; digest: string; files: ProposalFile[]; origin?: ProposalOrigin | null; age_days?: number; stale?: boolean };
export type ProposalOrigin = { device: string; profile: string; title?: string; reason?: string; scopes?: string[]; projects?: string[]; t: number };
export type Device = { id: string; name: string; profile: "propio" | "empresa" | "ideas"; scopes: string[]; created: number; expires: number | null; last_seen: number | null; disabled: boolean; revoked: boolean };
export type SyncSession = { device: string; profile: string; created: number; last: number; expires: number; client: string };
export type Activity = { t: string; event: string; device: string; ip: string; status?: number; paths?: string[]; results?: Record<string, string>; commit?: string | null; proposal?: string; skill?: string; error?: string; files?: number; skills?: number };
export type DevicesPanel = { devices: Device[]; sessions: SyncSession[]; activity: Activity[]; projects: { personal: string[]; empresa: string[]; pending: string[] }; profiles: string[] };
export type Idea = { path: string; title: string; estado: string; proyecto: string; origen: string; ambito: string; fecha: string; text: string };

/** "hace 5 min", "ayer", "12 dic" — relative time a person can scan. */
export function hace(ts: number | null | undefined): string {
  if (!ts) return "nunca";
  const s = Math.max(0, Math.floor(Date.now() / 1000) - ts);
  if (s < 60) return "ahora mismo";
  if (s < 3600) return `hace ${Math.floor(s / 60)} min`;
  if (s < 86400) return `hace ${Math.floor(s / 3600)} h`;
  if (s < 172800) return "ayer";
  if (s < 30 * 86400) return `hace ${Math.floor(s / 86400)} días`;
  return new Date(ts * 1000).toLocaleDateString("es-ES", { day: "numeric", month: "short", year: "numeric" });
}
