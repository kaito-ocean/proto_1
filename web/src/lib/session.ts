// The Mac app injects `window.__PROTO_1__ = { token }` before the page loads (a WKUserScript). The token stays in
// memory only: never in the URL, local storage or logs.
declare global {
  interface Window {
    __PROTO_1__?: { token?: string };
  }
}

export function authHeaders(): Record<string, string> {
  const token = window.__PROTO_1__?.token;
  return token ? { Authorization: `Bearer ${token}` } : {};
}

/** A call to proto_1's backend (same origin). Throws with the backend's message when it refuses. */
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...authHeaders(), ...(init.headers ?? {}) },
  });
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new Error(String(detail));
  }
  return (res.status === 204 ? undefined : await res.json()) as T;
}
