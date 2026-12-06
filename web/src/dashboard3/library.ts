// Dashboard 3's OpenUI library: the built-in library (charts, Modal, Form, Input…) extended with Dashboard 3's own
// components and one custom action. Only this page uses it: the AI chat and AI dashboards keep the built-in library,
// so their prompts don't change.
import { defineAction } from "@openuidev/react-lang";
import { openuiLibrary } from "@openuidev/react-ui";
import { z } from "zod";
import * as c from "./components";

/** @OpenPage("schedule"): ask the Mac app to show one of its own pages. Handled in Dashboard3.tsx. */
export const openPage = defineAction({
  name: "OpenPage",
  description: "Show one of the Mac app's pages: schedule, tasks, habits, goals, agent, assistant, settings.",
  params: z.object({ page: z.string() }),
});

export const dashboard3Library = openuiLibrary.extend({
  components: {
    add: [
      c.Board, c.Columns, c.Panel, c.Group, c.Empty, c.Note, c.Act, c.Segment, c.Segments, c.Masthead, c.Stat,
      c.StatStrip, c.Notice, c.DayTimeline, c.EventRow, c.FreeSlot, c.Meter, c.TaskRow, c.Insight, c.Activity,
      c.HabitTable, c.HabitRow, c.WeatherNow, c.Hourly, c.Advice, c.Figure, c.SplitBar, c.Footer,
    ],
  },
  actions: { add: [openPage] },
});
