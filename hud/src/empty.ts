import { NAME } from "./brand.ts";
/** Every empty state in the HUD, in one place. The rule (pinned by tests/test_empty_states.py and
 * hud/tests/empty.test.ts): an empty card never just says "nothing". It says what will appear here
 * and when, so the user knows whether to wait, act, or stop looking. `wit` is the user's setting from
 * Basil → Us: "off" plain, "light" (default) a small aside, "full" lets Basil be himself. */
export type Wit = "off" | "light" | "full";

// light falls back to plain and full to light, so a sentence that's the same in every setting is written once
// (each repeat shipped in the build). null = "same as plain" when only full differs.
const pick = (wit: Wit, plain: string, light?: string | null, full?: string): string => {
  const l = light ?? plain;
  return wit === "off" ? plain : wit === "full" ? full ?? l : l;
};

export const EMPTY = {
  inbox: (wit: Wit = "light") => pick(wit, `Nothing waiting. ${NAME} turns new mail into steps here.`,
    "Nothing waiting. New mail that needs a step lands here within a few minutes of arriving.",
    "Inbox, handled. New mail that needs a step lands here within a few minutes of arriving."),
  moments: (wit: Wit = "light") => pick(wit, `None yet. ${NAME} keeps the ones that matter: wins, jokes that landed, hard days you got through.`,
    null,
    "None yet. Give it time: wins, jokes that landed, hard days you got through."),
  noticed: (wit: Wit = "light") => pick(wit, "Nothing yet. Patterns show up after a few weeks of Garmin data, workouts and notice feedback.",
    null,
    "Nothing yet. I'd rather wait for a few weeks of real data than guess."),
  notifications: (wit: Wit = "light") => pick(wit,
    `Nothing yet. Heads-ups, held notices and replies land here the moment ${NAME} sends them.`,
    null,
    `Nothing yet. Quiet is good. Heads-ups land here the moment ${NAME} has one worth sending.`),
  calendar: (wit: Wit = "light") => pick(wit,
    "Nothing on the calendar for the next two days. New events show up here within a few minutes of being added.",
    null,
    "Two clear days. New events show up here within a few minutes of being added."),
  ambientCalendar: (wit: Wit = "light") => pick(wit,
    "Nothing on the calendar. New events appear here within a few minutes.",
    "Nothing on the calendar. Enjoy it. New events appear here within a few minutes."),
  workouts: (wit: Wit = "light") => pick(wit,
    "No workouts in the last 7 days. Each one appears here after your Garmin syncs, or when you log a lift.",
    null,
    "A quiet week for training. Each workout appears here after your Garmin syncs, or when you log a lift."),
  habits: (wit: Wit = "light") => pick(wit,
    "No habits tracked yet. Tap + Habit and each one gets its own grid here, filled in as you check it off.",
    null,
    "No habits yet. Tap + Habit and I'll keep the grid honest from the first day."),
  upkeep: (wit: Wit = "light") => pick(wit,
    "No upkeep jobs yet. They appear here once the house is set up, each counting from the day you last did it."),
  errors: (wit: Wit = "light") => pick(wit,
    "Nothing in the log. Errors would show here as they happen, and the nightly health check reports them in the morning.",
    "Nothing in the log. Good. Errors would show here as they happen, and the nightly health check reports them in the morning."),
  skills: (wit: Wit = "light") => pick(wit,
    `No skills yet. Ask ${NAME} to build one, and it waits here for your approval before it can run.`,
    null,
    "No skills yet. Ask me to build one, and it waits here for your approval before it can run."),
  motion: (wit: Wit = "light") => pick(wit,
    "No motion yet. The last time someone moved here shows once a sensor reports."),
  freshStart: (wit: Wit = "light") => pick(wit,
    "No plan yet. This page shows a step-by-step plan, like one for a move, with a date for each step. There is nothing to do here until you have one."),
};

export type EmptyKey = keyof typeof EMPTY;
