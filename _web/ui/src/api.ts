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
export type ProposalSet = { name: string; digest: string; files: ProposalFile[] };
