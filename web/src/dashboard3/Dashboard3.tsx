import { Renderer } from "@openuidev/react-lang";
import type { OpenUIError } from "@openuidev/react-lang";
import { pageToolProvider } from "../lib/data";
import { dashboard3Library } from "./library";
import { program } from "./program";
import "./dashboard3.css";

type MacBridge = { webkit?: { messageHandlers?: { sudoai?: { postMessage: (m: unknown) => void } } } };

/** Switches the Mac app's sidebar page (WebChatView's "sudoai" message handler). In a plain browser: nothing. */
function openPage(page: string) {
  (window as unknown as MacBridge).webkit?.messageHandlers?.sudoai?.postMessage({ open: page });
}

function onAction(event: { type: string; params?: Record<string, unknown> }) {
  if (event.type === "OpenPage" && typeof event.params?.page === "string") openPage(event.params.page);
  else if (event.type === "open_url" && event.params?.url) window.open(String(event.params.url), "_blank", "noopener");
}

function logErrors(errors: OpenUIError[]) {
  for (const e of errors) if (e.severity !== "warning") console.warn("Dashboard 3:", e.code, e.statementId, e.message);
}

/** Dashboard 3: an OpenUI Lang program (program.ts) drawn with its own component library, fed by live Queries. */
export function Dashboard3() {
  return (
    <div className="d3">
      <Renderer response={program} library={dashboard3Library} toolProvider={pageToolProvider}
        onAction={onAction as never} onError={logErrors} />
    </div>
  );
}
