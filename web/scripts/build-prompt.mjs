// Builds the OpenUI part of the system prompt the backend sends to the local model, from the same library spec the
// browser renders with. Run by `npm run prompt` (and before every build).
// Output: backend/app/services/openui/web_prompt.txt (the backend adds its own instructions and tool rules around it).
import { readFileSync, writeFileSync } from "node:fs";
import { generateSystemPrompt } from "@openuidev/lang-core";
import { openuiPromptOptions } from "@openuidev/react-ui/genui-lib/prompt-options";

const spec = JSON.parse(readFileSync(new URL("../src/lib/openui.spec.json", import.meta.url)));

// proto_1 shows the user's real data: never let the model make numbers up.
const builtInRules = openuiPromptOptions.additionalRules.filter((r) => !/realistic\/plausible data/i.test(r));
const proto_1Rules = [
  "Show only data that came from a tool result or from the user in this conversation. Never invent tasks, events, habits, goals, grades, numbers, names or image URLs. If a tool returned nothing, say so in a TextContent or Callout.",
  "When you need the user's data, call the tools first and write nothing before the tool calls; then write the whole reply as one program.",
  "Call as few tools as possible (usually one or two) and never call the same tool again for other weeks or dates: answer with the data you already have. get_habit_progress already covers the last 30 days.",
  "When a tool result has show_as with ready-made chart lines, copy those lines into your program instead of typing the numbers yourself.",
  "To change data, call the matching tool. The app then asks the user to confirm; never say something was done unless the tool result says executed.",
  "Buttons may only use @ToAssistant (send a follow-up message) or @OpenUrl (open a real link). Forms submit with @ToAssistant so the answers come back to you.",
  "Keep replies short and focused: a title, the key numbers or cards, and at most one chart unless the user asks for more.",
  "These rules replace any earlier instruction to answer in Markdown: in this app every reply is openui-lang only. Start with `root = ` straight away: no ``` fence, no text before or after the program.",
  "Arguments are positional only. Never write `name: value` inside a component call.",
];

const prompt = generateSystemPrompt({
  library: spec,
  promptOptions: { ...openuiPromptOptions, additionalRules: [...builtInRules, ...proto_1Rules] },
});
const out = new URL("../../backend/app/services/openui/web_prompt.txt", import.meta.url);
writeFileSync(out, prompt);
console.log(`Wrote ${prompt.length} characters to ${out.pathname}`);

// Each component's parameter names in order. Small local models sometimes write `name: value` arguments, which
// OpenUI Lang doesn't accept; the backend uses this list to put them back in the right positions.
function splitTop(s) {
  const parts = [];
  let depth = 0, cur = "";
  for (const c of s) {
    if ("([{<".includes(c)) depth++;
    if (")]}>".includes(c)) depth--;
    if (c === "," && depth === 0) { parts.push(cur); cur = ""; } else cur += c;
  }
  if (cur.trim()) parts.push(cur);
  return parts;
}
const params = {};
for (const [name, { signature }] of Object.entries(spec.components)) {
  const inner = signature.slice(signature.indexOf("(") + 1, signature.lastIndexOf(")"));
  params[name] = splitTop(inner).map((p) => p.trim().match(/^[A-Za-z_]\w*/)?.[0]).filter(Boolean);
}
const paramsOut = new URL("../../backend/app/services/openui/web_params.json", import.meta.url);
writeFileSync(paramsOut, JSON.stringify(params, null, 1) + "\n");
console.log(`Wrote parameter names for ${Object.keys(params).length} components to ${paramsOut.pathname}`);

// The dashboard builder: the same library plus live data. The model writes a program once; its Query() and
// Mutation() statements load fresh data through /api/openui-web/data/{tool} every time the dashboard opens.
// data-tools.json keeps an example output per tool (easy to read and to check); the prompt wants JSON Schema.
function toSchema(v) {
  if (Array.isArray(v)) return { type: "array", items: v.length ? toSchema(v[0]) : {} };
  if (v === null) return { type: "null" };
  if (typeof v === "object")
    return { type: "object", properties: Object.fromEntries(Object.entries(v).map(([k, x]) => [k, toSchema(x)])) };
  return { type: typeof v };
}
const dataTools = JSON.parse(readFileSync(new URL("../src/lib/data-tools.json", import.meta.url))).map((t) => ({
  ...t,
  outputSchema: toSchema(t.outputSchema.example),
}));
const dashboardRules = [
  ...builtInRules,
  "You build a personal dashboard for the user of proto_1 (a planner for tasks, habits, goals and their calendar). It is saved and reopened later, so every number must come from a Query: never type numbers or names yourself.",
  "Use only the tools listed here, with the argument names shown. Read fields exactly as in each tool's example output.",
  "Start with `root = ` straight away: no ``` fence, no text before or after the program. Arguments are positional only; never write `name: value` inside a component call.",
  "Keep it focused: a title, a row of key numbers, then two to four sections (charts, lists, cards). Lists of tasks or habits may have a button that runs the matching Mutation and then the Query again, e.g. Action([@Run(toggle), @Run(habits)]).",
  "Mutations only change small things (tick off, set progress, add). There is no delete.",
  "Include every part the user asked for. Don't add trends or percentages (like +0%) that no tool provides.",
];
let dashboardPrompt = generateSystemPrompt({
  library: spec,
  promptOptions: { ...openuiPromptOptions, tools: dataTools, toolCalls: true, additionalRules: dashboardRules },
});
const noMockData = "If the user asks for functionality that doesn't match any available tool, use realistic mock data instead of fabricating a tool call.";
if (!dashboardPrompt.includes(noMockData)) throw new Error("OpenUI's prompt changed: update the mock-data rule here");
dashboardPrompt = dashboardPrompt.replace(noMockData, "If the user asks for something no tool provides, show a Callout saying proto_1 can't show that yet. Never use mock data.");
const dashOut = new URL("../../backend/app/services/openui/dashboard_prompt.txt", import.meta.url);
writeFileSync(dashOut, dashboardPrompt);
console.log(`Wrote ${dashboardPrompt.length} characters to ${dashOut.pathname}`);

// For the backend's dashboard builder: each tool's empty defaults, field names and arguments, so it can hand the
// model ready-made Query()/Mutation() lines and check what the model wrote.
function empty(v) {
  if (Array.isArray(v)) return [];
  if (v === null) return null;
  if (typeof v === "object") return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, empty(x)]));
  return typeof v === "number" ? 0 : typeof v === "boolean" ? false : "";
}
const backendTools = Object.fromEntries(
  JSON.parse(readFileSync(new URL("../src/lib/data-tools.json", import.meta.url))).map((t) => [
    t.name,
    {
      read: Boolean(t.annotations?.readOnlyHint),
      args: Object.keys(t.inputSchema.properties ?? {}),
      defaults: empty(t.outputSchema.example),
      description: t.description,
    },
  ]),
);
const toolsOut = new URL("../../backend/app/services/openui/data_tools.json", import.meta.url);
writeFileSync(toolsOut, JSON.stringify(backendTools, null, 1) + "\n");
console.log(`Wrote ${Object.keys(backendTools).length} data tools to ${toolsOut.pathname}`);
