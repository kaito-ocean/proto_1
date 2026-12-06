import { useCallback, useEffect, useState } from "react";
import { api } from "./lib/session";

/** A change the AI proposed (create a task, delete an event…). Nothing happens until the user confirms it. */
interface PendingAction {
  id: number;
  tool: string;
  summary: string;
  destructive: boolean;
}

/**
 * The "Waiting for your OK" bar: every change the AI proposed, with Confirm and Reject. The backend runs the change
 * only after Confirm, with the same permission checks as the native chat.
 */
export function PendingActions() {
  const [items, setItems] = useState<PendingAction[]>([]);
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setItems(await api<PendingAction[]>("/openui-web/actions/pending"));
    } catch {
      /* the next check tries again */
    }
  }, []);

  useEffect(() => {
    load();
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") load();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [load]);

  async function answer(item: PendingAction, verb: "confirm" | "reject") {
    setBusy(item.id);
    setError(null);
    try {
      await api(`/actions/${item.id}/${verb}`, { method: "POST" });
      setItems((list) => list.filter((x) => x.id !== item.id));
    } catch (e) {
      setError(`Couldn’t ${verb} “${item.summary}”. Try again. (${(e as Error).message})`);
    } finally {
      setBusy(null);
    }
  }

  if (items.length === 0 && !error) return null;
  return (
    <section className="pending" aria-label="Changes waiting for your OK">
      <h2>{items.length === 1 ? "1 change is waiting for your OK" : `${items.length} changes are waiting for your OK`}</h2>
      {error && (
        <p className="pending-error" role="alert">
          {error}
        </p>
      )}
      <ul>
        {items.map((item) => (
          <li key={item.id}>
            <span className={item.destructive ? "pending-summary destructive" : "pending-summary"}>
              {item.destructive && <span aria-hidden>⚠︎ </span>}
              {item.summary}
            </span>
            <span className="pending-buttons">
              <button type="button" disabled={busy === item.id} onClick={() => answer(item, "reject")}>
                Reject
              </button>
              <button
                type="button"
                className={item.destructive ? "danger" : "primary"}
                disabled={busy === item.id}
                onClick={() => answer(item, "confirm")}
              >
                {item.destructive ? "Delete" : "Confirm"}
              </button>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
