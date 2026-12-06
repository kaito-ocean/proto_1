import { useCallback, useEffect, useState } from "react";
import { api } from "./lib/session";
import { OpenUIPage } from "./OpenUIPage";
import { overview } from "./pages/programs";

type Summary = { id: string; title: string; updated_at: string };
type Dashboard = Summary & { program: string; request?: string };

const IDEAS = [
  "My week: tasks done per day, habits done per day, and today's open tasks with Done buttons",
  "Habit focus: each habit's streak and 30-day rate, with buttons to tick them off",
  "Goals board: progress of each active goal as a bar chart, with +10% buttons",
];

/** AI dashboards: describe one, the local AI writes it once, then it loads fresh data every time it opens. */
export function Dashboards() {
  const [list, setList] = useState<Summary[] | null>(null);
  const [open, setOpen] = useState<Dashboard | null>(null);
  const [request, setRequest] = useState("");
  const [change, setChange] = useState("");
  const [busy, setBusy] = useState<"" | "create" | "edit">("");
  const [error, setError] = useState("");
  const [showOverview, setShowOverview] = useState(false);

  const load = useCallback(async () => {
    try {
      setList((await api<{ dashboards: Summary[] }>("/openui-web/dashboards")).dashboards);
    } catch (e) {
      setError(`Couldn’t load your dashboards. ${String((e as Error).message ?? e)}`);
      setList([]);
    }
  }, []);
  useEffect(() => void load(), [load]);

  const show = async (id: string) => {
    setError("");
    try {
      setOpen(await api<Dashboard>(`/openui-web/dashboards/${id}`));
    } catch (e) {
      setError(`Couldn’t open it. ${(e as Error).message}`);
    }
  };

  const create = async (text: string) => {
    if (text.trim().length < 3 || busy) return;
    setBusy("create");
    setError("");
    try {
      const d = await api<Dashboard>("/openui-web/dashboards", { method: "POST", body: JSON.stringify({ request: text }) });
      setRequest("");
      setOpen(d);
      void load();
    } catch (e) {
      setError(`Couldn’t make the dashboard. ${(e as Error).message}`);
    } finally {
      setBusy("");
    }
  };

  const edit = async () => {
    if (!open || change.trim().length < 3 || busy) return;
    setBusy("edit");
    setError("");
    try {
      setOpen(await api<Dashboard>(`/openui-web/dashboards/${open.id}/edit`, { method: "POST", body: JSON.stringify({ change }) }));
      setChange("");
      void load();
    } catch (e) {
      setError(`Couldn’t change the dashboard. ${(e as Error).message}`);
    } finally {
      setBusy("");
    }
  };

  const remove = async () => {
    if (!open || !window.confirm(`Delete “${open.title}”? This can’t be undone.`)) return;
    try {
      await api(`/openui-web/dashboards/${open.id}`, { method: "DELETE" });
      setOpen(null);
      void load();
    } catch (e) {
      setError(`Couldn’t delete it. ${(e as Error).message}`);
    }
  };

  if (showOverview) {
    return (
      <div className="page">
        <div className="toolbar">
          <button className="ghost" onClick={() => setShowOverview(false)}>‹ All dashboards</button>
        </div>
        <OpenUIPage program={overview} builtIn />
      </div>
    );
  }

  if (open) {
    return (
      <div className="page">
        <div className="toolbar">
          <button className="ghost" onClick={() => setOpen(null)}>‹ All dashboards</button>
        </div>
        <header className="page-head">
          <div>
            <h1>{open.title}</h1>
            <p>Made by the AI on your Mac. Shows your latest data every time it opens.</p>
          </div>
          <button className="danger-text" onClick={remove}>Delete</button>
        </header>
        {error && <p className="error" role="alert">{error}</p>}
        <OpenUIPage key={open.id + open.updated_at} program={open.program} />
        <section className="panel">
          <h2>Change this dashboard</h2>
          <form className="ask" onSubmit={(e) => { e.preventDefault(); void edit(); }}>
            <input value={change} onChange={(e) => setChange(e.target.value)} placeholder="e.g. “add a chart of my goals”" aria-label="Change this dashboard" disabled={busy !== ""} />
            <button className="primary" disabled={busy !== "" || change.trim().length < 3}>{busy === "edit" ? "Changing… (about a minute)" : "Change"}</button>
          </form>
        </section>
      </div>
    );
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>AI Dashboards</h1>
          <p>Describe a dashboard. The AI on your Mac builds it once; after that it shows your latest data every time you open it.</p>
        </div>
      </header>
      <section className="panel">
        <h2>New dashboard</h2>
        <form className="ask" onSubmit={(e) => { e.preventDefault(); void create(request); }}>
          <input value={request} onChange={(e) => setRequest(e.target.value)} placeholder="What should it show?" aria-label="Describe a new dashboard" disabled={busy !== ""} />
          <button className="primary" disabled={busy !== "" || request.trim().length < 3}>{busy === "create" ? "Building… (a minute or two)" : "Build"}</button>
        </form>
        <div className="ideas">
          {IDEAS.map((idea) => (
            <button key={idea} className="chip" disabled={busy !== ""} onClick={() => { setRequest(idea); void create(idea); }}>{idea}</button>
          ))}
        </div>
      </section>
      {error && <p className="error" role="alert">{error}</p>}
      <ul className="cards">
        <li>
          <button className="card-button" onClick={() => setShowOverview(true)}>
            <strong>Overview</strong>
            <span className="muted">Built in: today, habits and this week</span>
          </button>
        </li>
        {(list ?? []).map((d) => (
          <li key={d.id}>
            <button className="card-button" onClick={() => void show(d.id)}>
              <strong>{d.title}</strong>
              <span className="muted">Updated {new Date(/[Z+]/.test(d.updated_at.slice(19)) ? d.updated_at : d.updated_at + "Z").toLocaleDateString()}</span>
            </button>
          </li>
        ))}
      </ul>
      {list === null && <p className="muted">Loading…</p>}
      {list?.length === 0 && <p className="muted">No dashboards of your own yet. Pick an idea above or describe one.</p>}
    </div>
  );
}
