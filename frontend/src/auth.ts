import type { AuthSession } from "./types";
const STORAGE_KEY = "insurance-mall-auth-v3";
export function readSession(): AuthSession | null {
  try {
    const s = JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
    return s?.access_token ? s : null;
  } catch {
    return null;
  }
}
export function saveSession(s: AuthSession) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(s));
}
export function clearSession() {
  localStorage.removeItem(STORAGE_KEY);
}
export function normalizeSession(s: any): AuthSession {
  return {
    ...s,
    user: { ...s.user, displayName: s.user.display_name ?? s.user.displayName },
  };
}
