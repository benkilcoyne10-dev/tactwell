// The date and time formats the HUD repeats, in the user's locale, each from a Date, epoch ms or an ISO string (pass
// "2026-12-01T12:00" for a plain date, so no timezone slip). They were inlined at ~40 call sites; one copy each
// keeps the bundle under its ceiling. Pure, no imports.
type When = Date | number | string;

/** "2:30 PM" */
export const hm = (d: When) => new Date(d).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
/** "Tue" */
export const wd = (d: When) => new Date(d).toLocaleDateString([], { weekday: "short" });
/** "Tuesday" */
export const wdl = (d: When) => new Date(d).toLocaleDateString([], { weekday: "long" });
/** "Dec 1" */
export const md = (d: When) => new Date(d).toLocaleDateString([], { month: "short", day: "numeric" });
/** "Tue, Dec 1" */
export const wmd = (d: When) => new Date(d).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
