import type { Action } from "../useBasil";
import Icon from "./Icon";

type Shown = { icon: string; text: string; tone: "glow" | "warm" | "warn" | "dim" };

const ROOM = (v: unknown) => String(v ?? "").replace(/_/g, " ");

/** What a tool call means, in words, for the chat. Unknown tools fall back to their name. */
export function describe(a: Action): Shown {
  const i = a.input;
  switch (a.name) {
    case "set_light":
      return { icon: "bulb", tone: i.on === false ? "dim" : "warm",
        text: `${ROOM(i.room)} light ${i.on === false ? "off" : [i.color, i.brightness ? `${i.brightness}%` : ""].filter(Boolean).join(" ") || "on"}` };
    case "set_lock":
      return { icon: i.locked === false ? "unlock" : "lock", tone: i.locked === false ? "warn" : "glow",
        text: `${ROOM(i.door)} door ${i.locked === false ? "unlock requested" : "locked"}` };
    case "set_garage":
      return { icon: "garage", tone: i.open ? "warn" : "glow", text: i.open ? "Garage open requested" : "Garage closed" };
    case "set_thermostat":
      return { icon: "thermo", tone: "dim", text: `Thermostat${i.target_f ? ` to ${i.target_f}°` : ""}${i.mode ? ` (${i.mode})` : ""}` };
    case "set_house_mode":
      return { icon: i.mode === "night" ? "moon" : i.mode === "away" ? "away" : "sun", tone: "dim", text: `House set to ${i.mode}` };
    case "add_task":
      return { icon: "tasks", tone: "glow", text: `Task: ${String(i.title ?? "")}` };
    case "update_task":
      return { icon: "tasks", tone: "dim", text: `Task updated${i.state ? `: ${String(i.state).replace(/_/g, " ")}` : ""}` };
    case "add_open_loop":
      return { icon: "tasks", tone: "dim", text: `Loop: ${String(i.what ?? "")}` };
    case "set_reminder":
    case "add_reminder":
      return { icon: "activity", tone: "glow", text: `Reminder: ${String(i.text ?? i.what ?? "")}` };
    case "remember":
    case "save_memory":
      return { icon: "memory", tone: "dim", text: "Remembered that" };
    case "web_search":
      return { icon: "vision", tone: "dim", text: `Searched: ${String(i.query ?? "the web")}` };
    case "web_fetch":
      return { icon: "vision", tone: "dim", text: "Read a web page" };
    case "run_protocol":
      return { icon: "shield", tone: "glow", text: `${String(i.name ?? "")} protocol engaged` };
    case "remind_at_place":
      return { icon: i.when === "leave" ? "away" : "home", tone: "glow",
        text: `${i.when === "leave" ? "When you leave" : "When you get home"}: ${String(i.text ?? "")}` };
    case "set_timer":
      return { icon: "activity", tone: "glow", text: `Timer${i.minutes ? ` for ${i.minutes} min` : ""}${i.label ? `: ${String(i.label)}` : ""}` };
    case "save_rule":
      return { icon: "shield", tone: "glow", text: "Saved a standing rule" };
    case "forget":
    case "forget_about":
      return { icon: "memory", tone: "dim", text: "Forgot that" };
    case "write_note":
    case "append_to_file":
      return { icon: "memory", tone: "dim", text: `Wrote ${String(i.path ?? "a note")}` };
    case "create_new_skill":
      return { icon: "skills", tone: "warm", text: `Drafted skill${i.name ? ` ${String(i.name)}` : ""} (needs approval)` };
    case "log_food":
      return { icon: "health", tone: "dim", text: "Logged food" };
    case "mindmap_add":
    case "mindmap_update":
      return { icon: "mindmap", tone: "dim", text: `Mind map: ${String(i.label ?? "updated")}` };
    case "confirm_action":
      return { icon: "shield", tone: "warn", text: "Tried to confirm" };
    case "analyze_camera":
      return { icon: "vision", tone: "dim", text: `Looked at the ${ROOM(i.camera) || "camera"}` };
    case "daily_briefing":
      return { icon: "sun", tone: "dim", text: "Put together the briefing" };
    case "github_scout_run":
      return { icon: "skills", tone: "glow", text: "Scouted GitHub for improvements" };
    case "speak":
      return { icon: "speaker", tone: "dim", text: `Spoke in the ${ROOM(i.room) || "house"}` };
    default:
      return { icon: "spark", tone: "dim", text: a.name.replace(/_/g, " ") };
  }
}

const TONE: Record<Shown["tone"], string> = {
  glow: "border-glow/25 bg-glow/[0.06] text-glow",
  warm: "border-warm/25 bg-warm/[0.06] text-warm",
  warn: "border-warn/30 bg-warn/[0.07] text-warn",
  dim: "border-edge bg-raised text-dim",
};

/** Compact cards for the things Basil did while answering (lights, locks, tasks, searches…). */
export default function ActionCards({ actions }: { actions: Action[] }) {
  // Reading tools (list_*, get_*) are noise in the chat; the trace still has them.
  // A tool whose answer shows as a rich card (weather, calendar, packages, house) needs no chip as well.
  const shown = actions.filter((a) => !a.card && !/^(list_|get_|read_|search_|recall|calendar_events|email_summary|health_summary|gym_sessions|mindmap_view|system_status|github_scout_report|answer_guess|note_guess)/.test(a.name));
  if (!shown.length) return null;
  return (
    <div className="mt-2 flex flex-wrap gap-1.5">
      {shown.map((a) => {
        const d = describe(a);
        const failed = a.ok === false;
        return (
          <span key={a.id} className={`inline-flex items-center gap-1.5 rounded-lg border px-2 py-1 text-[11.5px] font-medium animate-rise ${failed ? TONE.warn : TONE[d.tone]}`}>
            <Icon name={d.icon} size={13} />
            <span>{d.text.charAt(0).toUpperCase() + d.text.slice(1)}</span>
            {a.ok === undefined && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" />}
            {failed && <span className="text-[10px] uppercase tracking-wide">failed</span>}
          </span>
        );
      })}
    </div>
  );
}
