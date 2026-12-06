// Builds the OpenUI part of the system prompt the backend sends to the local model, from the same library spec the
// browser renders with. Run by `npm run prompt` (and before every build).
// Output: backend/app/services/openui/web_prompt.txt (the backend adds its own instructions and tool rules around it).
import { readFileSync, writeFileSync } from "node:fs";
import { generateSystemPrompt } from "@openuidev/lang-core";
import { openuiPromptOptions } from "@openuidev/react-ui/genui-lib/prompt-options";

const spec = JSON.parse(readFileSync(new URL("../src/lib/openui.spec.json", import.meta.url)));

// sudoAI shows the user's real data: never let the model make numbers up.
const builtInRules = openuiPromptOptions.additionalRules.filter((r) => !/realistic\/plausible data/i.test(r));
const sudoaiRules = [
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
  promptOptions: { ...openuiPromptOptions, additionalRules: [...builtInRules, ...sudoaiRules] },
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
