import { Dashboard3 } from "./dashboard3/Dashboard3";
import { useEffect, useState } from "react";
import {
  AgentInterface,
  ThemeProvider,
  fetchLLM,
  openAIAdapter,
  openAIMessageFormat,
  restStorage,
} from "@openuidev/react-ui";
import type { ActionEvent } from "@openuidev/react-lang";
import { library } from "./lib/openui";
import { authHeaders } from "./lib/session";
import { useSystemMode } from "./lib/useSystemMode";
import { PendingActions } from "./PendingActions";
import { OpenUIPage } from "./OpenUIPage";
import { Dashboards } from "./Dashboards";
import { PAGES } from "./pages/programs";
import { darkTheme, lightTheme } from "./lib/theme";

// Created once. The backend streams OpenAI-style chunks; threads are sudoAI's own conversations.
const llm = fetchLLM({
  url: "/api/openui-web/chat",
  streamAdapter: openAIAdapter(),
  messageFormat: openAIMessageFormat,
  headers: authHeaders(),
});
const storage = restStorage({
  baseUrl: "/api/openui-web/threads",
  messageFormat: openAIMessageFormat,
  headers: authHeaders(),
});

const starters = [
  { displayText: "How are my habits going?", prompt: "Show my habit progress for the last 30 days as a chart, with a one-line summary." },
  { displayText: "What's on today?", prompt: "Show today's events and open tasks as cards." },
  { displayText: "Plan my week", prompt: "Help me plan my week. Start with a short form asking what I need to get done." },
  { displayText: "How are my goals?", prompt: "Show progress on my goals: a stat for each and one bar chart." },
];

function onAction(event: ActionEvent) {
  // Links open in the default browser (the Mac app sends new windows there).
  if (event.type === "open_url" && event.params?.url) window.open(String(event.params.url), "_blank", "noopener");
}

/** The page comes from the address: /app/#/habits. The Mac app's sidebar picks it; no address means the chat. */
function useRoute(): string {
  const read = () => window.location.hash.replace(/^#\/?/, "").split(/[/?]/)[0] || "chat";
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const onChange = () => setRoute(read());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}

export default function App() {
  const mode = useSystemMode();
  const route = useRoute();
  const theme = { mode, lightTheme, darkTheme };

  if (route === "chat") {
    return (
      <div className="app">
        <div className="chat">
          <AgentInterface llm={llm} storage={storage} componentLibrary={library} agentName="sudoAI" starters={starters} theme={theme} onAction={onAction}>
            <AgentInterface.Welcome
              title="What can I show you?"
              description="Ask about your tasks, calendar, habits, goals or classes. Answers come as charts, cards and forms, made by the AI on your Mac."
            />
          </AgentInterface>
        </div>
        <PendingActions />
      </div>
    );
  }

  const page = PAGES[route];
  return (
    <ThemeProvider {...theme}>
      <div className="app scroll">
        {route === "dashboards" ? (
          <Dashboards />
        ) : route === "dashboard3" ? (
          <Dashboard3 />
        ) : page ? (
          <div className="page">
            <OpenUIPage program={page.program} builtIn />
          </div>
        ) : (
          <div className="page"><p className="error">This page doesn’t exist.</p></div>
        )}
      </div>
    </ThemeProvider>
  );
}
