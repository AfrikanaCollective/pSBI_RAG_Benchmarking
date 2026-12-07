// API client. Attaches `Authorization: Bearer` to every call; a 401 with a
// stored token clears it and returns to /login. Ported from
// Hospital_RAG_Platform frontend/src/api/client.ts (admin + corpus calls only).
import type { HeldChunk, MeResponse, TokenResponse } from "../types";
import { clearStoredAuth, getStoredAuth } from "../auth";

const BASE = "/api";

class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const auth = getStoredAuth();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(auth ? { Authorization: `Bearer ${auth.token}` } : {}),
    ...((init?.headers as Record<string, string>) ?? {}),
  };
  const res = await fetch(`${BASE}${path}`, { ...init, headers });
  // A 401 with no stored token is a refused sign-in, not an expired session.
  if (res.status === 401 && auth) {
    clearStoredAuth();
    if (window.location.pathname !== "/login") window.location.href = "/login";
    throw new ApiError(401, "session expired");
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = (await res.json()) as {
        detail?: string | { loc?: (string | number)[]; msg?: string }[];
      };
      if (typeof body.detail === "string") detail = body.detail;
      else if (Array.isArray(body.detail))
        detail = body.detail
          .map((e) => `${(e.loc ?? []).slice(-1)[0] ?? "field"}: ${e.msg ?? "invalid"}`)
          .join("; ");
    } catch {
      /* not JSON; keep statusText */
    }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  adminLogin: (username: string, password: string) =>
    req<TokenResponse>("/auth/admin/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  getMe: () => req<MeResponse>("/auth/me"),

  // Corpus review gate: admin confirms or rejects held chunks.
  getCorpusReviewQueue: () => req<HeldChunk[]>("/corpus/review-queue"),
  reviewChunk: (chunkId: string, decision: "confirmed" | "rejected", note?: string) =>
    req<HeldChunk>(`/corpus/chunks/${chunkId}/review`, {
      method: "POST",
      body: JSON.stringify({ decision, note }),
    }),

  // Crops need the bearer token, so they're fetched as a blob.
  getCropObjectUrl: async (sha256: string): Promise<string> => {
    const auth = getStoredAuth();
    const res = await fetch(`${BASE}/corpus/crops/${sha256}.png`, {
      headers: auth ? { Authorization: `Bearer ${auth.token}` } : {},
    });
    if (!res.ok) throw new ApiError(res.status, res.statusText);
    return URL.createObjectURL(await res.blob());
  },
};

export { ApiError };
