import tools from "./data-tools.json";
import { authHeaders } from "./session";

type Tools = Record<string, (args: Record<string, unknown>) => Promise<unknown>>;

function call(route: string, name: string) {
  return async (args: Record<string, unknown>) => {
      const r = await fetch(`/api/openui-web/${route}/${name}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify(args ?? {}),
      });
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body?.detail ?? `Couldn’t load ${name} (${r.status})`);
      return body;
  };
}

/** Query()/Mutation() in an AI dashboard run these: each calls the backend's data tool of the same name. */
export const toolProvider: Tools = Object.fromEntries(tools.map((t) => [t.name, call("data", t.name)]));

/** sudoAI's own pages also get edit and delete (never handed to AI dashboards). */
export const pageToolProvider: Tools = {
  ...toolProvider,
  update_goal: call("page-actions", "update_goal"),
  delete_goal: call("page-actions", "delete_goal"),
  start_task: call("page-actions", "start_task"),
  home: call("page-reads", "home"),
  home_productivity: call("page-reads", "home_productivity"),
  d3_overview: call("page-reads", "d3_overview"),
  d3_weather: call("page-reads", "d3_weather"),
  d3_analytics: call("page-reads", "d3_analytics"),
  d3_task: call("page-actions", "d3_task"),
  d3_notification_read: call("page-actions", "d3_notification_read"),
  d3_refresh_insights: call("page-actions", "d3_refresh_insights"),
};
