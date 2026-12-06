// Dashboard 3's own OpenUI components. Each is a `defineComponent` with a Zod schema, so the page stays an
// OpenUI Lang program (dashboard3/program.ts) that binds live Query data to these props; the built-in OpenUI
// library (charts, Modal, Form…) is extended with them in dashboard3/library.ts.
//
// Props are positional in the order written here. Styles live in dashboard3.css and use the app's tokens
// (--sa-*, --openui-*), so light and dark follow the Mac app.
import { useEffect, useState, type ReactNode } from "react";
import { action, defineComponent, useTriggerAction } from "@openuidev/react-lang";
import type { ActionPlan } from "@openuidev/react-lang";
import { z } from "zod";

const act = action();
type Trigger = ReturnType<typeof useTriggerAction>;
const run = (trigger: Trigger, label: string, plan: unknown) => {
  if (plan) void trigger(label, undefined, plan as ActionPlan);
};

// ---------- icons (a few strokes, 16 px, currentColor) ----------

const PATHS: Record<string, string> = {
  play: "M5 3.5v9l7.5-4.5z",
  pause: "M5 3.5v9M11 3.5v9",
  check: "M3.5 8.5l3 3 6-7",
  x: "M4.5 4.5l7 7M11.5 4.5l-7 7",
  plus: "M8 3.5v9M3.5 8h9",
  sparkle: "M8 2.5l1.4 3.6 3.6 1.4-3.6 1.4L8 12.5 6.6 8.9 3 7.5l3.6-1.4z",
  alert: "M8 3l5.5 9.5h-11zM8 7v2.5M8 11.2v.1",
  bulb: "M6 12.5h4M6.5 14h3M8 2.5a3.6 3.6 0 0 0-2 6.6c.4.3.6.8.6 1.3v.6h2.8v-.6c0-.5.2-1 .6-1.3a3.6 3.6 0 0 0-2-6.6z",
  up: "M4.5 11.5l7-7M6 4.5h5.5V10",
  clock: "M8 2.5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11zM8 5v3.2l2 1.3",
  calendar: "M3 4.5h10v8.5H3zM3 7h10M5.5 3v3M10.5 3v3",
  flame: "M8 2.5c.5 2.2 3.5 3.5 3.5 6.5a3.5 3.5 0 0 1-7 0c0-1.5.7-2.4 1.5-3.2.2 1 .8 1.7 1.5 1.7-.2-2 .5-3.5.5-5z",
  wind: "M2.5 6h7a2 2 0 1 0-2-2M2.5 9h9.5a2 2 0 1 1-2 2M2.5 12h4",
  drop: "M8 2.5c2 2.6 4 4.8 4 7a4 4 0 0 1-8 0c0-2.2 2-4.4 4-7z",
  cpu: "M4.5 4.5h7v7h-7zM6.5 2.5v2M9.5 2.5v2M6.5 11.5v2M9.5 11.5v2M2.5 6.5h2M2.5 9.5h2M11.5 6.5h2M11.5 9.5h2",
  bell: "M4.5 11V7.5a3.5 3.5 0 0 1 7 0V11l1 1.5h-9zM6.8 14h2.4",
  refresh: "M12.5 5.5A5 5 0 1 0 13 9M12.5 2.5v3h-3",
  arrow: "M3.5 8h9M9 4.5L12.5 8 9 11.5",
  shirt: "M5.5 2.5L2.5 5l1.5 2 1.5-1v7.5h5V6l1.5 1 1.5-2-3-2.5c-.5 1-1.4 1.5-2.5 1.5s-2-.5-2.5-1.5z",
};

export function Glyph({ name, className }: { name: string; className?: string }) {
  const d = PATHS[name];
  if (!d) return null;
  const filled = name === "play" || name === "sparkle";
  return (
    <svg className={"d3-glyph " + (className ?? "")} viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"
      fill={filled ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d={d} />
    </svg>
  );
}

// ---------- layout ----------

export const Board = defineComponent({
  name: "Board",
  description: "Dashboard 3's page: a 12-column grid. Children are Masthead, Panel and Columns.",
  props: z.object({ children: z.array(z.any()) }),
  component: ({ props, renderNode }) => <main className="d3-board">{renderNode(props.children)}</main>,
});

export const Columns = defineComponent({
  name: "Columns",
  description: "Side-by-side panels that stack into one column in a narrow window. layout: wide-narrow (7:5), narrow-wide (5:7), even (1:1).",
  props: z.object({
    children: z.array(z.any()),
    layout: z.enum(["wide-narrow", "narrow-wide", "even"]).optional(),
  }),
  component: ({ props, renderNode }) => (
    <div className={`d3-columns d3-columns--${props.layout ?? "even"}`}>{renderNode(props.children)}</div>
  ),
});

export const Panel = defineComponent({
  name: "Panel",
  description: "A section card: icon + title, optional subtitle, actions at the right, then its content. tone ai marks AI-written content.",
  props: z.object({
    title: z.string(),
    icon: z.string().optional(),
    subtitle: z.string().optional(),
    actions: z.array(z.any()).optional(),
    children: z.array(z.any()).optional(),
    tone: z.enum(["default", "ai"]).optional(),
  }),
  component: ({ props, renderNode }) => (
    <section className={`d3-panel${props.tone === "ai" ? " d3-panel--ai" : ""}`} aria-label={props.title}>
      <header className="d3-panel__head">
        <div className="d3-panel__title">
          {props.icon && <Glyph name={props.icon} />}
          <h2>{props.title}</h2>
          {props.subtitle ? <span className="d3-panel__sub">{props.subtitle}</span> : null}
        </div>
        {props.actions?.length ? <div className="d3-panel__actions">{renderNode(props.actions)}</div> : null}
      </header>
      <div className="d3-panel__body">{renderNode(props.children ?? [])}</div>
    </section>
  ),
});

export const Group = defineComponent({
  name: "Group",
  description: "A labelled block inside a Panel: a small overline label, then its rows.",
  props: z.object({ label: z.string(), children: z.array(z.any()), aside: z.string().optional() }),
  component: ({ props, renderNode }) => (
    <div className="d3-group">
      <div className="d3-overline"><span>{props.label}</span>{props.aside ? <span>{props.aside}</span> : null}</div>
      <div className="d3-group__rows">{renderNode(props.children)}</div>
    </div>
  ),
});

export const Empty = defineComponent({
  name: "Empty",
  description: "A quiet one-line empty or unavailable state.",
  props: z.object({ text: z.string(), icon: z.string().optional() }),
  component: ({ props }) => (
    <p className="d3-empty">{props.icon && <Glyph name={props.icon} />}{props.text}</p>
  ),
});

export const Note = defineComponent({
  name: "Note",
  description: "A short line of secondary text.",
  props: z.object({ text: z.string() }),
  component: ({ props }) => (props.text ? <p className="d3-note">{props.text}</p> : null),
});

// ---------- controls ----------

export const Act = defineComponent({
  name: "Act",
  description: "A small macOS-style button. variant: primary (one per area), secondary, ghost.",
  props: z.object({
    label: z.string(),
    action: act.optional(),
    variant: z.enum(["primary", "secondary", "ghost"]).optional(),
    icon: z.string().optional(),
  }),
  component: ({ props }) => {
    const trigger = useTriggerAction();
    return (
      <button type="button" className={`d3-btn d3-btn--${props.variant ?? "secondary"}`}
        onClick={() => run(trigger, props.label, props.action)}>
        {props.icon && <Glyph name={props.icon} />}<span>{props.label}</span>
      </button>
    );
  },
});

export const Segment = defineComponent({
  name: "Segment",
  description: "One option of a segmented control; put several in a Segments.",
  props: z.object({ label: z.string(), active: z.boolean(), action: act.optional() }),
  component: ({ props }) => {
    const trigger = useTriggerAction();
    return (
      <button type="button" role="radio" aria-checked={props.active} className={"d3-seg" + (props.active ? " is-active" : "")}
        onClick={() => !props.active && run(trigger, props.label, props.action)}>
        {props.label}
      </button>
    );
  },
});

export const Segments = defineComponent({
  name: "Segments",
  description: "A segmented control (e.g. 7 / 30 / 90 days).",
  props: z.object({ label: z.string(), children: z.array(z.any()) }),
  component: ({ props, renderNode }) => (
    <div className="d3-segs" role="radiogroup" aria-label={props.label}>{renderNode(props.children)}</div>
  ),
});

// ---------- overview ----------

function useNow(stepMs = 15000) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), stepMs);
    return () => window.clearInterval(id);
  }, [stepMs]);
  return now;
}

export const Masthead = defineComponent({
  name: "Masthead",
  description: "The page header: greeting, date with a live clock, a one-line read of the day, quick actions.",
  props: z.object({
    greeting: z.string(),
    date: z.string(),
    line: z.string(),
    actions: z.array(z.any()).optional(),
  }),
  component: ({ props, renderNode }) => {
    const now = useNow();
    const time = now.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    return (
      <header className="d3-masthead">
        <div className="d3-masthead__text">
          <p className="d3-masthead__date">{props.date}<span aria-hidden="true"> · </span><time>{time}</time></p>
          <h1>{props.greeting}</h1>
          {props.line ? <p className="d3-masthead__line">{props.line}</p> : null}
        </div>
        {props.actions?.length ? <div className="d3-masthead__actions">{renderNode(props.actions)}</div> : null}
      </header>
    );
  },
});

const statSchema = z.object({
  label: z.string(),
  value: z.string(),
  sub: z.string().optional(),
  progress: z.number().optional(),
  tone: z.enum(["neutral", "success", "info", "warning", "accent"]).optional(),
});

export const Stat = defineComponent({
  name: "Stat",
  description: "One key number in a StatStrip: value, label, optional small line and 0–100 progress.",
  props: statSchema,
  component: ({ props }) => (
    <div className={`d3-stat d3-tone--${props.tone ?? "neutral"}`}>
      <span className="d3-stat__label">{props.label}</span>
      <span className="d3-stat__value">{props.value}</span>
      {props.progress != null && props.progress >= 0 ? (
        <span className="d3-meter" aria-hidden="true"><span style={{ width: `${Math.min(100, props.progress)}%` }} /></span>
      ) : null}
      {props.sub ? <span className="d3-stat__sub">{props.sub}</span> : null}
    </div>
  ),
});

export const StatStrip = defineComponent({
  name: "StatStrip",
  description: "A row of key numbers in one surface, separated by hairlines (not one card each).",
  props: z.object({ children: z.array(z.any()) }),
  component: ({ props, renderNode }) => <div className="d3-stats" role="list">{renderNode(props.children)}</div>,
});

export const Notice = defineComponent({
  name: "Notice",
  description: "One unread notification with a dismiss action.",
  props: z.object({
    title: z.string(),
    body: z.string().optional(),
    time: z.string().optional(),
    kind: z.string().optional(),
    dismiss: act.optional(),
  }),
  component: ({ props }) => {
    const trigger = useTriggerAction();
    const urgent = /overdue|weather/.test(props.kind ?? "");
    return (
      <div className={"d3-notice" + (urgent ? " is-urgent" : "")}>
        <Glyph name={urgent ? "alert" : "bell"} />
        <div className="d3-notice__text">
          <span className="d3-notice__title">{props.title}</span>
          {props.body ? <span className="d3-notice__body">{props.body}</span> : null}
        </div>
        {props.time ? <span className="d3-notice__time">{props.time}</span> : null}
        {props.dismiss ? (
          <button type="button" className="d3-icon-btn" aria-label={`Dismiss: ${props.title}`}
            onClick={() => run(trigger, "Dismiss", props.dismiss)}>
            <Glyph name="x" />
          </button>
        ) : null}
      </div>
    );
  },
});

// ---------- calendar ----------

const blockSchema = z.object({
  title: z.string(), start: z.number(), end: z.number(), time: z.string().optional(), color: z.string().optional(),
  busy: z.boolean().optional(), past: z.boolean().optional(), conflict: z.boolean().optional(),
});

export const DayTimeline = defineComponent({
  name: "DayTimeline",
  description: "Today as a time ruler: events as coloured blocks, free time ahead as hatched bands, a live now-line. Times are minutes since midnight.",
  props: z.object({
    from: z.number(),
    to: z.number(),
    now: z.number(),
    blocks: z.array(blockSchema),
    free: z.array(z.object({ start: z.number(), end: z.number() })).optional(),
  }),
  component: ({ props }) => {
    const clock = useNow(30000);
    // The server's "now" is when the data loaded; keep the line moving between refreshes.
    const loaded = useState(() => Date.now())[0];
    const now = props.now + Math.floor((clock.getTime() - loaded) / 60000);
    const start = props.from * 60, end = Math.max(props.to * 60, start + 60), span = end - start;
    const pos = (m: number) => `${(100 * (Math.min(end, Math.max(start, m)) - start)) / span}%`;
    const width = (a: number, b: number) => `${(100 * (Math.min(end, b) - Math.max(start, a))) / span}%`;
    const ticks: number[] = [];
    const step = span > 14 * 60 ? 180 : 120;
    for (let m = Math.ceil(start / step) * step; m <= end; m += step) ticks.push(m);
    const label = (m: number) => { const h = Math.floor(m / 60) % 24; return `${h % 12 || 12} ${h < 12 ? "AM" : "PM"}`; };
    const visible = (props.blocks ?? []).filter((b) => b.end > start && b.start < end);
    return (
      <div className="d3-timeline" role="img"
        aria-label={`Today from ${label(start)} to ${label(end)}: ${visible.length} events.`}>
        <div className="d3-timeline__track">
          {(props.free ?? []).filter((f) => f.end > start && f.start < end).map((f, i) => (
            <span key={`f${i}`} className="d3-timeline__free" style={{ left: pos(Math.max(f.start, now)), width: width(Math.max(f.start, now), f.end) }} />
          ))}
          {visible.map((b, i) => (
            <span key={i} className={"d3-timeline__block" + (b.past ? " is-past" : "") + (b.busy === false ? " is-free" : "") + (b.conflict ? " is-conflict" : "")}
              style={{ left: pos(b.start), width: `max(4px, ${width(b.start, b.end)})`, ["--c" as string]: b.color ?? "var(--openui-interactive-accent-default)" }}
              title={`${b.title}${b.time ? " · " + b.time : ""}`}>
              <span className="d3-timeline__label">{b.title}</span>
            </span>
          ))}
          {now >= start && now <= end ? <span className="d3-timeline__now" style={{ left: pos(now) }} /> : null}
        </div>
        <div className="d3-timeline__ticks" aria-hidden="true">
          {ticks.map((m) => <span key={m} style={{ left: pos(m) }}>{label(m)}</span>)}
        </div>
      </div>
    );
  },
});

export const EventRow = defineComponent({
  name: "EventRow",
  description: "One calendar event: colour bar, title, time and length; a badge such as Now or in 25m.",
  props: z.object({
    title: z.string(), time: z.string(), meta: z.string().optional(), badge: z.string().optional(),
    color: z.string().optional(), conflict: z.boolean().optional(),
  }),
  component: ({ props }) => (
    <div className="d3-row d3-event">
      <span className="d3-event__bar" style={{ background: props.color }} />
      <div className="d3-row__main">
        <span className="d3-row__title">{props.title}</span>
        <span className="d3-row__meta">{props.time}{props.meta ? ` · ${props.meta}` : ""}</span>
      </div>
      {props.conflict ? <span className="d3-badge d3-tone--warning" title="Overlaps another event"><Glyph name="alert" />Overlap</span> : null}
      {props.badge ? <span className={"d3-badge" + (props.badge === "Now" ? " d3-tone--accent" : "")}>{props.badge}</span> : null}
    </div>
  ),
});

export const FreeSlot = defineComponent({
  name: "FreeSlot",
  description: "A free block of time still ahead today.",
  props: z.object({ label: z.string(), time: z.string() }),
  component: ({ props }) => (
    <div className="d3-free"><span className="d3-free__len">{props.label}</span><span className="d3-free__time">{props.time}</span></div>
  ),
});

// ---------- tasks ----------

export const Meter = defineComponent({
  name: "Meter",
  description: "A thin progress bar with a caption.",
  props: z.object({ value: z.number(), caption: z.string().optional() }),
  component: ({ props }) => (
    <div className="d3-progress">
      <span className="d3-meter d3-meter--lg" role="progressbar" aria-valuenow={Math.round(props.value)} aria-valuemin={0} aria-valuemax={100}>
        <span style={{ width: `${Math.min(100, Math.max(0, props.value))}%` }} />
      </span>
      {props.caption ? <span className="d3-progress__caption">{props.caption}</span> : null}
    </div>
  ),
});

const PRIORITY: Record<string, string> = { urgent: "Urgent", high: "High", medium: "Medium", low: "Low" };
const REASON_TONE: Record<string, string> = {
  overdue: "danger", due_today: "warning", in_progress: "accent", due_soon: "info", high: "warning", overlooked: "neutral",
};

export const TaskRow = defineComponent({
  name: "TaskRow",
  description: "A task with its priority, why it's on today's list, estimate and time spent, and Start / Pause / Done.",
  props: z.object({
    title: z.string(),
    reason: z.string(),
    kind: z.string(),
    priority: z.string(),
    estimate: z.string().optional(),
    spent: z.string().optional(),
    progress: z.number().optional(),
    state: z.enum(["open", "running", "paused"]),
    start: act.optional(),
    pause: act.optional(),
    done: act.optional(),
  }),
  component: ({ props }) => {
    const trigger = useTriggerAction();
    const [busy, setBusy] = useState(false);
    const fire = async (label: string, plan: unknown) => {
      if (busy || !plan) return;
      setBusy(true);
      try { await trigger(label, undefined, plan as ActionPlan); } finally { setBusy(false); }
    };
    const running = props.state === "running";
    const time = [props.spent && `${props.spent} spent`, props.estimate].filter(Boolean).join(" of ");
    return (
      <div className={"d3-row d3-task" + (running ? " is-running" : "")} aria-busy={busy}>
        <span className={`d3-prio d3-prio--${props.priority}`} title={`${PRIORITY[props.priority] ?? props.priority} priority`}>
          <span className="d3-sr">{PRIORITY[props.priority] ?? props.priority} priority</span>
        </span>
        <div className="d3-row__main">
          <span className="d3-row__title">{props.title}</span>
          <span className="d3-row__meta">
            <span className={`d3-reason d3-tone--${REASON_TONE[props.kind] ?? "neutral"}`}>{props.reason}</span>
            {time ? <span> · {time}</span> : null}
            {running ? <span className="d3-live"> · timer running</span> : null}
          </span>
          {props.progress ? <span className="d3-meter d3-meter--thin" aria-hidden="true"><span style={{ width: `${props.progress}%` }} /></span> : null}
        </div>
        <div className="d3-task__actions">
          {running ? (
            <button type="button" className="d3-icon-btn" aria-label={`Pause ${props.title}`} title="Pause" disabled={busy}
              onClick={() => fire("Pause", props.pause)}><Glyph name="pause" /></button>
          ) : (
            <button type="button" className="d3-icon-btn" aria-label={`${props.state === "paused" ? "Resume" : "Start"} ${props.title}`}
              title={props.state === "paused" ? "Resume" : "Start"} disabled={busy}
              onClick={() => fire("Start", props.start)}><Glyph name="play" /></button>
          )}
          <button type="button" className="d3-icon-btn d3-icon-btn--done" aria-label={`Mark ${props.title} done`} title="Done" disabled={busy}
            onClick={() => fire("Done", props.done)}><Glyph name="check" /></button>
        </div>
      </div>
    );
  },
});

// ---------- insights & assistant ----------

const INSIGHT: Record<string, { icon: string; tone: string; label: string }> = {
  attention: { icon: "alert", tone: "warning", label: "Needs attention" },
  positive: { icon: "up", tone: "success", label: "Going well" },
  suggestion: { icon: "clock", tone: "accent", label: "Suggestion" },
  tip: { icon: "bulb", tone: "info", label: "Idea" },
};

export const Insight = defineComponent({
  name: "Insight",
  description: "One observation with the reason behind it. kind: attention, positive, suggestion, tip.",
  props: z.object({ kind: z.string(), text: z.string(), why: z.string().optional() }),
  component: ({ props }) => {
    const k = INSIGHT[props.kind] ?? INSIGHT.tip;
    return (
      <div className="d3-insight">
        <span className={`d3-insight__icon d3-tone--${k.tone}`} title={k.label}><Glyph name={k.icon} /><span className="d3-sr">{k.label}: </span></span>
        <div className="d3-row__main">
          <span className="d3-insight__text">{props.text}</span>
          {props.why ? <span className="d3-row__meta">{props.why}</span> : null}
        </div>
      </div>
    );
  },
});

export const Activity = defineComponent({
  name: "Activity",
  description: "One Agent item: title, detail, time, status; progress for work in progress.",
  props: z.object({
    title: z.string(),
    detail: z.string().optional(),
    time: z.string().optional(),
    status: z.string(),
    progress: z.number().optional(),
    steps: z.string().optional(),
  }),
  component: ({ props }) => {
    const s = props.status.toLowerCase();
    const tone = /fail|reject/.test(s) ? "danger" : /complet|ok|approved|done/.test(s) ? "success"
      : /running|progress/.test(s) ? "accent" : /wait|approval|paused/.test(s) ? "warning" : "neutral";
    return (
      <div className="d3-activity">
        <span className={`d3-activity__dot d3-tone--${tone}` + (tone === "accent" ? " is-live" : "")} aria-hidden="true" />
        <div className="d3-row__main">
          <span className="d3-row__title">{props.title}</span>
          {props.detail ? <span className="d3-activity__detail">{props.detail}</span> : null}
          {props.progress ? <span className="d3-meter d3-meter--thin" aria-hidden="true"><span style={{ width: `${props.progress}%` }} /></span> : null}
          <span className="d3-row__meta">
            <span className={`d3-tone--${tone}`}>{props.status.charAt(0).toUpperCase() + props.status.slice(1)}</span>
            {props.steps ? ` · ${props.steps}` : ""}{props.time ? ` · ${props.time}` : ""}
          </span>
        </div>
      </div>
    );
  },
});

// ---------- habits ----------

const MARK: Record<string, string> = { done: "Done", missed: "Missed", today: "Today, not yet", future: "Not yet" };

export const HabitTable = defineComponent({
  name: "HabitTable",
  description: "Habit rows under a heading row with this week's day letters. Children are HabitRow.",
  props: z.object({ days: z.array(z.string()), children: z.array(z.any()) }),
  component: ({ props, renderNode }) => (
    <div className="d3-habits">
      <div className="d3-habit d3-habit--head" aria-hidden="true">
        <span />
        <span className="d3-habit__week">{(props.days ?? []).map((d, i) => <span key={i}>{d}</span>)}</span>
        <span>Streak</span><span>30 days</span><span />
      </div>
      {renderNode(props.children)}
    </div>
  ),
});

export const HabitRow = defineComponent({
  name: "HabitRow",
  description: "A habit: this week's marks (done, missed, today, future), streak, 30-day rate, and a tick-off toggle.",
  props: z.object({
    name: z.string(),
    marks: z.array(z.string()),
    streak: z.number(),
    unit: z.string(),
    rate: z.number(),
    done: z.boolean(),
    risk: z.string().optional(),
    toggle: act.optional(),
  }),
  component: ({ props }) => {
    const trigger = useTriggerAction();
    const [busy, setBusy] = useState(false);
    const toggle = async () => {
      if (busy || !props.toggle) return;
      setBusy(true);
      try { await trigger("Toggle", undefined, props.toggle as unknown as ActionPlan); } finally { setBusy(false); }
    };
    const doneCount = (props.marks ?? []).filter((m) => m === "done").length;
    return (
      <div className={"d3-row d3-habit" + (props.done ? " is-done" : "")}>
        <div className="d3-row__main">
          <span className="d3-row__title">{props.name}</span>
          {props.risk ? <span className="d3-row__meta d3-tone--warning">{props.risk}</span> : null}
        </div>
        <span className="d3-habit__week" role="img" aria-label={`This week: ${doneCount} of ${(props.marks ?? []).length} days done`}>
          {(props.marks ?? []).map((m, i) => <span key={i} className={`d3-mark d3-mark--${m}`} title={MARK[m] ?? m} />)}
        </span>
        <span className="d3-habit__streak">{props.streak > 0 ? <><Glyph name="flame" />{props.streak}</> : "–"}<span className="d3-sr"> {props.unit} streak</span></span>
        <span className="d3-habit__rate"><span className="d3-meter d3-meter--thin"><span style={{ width: `${props.rate}%` }} /></span><span>{props.rate}%</span></span>
        <button type="button" role="switch" aria-checked={props.done} disabled={busy}
          aria-label={`${props.name}: ${props.done ? "done today, press to undo" : "mark done for today"}`}
          className={"d3-check" + (props.done ? " is-on" : "")} onClick={toggle}>
          <Glyph name="check" />
        </button>
      </div>
    );
  },
});

// ---------- weather ----------

export const WeatherNow = defineComponent({
  name: "WeatherNow",
  description: "Current weather: temperature, condition, place, high/low, feels like, wind, rain chance, humidity.",
  props: z.object({
    temp: z.string(), condition: z.string(), place: z.string().optional(), high: z.string().optional(),
    low: z.string().optional(), feels: z.string().optional(), wind: z.string().optional(),
    rain: z.string().optional(), humidity: z.string().optional(), stale: z.boolean().optional(),
  }),
  component: ({ props }) => (
    <div className="d3-wx">
      <div className="d3-wx__main">
        <span className="d3-wx__temp">{props.temp}</span>
        <div className="d3-wx__cond">
          <span className="d3-row__title">{props.condition}</span>
          <span className="d3-row__meta">{[props.high && `H ${props.high}`, props.low && `L ${props.low}`].filter(Boolean).join("  ")}{props.place ? ` · ${props.place}` : ""}</span>
        </div>
      </div>
      <dl className="d3-wx__facts">
        {props.feels ? <div><dt>Feels like</dt><dd>{props.feels}</dd></div> : null}
        {props.wind ? <div><dt><Glyph name="wind" />Wind</dt><dd>{props.wind}</dd></div> : null}
        {props.rain ? <div><dt><Glyph name="drop" />Rain</dt><dd>{props.rain}</dd></div> : null}
        {props.humidity ? <div><dt>Humidity</dt><dd>{props.humidity}</dd></div> : null}
      </dl>
      {props.stale ? <p className="d3-note">Showing the last forecast; the weather service didn’t answer.</p> : null}
    </div>
  ),
});

export const Hourly = defineComponent({
  name: "Hourly",
  description: "The next hours: a temperature line with rain-chance bars under it.",
  props: z.object({ hours: z.array(z.object({ label: z.string(), temp: z.number(), rain: z.number() })) }),
  component: ({ props }) => {
    const h = props.hours ?? [];
    if (h.length < 2) return null;
    const W = 100 * h.length, H = 70, top = 14, bottom = 46;
    const temps = h.map((x) => x.temp), lo = Math.min(...temps), hi = Math.max(...temps), range = Math.max(1, hi - lo);
    const x = (i: number) => 50 + i * 100;
    const y = (t: number) => bottom - ((t - lo) / range) * (bottom - top);
    const line = h.map((p, i) => `${i ? "L" : "M"}${x(i)},${y(p.temp)}`).join(" ");
    return (
      <figure className="d3-hourly" aria-label={`Next ${h.length} hours: ${lo}° to ${hi}°, rain chance up to ${Math.max(...h.map((p) => p.rain))}%`}>
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
          {h.map((p, i) => p.rain > 0 ? (
            <rect key={i} className="d3-hourly__rain" x={x(i) - 18} width="36" y={H - (p.rain / 100) * 18} height={(p.rain / 100) * 18} rx="2" />
          ) : null)}
          <path className="d3-hourly__line" d={line} vectorEffect="non-scaling-stroke" />
        </svg>
        <div className="d3-hourly__labels" aria-hidden="true">
          {h.map((p, i) => (
            <span key={i}><b>{p.temp}°</b><small>{p.label}</small>{p.rain >= 30 ? <small className="d3-hourly__pct">{p.rain}%</small> : null}</span>
          ))}
        </div>
      </figure>
    );
  },
});

export const Advice = defineComponent({
  name: "Advice",
  description: "A short piece of advice or a warning. tone: warning, info, neutral.",
  props: z.object({ text: z.string(), tone: z.enum(["warning", "info", "neutral"]).optional(), icon: z.string().optional() }),
  component: ({ props }) => (
    <p className={`d3-advice d3-tone--${props.tone ?? "neutral"}`}>
      <Glyph name={props.icon ?? (props.tone === "warning" ? "alert" : "bulb")} /><span>{props.text}</span>
    </p>
  ),
});

// ---------- analytics ----------

export const Figure = defineComponent({
  name: "Figure",
  description: "One chart with its headline number: label, value, comparison line, then the chart.",
  props: z.object({
    label: z.string(), value: z.string(), sub: z.string().optional(), children: z.array(z.any()).optional(),
  }),
  component: ({ props, renderNode }) => (
    <figure className="d3-figure">
      <figcaption>
        <span className="d3-figure__label">{props.label}</span>
        <span className="d3-figure__value">{props.value}</span>
        {props.sub ? <span className="d3-row__meta">{props.sub}</span> : null}
      </figcaption>
      <div className="d3-figure__chart">{renderNode(props.children ?? [])}</div>
    </figure>
  ),
});

export const SplitBar = defineComponent({
  name: "SplitBar",
  description: "How a total splits into parts: one stacked bar plus a legend with time and share.",
  props: z.object({
    slices: z.array(z.object({ label: z.string(), time: z.string(), share: z.number(), color: z.string() })),
  }),
  component: ({ props }) => (
    <div className="d3-split">
      <div className="d3-split__bar" role="img" aria-label={(props.slices ?? []).map((s) => `${s.label} ${s.share}%`).join(", ")}>
        {(props.slices ?? []).map((s, i) => <span key={i} style={{ flexGrow: Math.max(1, s.share), background: s.color }} title={`${s.label}: ${s.time}`} />)}
      </div>
      <ul className="d3-split__legend">
        {(props.slices ?? []).map((s, i) => (
          <li key={i}><span className="d3-swatch" style={{ background: s.color }} /><span className="d3-split__name">{s.label}</span><span>{s.time}</span><span className="d3-split__pct">{s.share}%</span></li>
        ))}
      </ul>
    </div>
  ),
});

export const Footer = defineComponent({
  name: "Footer",
  description: "The status line at the bottom: local AI, Telegram, last update.",
  props: z.object({ items: z.array(z.string()), updated: z.string().optional() }),
  component: ({ props }) => (
    <footer className="d3-footer">
      {(props.items ?? []).map((t, i) => <span key={i}>{t}</span>)}
      {props.updated ? <span className="d3-footer__updated">Updated {props.updated}</span> : null}
    </footer>
  ),
});

export type { ReactNode };
