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

async function fetchWithReauth(url: string, options: ApiFetchOptions = {}): Promise<Response> {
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
  if (
    resp.status === 401 &&
    !skipReauth &&
    _reauthHandler &&
    !url.includes("/auth/login") &&
    !url.includes("/auth/register")
  ) {
    if (!_pendingReauthPromise) {
      _pendingReauthPromise = _reauthHandler().finally(() => {
        _pendingReauthPromise = null;
      });
    }
    const ok = await _pendingReauthPromise;
    if (ok && !init.signal?.aborted) {
      resp = await doOnce();
    }
  }

  return resp;
}

export async function apiFetch<T>(url: string, options: ApiFetchOptions = {}): Promise<T> {
  const resp = await fetchWithReauth(url, options);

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

/**
 * Binary fetch (used by PdfEvidenceViewer) sharing the global 401 ReauthModal recovery
 * and supporting AbortSignal cancellation so rapid tab switches never render stale documents.
 */
export async function apiFetchBinary(url: string, options: ApiFetchOptions = {}): Promise<Uint8Array> {
  const resp = await fetchWithReauth(url, options);
  if (!resp.ok) {
    const detail = await resp.text().catch(() => "");
    throw new ApiError(resp.status, detail, `Stream returned HTTP ${resp.status}`);
  }
  const buf = await resp.arrayBuffer();
  return new Uint8Array(buf);
}

// ─── LocalStorage Draft Persistence (Workspace + Audit Scoped, TTL-bounded, Cleared on Wipe/Logout) ───

const DRAFT_PREFIX = "tdg_draft::";
const CHECKED_PREFIX = "tdg_checked_";
const WIPE_BROADCAST_KEY = "tdg_wiped_audit_event";
const DRAFT_TTL_MS = 24 * 60 * 60 * 1000;

interface StoredDraftEnvelope<T> {
  value: T;
  expiresAt: number;
}

export function draftKey(workspaceId: string, scopeId: string): string {
  return `${DRAFT_PREFIX}${workspaceId}::${scopeId}`;
}

export function saveDraft(workspaceId: string, scopeId: string, value: unknown): void {
  const k = draftKey(workspaceId, scopeId);
  const envelope: StoredDraftEnvelope<unknown> = {
    value,
    expiresAt: Date.now() + DRAFT_TTL_MS,
  };
  try {
    window.localStorage.setItem(k, JSON.stringify(envelope));
  } catch {
    // ignore storage quota errors
  }
}

export function loadDraft<T>(workspaceId: string, scopeId: string): T | null {
  const k = draftKey(workspaceId, scopeId);
  try {
    const raw = window.localStorage.getItem(k);
    if (raw) {
      const parsed = JSON.parse(raw) as StoredDraftEnvelope<T> | T;
      if (parsed && typeof parsed === "object" && "expiresAt" in parsed && "value" in parsed) {
        const env = parsed as StoredDraftEnvelope<T>;
        if (typeof env.expiresAt === "number" && Date.now() > env.expiresAt) {
          window.localStorage.removeItem(k);
          return null;
        }
        return env.value;
      }
      return parsed as T;
    }
    // Migrate legacy sessionStorage draft if present
    const legacy = window.sessionStorage.getItem(k);
    if (legacy) {
      window.sessionStorage.removeItem(k);
      return JSON.parse(legacy) as T;
    }
    return null;
  } catch {
    return null;
  }
}

export function removeDraft(workspaceId: string, scopeId: string): void {
  const k = draftKey(workspaceId, scopeId);
  try {
    window.localStorage.removeItem(k);
    window.sessionStorage.removeItem(k);
  } catch {
    // ignore
  }
}

export function clearAuditLocalState(workspaceId: string | undefined, auditId: string): void {
  try {
    if (workspaceId) {
      removeDraft(workspaceId, `resolve_${auditId}`);
    }
    // Also remove any draft keys targeting this auditId across storages
    for (const store of [window.localStorage, window.sessionStorage]) {
      const toRemove: string[] = [];
      for (let i = 0; i < store.length; i++) {
        const k = store.key(i);
        if (k && (k.includes(`resolve_${auditId}`) || k === `${CHECKED_PREFIX}${auditId}`)) {
          toRemove.push(k);
        }
      }
      toRemove.forEach((k) => store.removeItem(k));
    }
    // Broadcast cross-tab cleanup so other open workbench tabs clear drafts immediately
    window.localStorage.setItem(WIPE_BROADCAST_KEY, JSON.stringify({ auditId, at: Date.now() }));
  } catch {
    // ignore
  }
}

export function clearAllDrafts(): void {
  try {
    for (const store of [window.localStorage, window.sessionStorage]) {
      const toRemove: string[] = [];
      for (let i = 0; i < store.length; i++) {
        const k = store.key(i);
        if (k && (k.startsWith(DRAFT_PREFIX) || k.startsWith(CHECKED_PREFIX))) {
          toRemove.push(k);
        }
      }
      toRemove.forEach((k) => store.removeItem(k));
    }
  } catch {
    // ignore
  }
}

export const WIPE_EVENT_STORAGE_KEY = WIPE_BROADCAST_KEY;
