"use client";

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, detail: unknown, message?: string) {
    super(message || `Request failed (${status})`);
    this.status = status;
    this.detail = detail;
  }
}

type ReauthHandler = () => Promise<boolean>;

let _reauthHandler: ReauthHandler | null = null;
let _pendingReauthPromise: Promise<boolean> | null = null;

export function registerReauthHandler(fn: ReauthHandler | null): void {
  _reauthHandler = fn;
}

export function readCookie(name: string): string {
  if (typeof document === "undefined") return "";
  const parts = document.cookie.split(";").map((c) => c.trim());
  for (const p of parts) {
    if (p.startsWith(`${name}=`)) {
      return decodeURIComponent(p.slice(name.length + 1));
    }
  }
  return "";
}

export interface ApiFetchOptions extends RequestInit {
  skipReauth?: boolean;
}

export async function apiFetch<T>(url: string, options: ApiFetchOptions = {}): Promise<T> {
  const { skipReauth = false, ...init } = options;

  const doOnce = async (): Promise<Response> => {
    const method = (init.method || "GET").toUpperCase();
    const headers = new Headers(init.headers || {});
    if (!(init.body instanceof FormData) && init.body && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
    if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
      const csrf = readCookie("tdg_csrf");
      if (csrf && !headers.has("X-CSRF-Token")) {
        headers.set("X-CSRF-Token", csrf);
      }
    }
    return fetch(url, {
      ...init,
      headers,
      credentials: "include",
    });
  };

  let resp = await doOnce();

  // Global 401 in-page re-auth keep-alive (preserves unsaved form drafts & replays request)
  if (resp.status === 401 && !skipReauth && _reauthHandler && !url.includes("/auth/login") && !url.includes("/auth/register")) {
    if (!_pendingReauthPromise) {
      _pendingReauthPromise = _reauthHandler().finally(() => {
        _pendingReauthPromise = null;
      });
    }
    const ok = await _pendingReauthPromise;
    if (ok) {
      resp = await doOnce();
    }
  }

  if (resp.status === 204) {
    return undefined as T;
  }

  const ct = resp.headers.get("content-type") || "";
  if (!resp.ok) {
    let detail: unknown = null;
    if (ct.includes("application/json")) {
      try {
        const j = (await resp.json()) as { detail?: unknown };
        detail = j.detail ?? j;
      } catch {
        detail = null;
      }
    } else {
      detail = await resp.text().catch(() => "");
    }
    const msg =
      typeof detail === "string"
        ? detail
        : typeof detail === "object" && detail !== null && "message" in detail
          ? String((detail as { message: unknown }).message)
          : `HTTP ${resp.status}`;
    throw new ApiError(resp.status, detail, msg);
  }

  if (ct.includes("application/pdf")) {
    return (await resp.blob()) as unknown as T;
  }
  return (await resp.json()) as T;
}

// ─── SessionStorage Draft Persistence (Workspace + Audit Scoped, Cleared on Logout/Account Switch) ───

const DRAFT_PREFIX = "tdg_draft::";

export function draftKey(workspaceId: string, scopeId: string): string {
  return `${DRAFT_PREFIX}${workspaceId}::${scopeId}`;
}

export function saveDraft(workspaceId: string, scopeId: string, value: unknown): void {
  try {
    window.sessionStorage.setItem(draftKey(workspaceId, scopeId), JSON.stringify(value));
  } catch {
    // ignore
  }
}

export function loadDraft<T>(workspaceId: string, scopeId: string): T | null {
  try {
    const raw = window.sessionStorage.getItem(draftKey(workspaceId, scopeId));
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

export function removeDraft(workspaceId: string, scopeId: string): void {
  try {
    window.sessionStorage.removeItem(draftKey(workspaceId, scopeId));
  } catch {
    // ignore
  }
}

export function clearAllDrafts(): void {
  try {
    const toRemove: string[] = [];
    for (let i = 0; i < window.sessionStorage.length; i++) {
      const k = window.sessionStorage.key(i);
      if (k && k.startsWith(DRAFT_PREFIX)) toRemove.push(k);
    }
    toRemove.forEach((k) => window.sessionStorage.removeItem(k));
  } catch {
    // ignore
  }
}
