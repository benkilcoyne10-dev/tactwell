/** Multi-Surface Mission Modes: labels and which card each surface shows. Pure, so node's tests can load it. */

export type MissionId = "workshop" | "call_prep" | "decompress" | "deadline_sprint";

export type MissionCard = {
  id: MissionId; name: string; subtitle: string; minutes: number; blurb: string; hud: string; phone: string;
};

export type MissionStatus = {
  enabled: boolean; active: boolean; text?: string; id?: MissionId; name?: string; subtitle?: string;
  minutes_left?: number; paused?: boolean; hud_view?: string; phone_card?: string; task?: string;
  dossier?: { title?: string; starts?: string | null; agenda?: string; prep_line?: string; who?: string[] } | null;
  milestones?: { label: string; minutes_left: number; reached: boolean }[];
  missions?: MissionCard[]; notes?: { text: string; at: string }[];
};

export const STARTERS: MissionCard[] = [
  { id: "workshop", name: "Workshop", subtitle: "Deep Build", minutes: 50, hud: "timer_task", phone: "pause_extend_note",
    blurb: "Crisp focus lights, quiet speakerphone, timer on the HUD, remote on the phone." },
  { id: "call_prep", name: "Call Prep", subtitle: "Briefing", minutes: 15, hud: "dossier", phone: "briefing",
    blurb: "Desk bulb up, next-meeting dossier on the HUD, a short spoken prep line." },
  { id: "decompress", name: "Decompress", subtitle: "Recovery", minutes: 20, hud: "recovery", phone: "recovery",
    blurb: "Warm dim lights, work notices paused, a light recovery view." },
  { id: "deadline_sprint", name: "Deadline Sprint", subtitle: "Countdown", minutes: 25, hud: "countdown", phone: "milestones",
    blurb: "High-clarity lights, countdown milestones, strict interruption filter." },
];

export function surfaceFor(status: MissionStatus | null, phone: boolean): "off" | "idle" | "hud" | "phone" {
  if (!status?.enabled) return "off";
  if (!status.active) return "idle";
  return phone ? "phone" : "hud";
}

export function remainingLabel(status: MissionStatus | null): string {
  if (!status?.active) return "";
  const left = status.minutes_left ?? 0;
  return `${status.name ?? "Mission"} · ${left} min left${status.paused ? " · paused" : ""}`;
}
