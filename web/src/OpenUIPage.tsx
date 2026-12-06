import { Renderer } from "@openuidev/react-lang";
import type { ActionEvent, OpenUIError } from "@openuidev/react-lang";
import { library } from "./lib/openui";
import { pageToolProvider, toolProvider } from "./lib/data";

function onAction(event: ActionEvent) {
  if (event.type === "open_url" && event.params?.url) window.open(String(event.params.url), "_blank", "noopener");
}

function logErrors(errors: OpenUIError[]) {
  for (const e of errors) if (e.severity !== "warning") console.warn("OpenUI:", e.code, e.statementId, e.message);
}

/** Draws an OpenUI Lang program with live data: its Query/Mutation statements call the backend's data tools. */
export function OpenUIPage({ program, builtIn = false }: { program: string; builtIn?: boolean }) {
  return (
    <div className="page-body">
      <Renderer response={program} library={library} toolProvider={builtIn ? pageToolProvider : toolProvider} onAction={onAction} onError={logErrors} />
    </div>
  );
}
