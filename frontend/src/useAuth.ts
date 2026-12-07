import { createContext, useContext } from "react";
import type { StoredAuth } from "./auth";

export interface AuthContextValue {
  auth: StoredAuth | null;
  loginAdmin: (username: string, password: string) => Promise<StoredAuth>;
  logout: () => void;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}

/** Where a signed-in user belongs. Reviewer pages arrive in Phase 6. */
export function homePath(auth: StoredAuth): string {
  return auth.roles.includes("admin") ? "/corpus-review" : "/login";
}
