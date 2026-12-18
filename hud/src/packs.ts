// First-run packs (basil/packs.py): which pages show for the packs the owner picked, and the words for the pick.

export type Pack = { id: string; title: string; blurb: string; includes: string[]; on: boolean };
// restart: the features only a restart can finish switching, by name. Pages and tools switch at once.
export type PacksState = { picked: boolean; show_picker: boolean; packs: Pack[]; hidden_tabs: string[]; restart: string[] };
/** A pack's try-it card (basil/pack_samples.py): made-up data, nothing saved. */
export type SampleCard = {
  sample: true; pack: string; title: string; said_label: string; said: string; rows: { label: string; value: string }[];
  draft?: string | null; rest_s?: number | null; note: string;
};
export type FirstRunStep = "packs" | "try" | "local";
export type Online = { name: string; what: string; on: boolean };
/** An "Install Ollama" run or a model download in progress (basil/localsetup.py, LocalEngine.pull). */
export type Progress = { status?: string; percent?: number; mbps?: number; say?: string; model?: string; error?: string };
export type Hardware = {
  known: boolean; gpu?: string | null; vram_gb?: number | null; ram_gb?: number | null; disk_free_gb?: number | null;
  disk?: string; driver?: string; notes?: string[];
};
export type LocalFirst = {
  ok: boolean; at?: number; ollama?: string; model?: string; jobs?: boolean; chat?: string; say?: string; how?: string;
  warn?: string; short_memory?: boolean; recommend?: { model: string; gb: number | null } | null; online: Online[];
  hardware?: Hardware; install?: Progress; pull?: Progress; can_install?: boolean; pull_block?: string;
};

export function togglePack(ids: readonly string[], id: string): string[] {
  return ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id];
}

/** "Home by voice and Fitness", or the line for none. */
export function pickLine(packs: readonly Pack[]): string {
  const on = packs.filter((p) => p.on).map((p) => p.title);
  return on.length ? joined(on) : "No packs: just the basics";
}

const joined = (names: readonly string[]): string =>
  names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;

/** First run: pick, then a try-it card for each picked pack (none picked: no such step), then the model on this PC. */
export function firstRunSteps(picked: number): FirstRunStep[] {
  return picked ? ["local", "packs", "try"] : ["local", "packs"];  // the model first, so a sample can use it
}

/** Only for a feature that is wired in at start-up; "" when the whole pick already applies. */
export function restartLine(names?: readonly string[] | null): string {
  return names?.length ? `Restart to finish switching ${joined(names)}.` : "";
}

/** 90 -> "1:30" */
export function mmss(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

/** What still goes online, set-up ones first; and the one-line count above the list. */
export function onlineRows(rows: readonly Online[] | undefined): { rows: Online[]; line: string } {
  const list = [...(rows ?? [])].sort((a, b) => Number(b.on) - Number(a.on));
  const n = list.filter((r) => r.on).length;
  return { rows: list, line: n ? `${n} thing${n === 1 ? "" : "s"} set up to go online. Everything else stays on this PC.`
    : "Nothing is set up to go online. Everything stays on this PC." };
}

const gb = (n: number) => `${Math.round(n)} GB`;

/** This PC in one line: "NVIDIA GeForce RTX 4070 (12 GB) · 32 GB memory · 40 GB free on D:\". "" when not read. */
export function hardwareLine(hw: Hardware | undefined): string {
  if (!hw?.known) return "";
  return [hw.gpu ? `${hw.gpu}${hw.vram_gb ? ` (${gb(hw.vram_gb)})` : ""}` : "No separate graphics card",
    hw.ram_gb ? `${gb(hw.ram_gb)} memory` : "",
    hw.disk_free_gb != null ? `${gb(hw.disk_free_gb)} free on ${hw.disk || "the drive"}` : ""].filter(Boolean).join(" · ");
}

/** "42% · 12.3 MB a second"; "" until the size is known. */
export function progressLine(p: Progress | undefined): string {
  if (!p || p.percent == null || p.percent < 0) return "";
  return p.mbps ? `${p.percent}% · ${p.mbps.toFixed(1)} MB a second` : `${p.percent}%`;
}

const INSTALLING = ["downloading", "checking", "installing", "starting"];
export type SetupStep = { kind: "installing" | "pulling" | "install" | "download" | "none"; working: boolean; line: string; warn: string };

/** What the setup shows under the check line: a download that's running, or the one button that comes next. */
export function setupStep(r: LocalFirst): SetupStep {
  const i = r.install ?? {}, p = r.pull ?? {};
  const join = (...parts: (string | undefined)[]) => parts.filter(Boolean).join(" ");
  if (INSTALLING.includes(i.status ?? ""))
    return { kind: "installing", working: true, warn: "", line: join(i.say, i.status === "downloading" ? progressLine(i) : "") };
  if (p.status && p.status !== "success" && p.status !== "failed")
    return { kind: "pulling", working: true, warn: "",
      line: p.status === "waiting" ? "The connection dropped. Carrying on from where it stopped."
        : p.status === "cleaning" ? "The download was damaged. Starting it again."
        : join(`Downloading ${p.model}.`, progressLine(p)) };
  if (r.can_install && i.status !== "done")
    return { kind: "install", working: false, warn: i.status === "failed" ? i.say ?? "" : "",
      line: "About a 2 GB download from ollama.com. Nothing downloads until you press Install." };
  if (r.recommend && r.ollama !== "missing" && p.status !== "success")
    return { kind: "download", working: false, warn: r.pull_block || (p.status === "failed" ? p.error ?? "" : ""),
      line: r.pull_block ? "" : `${r.recommend.gb ? `About ${r.recommend.gb} GB` : "A download"} from Ollama's library. Nothing downloads until you press Download.` };
  return { kind: "none", working: false, line: "", warn: "" };
}
