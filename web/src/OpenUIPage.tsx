import { Renderer } from "@openuidev/react-lang";
import type { ActionEvent, OpenUIError } from "@openuidev/react-lang";
import { library } from "./lib/openui";
import { pageToolProvider, toolProvider } from "./lib/data";

type MacBridge = { webkit?: { messageHandlers?: { sudoai?: { postMessage: (m: unknown) => void } } } };

function onAction(event: ActionEvent) {
  if (event.type !== "open_url" || !event.params?.url) return;
  const url = String(event.params.url);
  // sudoai://open/<page>: ask the Mac app to switch to one of its own pages (Calendar, To-Do List…).
  const page = url.match(/^sudoai:\/\/open\/([a-z]+)$/)?.[1];
  if (page) {
    (window as unknown as MacBridge).webkit?.messageHandlers?.sudoai?.postMessage({ open: page });
    return;
  }
  window.open(url, "_blank", "noopener");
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
