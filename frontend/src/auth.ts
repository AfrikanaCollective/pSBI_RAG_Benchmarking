// Session token storage. Roles are decoded for UI purposes only (which links
// to show); the backend's require_role is the only real enforcement point.

const STORAGE_KEY = "psbi_token";

export interface StoredAuth {
  token: string;
  userId: string;
  roles: string[];
}

export function getStoredAuth(): StoredAuth | null {
  const raw = localStorage.getItem(STORAGE_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as StoredAuth;
  } catch {
    return null;
  }
}

export function setStoredAuth(auth: StoredAuth): void {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(auth));
}

export function clearStoredAuth(): void {
  localStorage.removeItem(STORAGE_KEY);
}

export function hasRole(auth: StoredAuth | null, role: string): boolean {
  return !!auth && auth.roles.includes(role);
}
