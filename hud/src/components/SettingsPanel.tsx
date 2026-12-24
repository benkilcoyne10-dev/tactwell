import { NAME } from "../brand";
import { useEffect, useState } from "react";
import { post } from "../api";
import { type Pref, usePref } from "../prefs";
import { numberFrom } from "../reviewActions";
import { play } from "../sounds";
import type { Basil } from "../useBasil";
import { LocalFirstPanel, PacksSetting } from "./FirstRun";
import SunriseLamp from "./SunriseLamp";
import { MissionModesSetting } from "./MissionModes";
import AssistantCard from "./AssistantCard";
import { GuideSwitch } from "./Guide";
import KeyCard from "./KeyCard";
import GarminCard from "./GarminCard";
import HouseCard from "./HouseSetup";
import { Card, TileHead } from "./Tile";
import { useFlags } from "./FlagSwitch";
import { toast } from "./Toasts";
import { useData } from "./useData";
import type { UpdateStatus } from "./UpdateBanner";

type Row = {
  key: string; label: string; kind: "choice" | "number" | "range" | "bool"; what: string; where: string;
  value: unknown; choices?: string[]; min?: number; max?: number; step?: number; unit?: string; effective?: string;
};
type Page = { server: Row[]; device: Row[]; speakers?: { name: string; job: string; now?: string }[] };

const ARC: Row = { key: "arc", label: "Arc reactor theme", kind: "bool", value: false, where: "device",
  what: "Cyan glow and faint scanlines, made for the wall display. Nothing moves." };

/** Basil → Settings: every switch in one place, each with a line on what it does and where it's saved. */
export default function SettingsPanel({ basil }: { basil: Basil }) {
  const { data, reload } = useData<Page>("/api/settings", basil.version);
  if (!data) return <div className="deck-card text-[13px] text-dim">Loading settings…</div>;
  return (
    <div className="space-y-3">
      <Group icon="spark" hue="violet" title={NAME} note="Saved on the PC, the same on every screen. Changes apply at once.">
        {data.server.map((r) => <ServerRow key={r.key} row={r} saved={reload} />)}
      </Group>
      <Group icon="flag" hue="basil" title="Packs" note="What this is for. A pack you leave out adds nothing to the screen.">
        <PacksSetting version={basil.version} />
      </Group>
      <div id="runs-on-this-pc" className="scroll-mt-16">
        <Group icon="shield" hue="sky" title="Runs on this PC" note="A model on this PC does the thinking: no account, no key. Claude is an optional upgrade.">
          <LocalFirstPanel version={basil.version} />
        </Group>
      </div>
      {!!data.speakers?.length && (
        <Group icon="spark" hue="sky" title="Speaker jobs" note="What each speaker is for.">
          {data.speakers.map((s) => (
            <div key={s.name} className="py-3">
              <div className="flex flex-wrap items-center gap-2 text-[13px] text-text">
                {s.name}{s.now && <span className="chip">{s.now}</span>}
              </div>
              <div className="text-[11.5px] text-faint">{s.job}</div>
            </div>
          ))}
        </Group>
      )}
      <Group icon="spark" hue="violet" title="API key" note={`Only a browser on the PC ${NAME} runs on can change it.`}>
        <div className="py-3"><KeyCard /></div>
      </Group>
      <Group icon="spark" hue="sky" title="Garmin" note="Optional. Sleep, heart rate, steps and workouts from Garmin Connect.">
        <div className="py-3"><GarminCard /></div>
      </Group>
      <Group icon="spark" hue="sky" title="Name and avatar" note="The name is what it is called on screen and the wake word.">
        <div className="py-3"><AssistantCard /></div>
      </Group>
      <Group icon="spark" hue="violet" title="Guide" note="The tour, tips by the chat box and the character on its perch. Tips off keeps the character.">
        <GuideSwitch />
      </Group>
      <Group icon="home" hue="sky" title="Your home" note="Home Assistant, and whether the house is off or a demo.">
        <div className="py-3"><HouseCard /></div>
      </Group>
      <SunriseLamp version={basil.version} />
      <Card className="p-5">
        <TileHead icon="spark" hue="violet" title="Mission Modes" />
        <p className="mt-1 text-[11.5px] text-faint">Off until you turn it on. Coordinates bulbs, the speakerphone, this HUD and the phone.</p>
        <MissionModesSetting version={basil.version} />
      </Card>
      <Optional />
      <Updates version={basil.version} />
      <Feedback version={basil.version} />
      <Group icon="phone" hue="sky" title="System settings" note="Kept on this phone or tablet; each screen decides for itself.">
        {data.device.map((r) => <DeviceRow key={r.key} row={r} />)}
        <DeviceRow row={ARC} />
      </Group>
    </div>
  );
}

/** A HUD 2.0 tile per group of settings: icon header, where they're saved, then the rows. */
function Group({ icon, hue, title, note, children }: { icon: string; hue: string; title: string; note: string; children: React.ReactNode }) {
  return (
    <Card className="p-5">
      <TileHead icon={icon} hue={hue} title={title} />
      <p className="mt-1 text-[11.5px] text-faint">{note}</p>
      <div className="mt-3 divide-y divide-white/[0.06]">{children}</div>
    </Card>
  );
}

function Line({ row, children }: { row: Row; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 py-3">
      <div className="min-w-0 flex-1 basis-56">
        <div className="text-[13px] text-text">{row.label}</div>
        <div className="text-[11.5px] text-faint">{row.what}</div>
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  );
}

function ServerRow({ row, saved }: { row: Row; saved: () => void }) {
  const [busy, setBusy] = useState(false);
  const save = async (value: unknown) => {
    setBusy(true);
    try {
      await post("/api/settings", { key: row.key, value });
      if (row.key === "cloud_voice") { // the choice is saved either way; no sample just means no sound
        void post<{ audio_b64: string; mime: string }>("/api/settings/voice-sample", {})
          .then((s) => new Audio(`data:${s.mime};base64,${s.audio_b64}`).play())
          .catch(() => undefined);
      }
      toast(`${row.label} saved`, { tone: "done" });
      saved();
    } catch (e) {
      toast(e instanceof Error ? e.message : `Couldn't save ${row.label.toLowerCase()}`, { tone: "warn" });
    } finally {
      setBusy(false);
    }
  };

  if (row.kind === "choice") {
    return (
      <Line row={row}>
        <div className="flex flex-wrap gap-1.5">
          {row.choices?.map((c) => (
            <button key={c} aria-pressed={c === row.value} disabled={busy} onClick={() => c !== row.value && save(c)}
              className={c === row.value ? "chip chip-glow" : "chip"}>{c}</button>
          ))}
        </div>
        {row.key === "autonomy" && row.value === "auto" && row.effective &&
          <div className="mt-1 text-right text-[11px] text-faint">acting as: {row.effective}</div>}
      </Line>
    );
  }
  if (row.kind === "range") return <Line row={row}><QuietHours row={row} busy={busy} save={save} /></Line>;
  return <Line row={row}><NumberField row={row} busy={busy} save={save} /></Line>;
}

function NumberField({ row, busy, save }: { row: Row; busy: boolean; save: (v: unknown) => void }) {
  const [v, setV] = useState(String(row.value ?? ""));
  useEffect(() => setV(String(row.value ?? "")), [row.value]);
  const changed = Number(v) !== Number(row.value);
  const hint = row.key === "garage_auto_close" && Number(row.value) === 0 ? "off"
    : row.key === "spend_cap" && Number(row.value) === 0 ? "no cap" : "";
  // an emptied box is not 0: for the spend cap, 0 means no cap
  const commit = () => {
    const n = numberFrom(v);
    if (n === null) toast(`${row.label}: type a number. Nothing changed.`, { tone: "warn" });
    else save(n);
  };
  return (
    <div className="flex items-center gap-2">
      <input type="number" inputMode="decimal" min={row.min} max={row.max} step={row.step} value={v}
        onChange={(e) => setV(e.target.value)} onKeyDown={(e) => e.key === "Enter" && changed && commit()}
        aria-label={row.label}
        className="w-20 rounded-lg border border-edge bg-raised px-2 py-1 text-right text-[13px] text-text" />
      {row.unit && <span className="text-[11.5px] text-faint">{row.unit}</span>}
      {hint && !changed && <span className="chip">{hint}</span>}
      {changed && <button className="btn btn-primary" disabled={busy} onClick={commit}>Save</button>}
    </div>
  );
}

function QuietHours({ row, busy, save }: { row: Row; busy: boolean; save: (v: unknown) => void }) {
  const cur = (row.value ?? {}) as { start?: string; end?: string };
  const [start, setStart] = useState(cur.start ?? "22:00");
  const [end, setEnd] = useState(cur.end ?? "08:00");
  useEffect(() => { setStart(cur.start ?? "22:00"); setEnd(cur.end ?? "08:00"); }, [cur.start, cur.end]);
  const changed = start !== cur.start || end !== cur.end;
  const field = "rounded-lg border border-edge bg-raised px-2 py-1 text-[13px] text-text";
  return (
    <div className="flex items-center gap-2 text-[12px] text-dim">
      <input type="time" value={start} onChange={(e) => setStart(e.target.value)} className={field} aria-label="Quiet from" />
      <span>to</span>
      <input type="time" value={end} onChange={(e) => setEnd(e.target.value)} className={field} aria-label="Quiet until" />
      {changed && <button className="btn btn-primary" disabled={busy} onClick={() => save({ start, end })}>Save</button>}
    </div>
  );
}

function DeviceRow({ row }: { row: Row }) {
  const [on, setOn] = usePref(row.key as Pref);
  return (
    <Line row={row}>
      <button className="switch mt-0.5" role="switch" aria-checked={on} data-on={on} aria-label={row.label}
        onClick={() => { setOn(!on); if (row.key === "sounds" && !on) window.setTimeout(() => play("confirm"), 50); }} />
    </Line>
  );
}

const OPTIONAL = ["23-google-workspace", "23-spotify", "23-phone-link", "23-bluetooth-presence", "23-house-automations",
  "23-package-check", "23-agenda-radar"];

/** Personal integrations: all optional, off in a new install. Nothing here reaches out until it is switched on. */
function Optional() {
  const { switches, reload } = useFlags();
  const rows = switches.filter((s) => OPTIONAL.includes(s.id));
  if (!rows.length) return null;
  const flip = async (id: string, on: boolean) => {
    try { await post("/api/flags", { id, on }); reload(); }
    catch (e) { toast(e instanceof Error ? e.message : "Couldn't change it", { tone: "warn" }); }
  };
  return (
    <Group icon="spark" hue="sky" title="Optional integrations" note={`Off until you turn one on. ${NAME} makes no call to any of them while it is off.`}>
      {rows.map((s) => (
        <div key={s.id} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 py-3">
          <div className="min-w-0 flex-1 basis-56">
            <div className="text-[13px] text-text">{s.label}</div>
            <div className="text-[11.5px] text-faint">{s.off_does}</div>
          </div>
          <button className="switch mt-0.5" role="switch" aria-checked={s.on} data-on={s.on} aria-label={s.label}
            onClick={() => void flip(s.id, !s.on)} />
        </div>
      ))}
    </Group>
  );
}

/** The one-click install's updates: the daily check and whether a downloaded update installs on its own. */
function Updates({ version }: { version: number }) {
  const { data, reload } = useData<UpdateStatus>("/api/updates", version);
  if (!data?.one_click) return null;
  const rows = [
    { key: "check", label: "Check for updates", on: data.settings.check,
      what: "Once a day, asks GitHub whether a newer version is out. Nothing about you is sent." },
    { key: "auto_install", label: "Install updates automatically", on: data.settings.auto_install,
      what: `A downloaded update installs the next time ${NAME} starts. Off: you choose when.` },
  ];
  const flip = async (key: string, on: boolean) => {
    try { await post("/api/updates", { [key]: on }); reload(); }
    catch (e) { toast(e instanceof Error ? e.message : "Couldn't change it", { tone: "warn" }); }
  };
  return (
    <Group icon="spark" hue="sky" title="Updates" note={`This is version ${data.current}. Updates are signed and checked before they install.`}>
      {rows.map((r) => (
        <div key={r.key} className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 py-3">
          <div className="min-w-0 flex-1 basis-56">
            <div className="text-[13px] text-text">{r.label}</div>
            <div className="text-[11.5px] text-faint">{r.what}</div>
          </div>
          <button className="switch mt-0.5" role="switch" aria-checked={r.on} data-on={r.on} aria-label={r.label}
            onClick={() => void flip(r.key, !r.on)} />
        </div>
      ))}
    </Group>
  );
}

type FeedbackStatus = { available: boolean; issues: string;
  install_count: { available: boolean; on: boolean; blocked: string | null; last_day: string | null } };

/** Feedback typed here goes to the site only on Send; the install count is one random-id ping a day (docs/PRIVACY.md). */
function Feedback({ version }: { version: number }) {
  const { data, reload } = useData<FeedbackStatus>("/api/feedback", version);
  const [msg, setMsg] = useState("");
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  if (!data) return null;
  const send = async () => {
    setBusy(true);
    try { await post("/api/feedback", { message: msg, email: email || null }); setMsg(""); toast("Sent. Thank you.", { tone: "done" }); }
    catch (e) { toast(e instanceof Error ? e.message : "Couldn't send it", { tone: "warn" }); }
    finally { setBusy(false); }
  };
  const count = data.install_count;
  const flip = async () => {
    try { await post("/api/feedback", { install_count: !count.on }); reload(); }
    catch (e) { toast(e instanceof Error ? e.message : "Couldn't change it", { tone: "warn" }); }
  };
  const field = "w-full rounded-lg border border-edge bg-raised px-2 py-1 text-[13px] text-text";
  return (
    <Group icon="spark" hue="sky" title="Feedback" note="Sent only when you press Send, with the version number added.">
      {data.available ? (
        <div className="space-y-2 py-3">
          <textarea className={field} rows={3} maxLength={1950} value={msg} onChange={(e) => setMsg(e.target.value)}
            aria-label="Your feedback" placeholder="What broke, or what you wish it did" />
          <input className={field} type="email" maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)}
            aria-label="Email (optional)" placeholder="Email (optional, only for new-version news)" />
          <button className="btn btn-primary" disabled={busy || !msg.trim()} onClick={() => void send()}>Send feedback</button>
        </div>
      ) : (
        <p className="py-3 text-[12px] text-dim">
          <a className="text-glow underline" href={data.issues} target="_blank" rel="noreferrer">Open an issue on GitHub</a>
        </p>
      )}
      {count.available && (
        <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 py-3">
          <div className="min-w-0 flex-1 basis-56">
            <div className="text-[13px] text-text">Count this install</div>
            <div className="text-[11.5px] text-faint">Once a day, sends a random id made for this install and the version number. Nothing else. Off also deletes the id.{count.blocked && count.on ? ` ${count.blocked}` : ""}</div>
          </div>
          <button className="switch mt-0.5" role="switch" aria-checked={count.on} data-on={count.on} aria-label="Count this install"
            onClick={() => void flip()} />
        </div>
      )}
    </Group>
  );
}
