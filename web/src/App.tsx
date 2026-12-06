import { useEffect, useMemo, useState } from "react";
import {
  AgentInterface,
  fetchLLM,
  openAIAdapter,
  openAIMessageFormat,
  restStorage,
} from "@openuidev/react-ui";
import type { ActionEvent } from "@openuidev/react-lang";
import { library } from "./lib/openui";
import { authHeaders } from "./lib/session";
import { PendingActions } from "./PendingActions";
import { darkTheme, lightTheme } from "./lib/theme";

/** Follows the Mac's Light/Dark setting. */
function useSystemMode(): "light" | "dark" {
  const query = useMemo(() => window.matchMedia("(prefers-color-scheme: dark)"), []);
  const [dark, setDark] = useState(query.matches);
  useEffect(() => {
    const onChange = (e: MediaQueryListEvent) => setDark(e.matches);
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, [query]);
  return dark ? "dark" : "light";
}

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

export default function App() {
  const mode = useSystemMode();
  return (
    <div className="app">
      <div className="chat">
        <AgentInterface
          llm={llm}
          storage={storage}
          componentLibrary={library}
          agentName="sudoAI"
          starters={starters}
          theme={{ mode, lightTheme, darkTheme }}
          onAction={onAction}
        >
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
