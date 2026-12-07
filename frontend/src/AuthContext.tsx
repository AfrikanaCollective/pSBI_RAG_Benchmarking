import { useMemo, useState, type ReactNode } from "react";
import { clearStoredAuth, getStoredAuth, setStoredAuth, type StoredAuth } from "./auth";
import { api } from "./api/client";
import { AuthContext, type AuthContextValue } from "./useAuth";

export function AuthProvider({ children }: { children: ReactNode }) {
  const [auth, setAuth] = useState<StoredAuth | null>(getStoredAuth());

  const value = useMemo<AuthContextValue>(
    () => ({
      auth,
      loginAdmin: async (username, password) => {
        const resp = await api.adminLogin(username, password);
        const next = { token: resp.access_token, userId: resp.user_id, roles: resp.roles };
        setStoredAuth(next);
        setAuth(next);
        return next;
      },
      logout: () => {
        clearStoredAuth();
        setAuth(null);
      },
    }),
    [auth],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
