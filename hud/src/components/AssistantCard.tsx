import { useEffect, useState } from "react";
import { api, post } from "../api";
import { PUBLIC_NAME, WORKED_URL, rememberAssistant } from "../brand";
import Avatar from "./Avatar";
import ClosenessPicker from "./ClosenessPicker";
import { HouseFirstRun } from "./HouseSetup";
import KeyCard from "./KeyCard";
import { toast } from "./Toasts";

export type Assistant = {
  name: string; product: string; avatar: string; avatars: string[]; asked: boolean;
  wake_phrase: string; wake_note: string; max_length: number;
};

const AVATAR_LABELS: Record<string, string> = { mark: "Tact", leaf: "Leaf", orbit: "Orbit", house: "House", wave: "Wave", sprout: "Sprout", lantern: "Lantern", owl: "Owl", moon: "Moon", kite: "Kite", pebble: "Pebble", acorn: "Acorn" };

export const loadAssistant = () => api<Assistant>("/api/assistant");

/** Name and look. Used by the first-run card and by Settings; a refused name shows why and changes nothing. */
export function AssistantForm({ now, firstRun, done }: { now: Assistant; firstRun?: boolean; done: (a: Assistant) => void }) {
  const [name, setName] = useState(now.name);
  const [avatar, setAvatar] = useState(now.avatar);
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState("");
  const send = async (body: object) => {
    setBusy(true); setWhy("");
    try { done((await post("/api/assistant", firstRun ? { ...body, install_count_told: true } : body)) as Assistant); }
    catch (e) { setWhy(e instanceof Error ? e.message : "Couldn't save that"); }
    finally { setBusy(false); }
  };
  return (
    <form className="flex flex-col gap-3" onSubmit={(e) => { e.preventDefault(); void send({ name, avatar }); }}>
      <label className="flex flex-col gap-1 text-[13px] text-text">
        Name your assistant
        <input value={name} maxLength={now.max_length} onChange={(e) => setName(e.target.value)} autoComplete="off"
          className="input px-3 py-2 text-[15px]" />
      </label>
      <p className="text-[11.5px] text-faint">
        This is also the wake word: say “Hey {name.trim() || PUBLIC_NAME}”. Pick an unusual name of four letters or more.
      </p>
      {now.wake_note && <p className="text-[12px] text-warn">{now.wake_note}</p>}
      <div role="radiogroup" aria-label="Avatar" className="flex flex-wrap gap-2">
        {now.avatars.map((id) => (
          <button key={id} type="button" role="radio" aria-checked={id === avatar} aria-label={AVATAR_LABELS[id] ?? id}
            title={AVATAR_LABELS[id] ?? id} onClick={() => setAvatar(id)}
            className={`grid h-11 w-11 place-items-center rounded-2xl bg-white/[0.04] ring-1 ${id === avatar ? "ring-2 ring-glow" : "ring-edge"}`}>
            <Avatar id={id} size={28} />
          </button>
        ))}
      </div>
      {why && <p role="alert" className="text-[12px] text-bad">{why}</p>}
      <div className="flex gap-2">
        <button type="submit" className="btn-primary px-4 py-2 text-[13px]" disabled={busy}>Save</button>
        {firstRun && <button type="button" className="btn py-2" disabled={busy} onClick={() => void send({ skip: true })}>Skip</button>}
      </div>
    </form>
  );
}

/** A change shows everywhere after one reload; the wake word changes on the PC at once. */
function applied(a: Assistant): boolean {
  if (!rememberAssistant(a.name, a.avatar)) return false;
  location.reload();
  return true;
}

export default function AssistantCard() {
  const [now, setNow] = useState<Assistant | null>(null);
  useEffect(() => { loadAssistant().then(setNow).catch(() => {}); }, []);
  if (!now) return null;
  return (
    <>
      <AssistantForm key={`${now.name}/${now.avatar}`} now={now}
        done={(a) => { if (!applied(a)) { setNow(a); toast("Saved", { tone: "done" }); } }} />
      <div className="mt-4 border-t border-white/[0.06] pt-3"><ClosenessPicker /></div>
    </>
  );
}

/** The first run asks once, then about the house; it also brings this screen up to date with a name chosen on another one. */
export function FirstRun() {
  const [ask, setAsk] = useState<Assistant | null>(null);
  const [next, setNext] = useState(false);
  const [fresh, setFresh] = useState(false); // this screen was just answered: it already said what the count sends
  useEffect(() => {
    loadAssistant().then((a) => { if (applied(a)) return; if (a.asked) setNext(true); else setAsk(a); }).catch(() => {});
  }, []);
  if (!ask) return next ? <><HouseFirstRun />{!fresh && <CountNote />}</> : null;
  return (
    <div className="fixed inset-0 z-[90] grid place-items-center overflow-y-auto bg-black/70 p-4">
      <div role="dialog" aria-modal="true" aria-label="Name your assistant" className="panel w-full max-w-sm p-5">
        <h2 className="title mb-3">Welcome to {PUBLIC_NAME}</h2>
        <AssistantForm now={ask} firstRun done={(a) => {
          setFresh(true);
          try { localStorage.setItem("tactwell.tour", "1"); } catch { /* no storage: no tour */ } // the tour follows the house step
          if (!applied(a)) { setAsk(null); setNext(true); }
        }} />
        <details className="mt-4 border-t border-white/[0.06] pt-3">
          <summary className="cursor-pointer text-[13px] text-dim">More choices, now or later in Settings</summary>
          <div className="mt-3"><ClosenessPicker /></div>
          <div className="mt-4 border-t border-white/[0.06] pt-3"><KeyCard firstRun /></div>
        </details>
        <p className="mt-2 text-[11.5px] text-faint">Did the install work? <a className="text-glow underline" href={WORKED_URL}
          target="_blank" rel="noreferrer">Tell us in 30 seconds</a>, even if it went fine.</p>
        <p className="mt-2 text-[11.5px] text-faint">The one-click install sends a random install id and its version once a day, so we can count installs. Nothing else. Turn it off in Settings.</p>
      </div>
    </div>
  );
}

type CountStatus = { install_count: { available: boolean; on: boolean; told: boolean } };

/** Once, on an install that updated itself from a version whose first-run screen didn't mention the install count:
 *  what it sends, and a way to turn it off. Nothing is counted until this has been answered (basil/feedback.py). */
function CountNote() {
  const [show, setShow] = useState(false);
  useEffect(() => {
    api<CountStatus>("/api/feedback").then((s) => setShow(s.install_count.available && !s.install_count.told)).catch(() => {});
  }, []);
  if (!show) return null;
  const answer = (on: boolean) => {
    setShow(false);
    void post("/api/feedback", { install_count_told: true, install_count: on }).catch(() => {});
  };
  return (
    <div className="fixed inset-0 z-[90] grid place-items-center overflow-y-auto bg-black/70 p-4">
      <div role="dialog" aria-modal="true" aria-label="Install count" className="panel w-full max-w-sm p-5">
        <h2 className="title mb-3">New in this version: an install count</h2>
        <p className="text-[13px] text-text">So we know how many installs are in use, {PUBLIC_NAME} can send a random id made for this install and its version number once a day. Nothing else. You can change this later in Settings, Feedback.</p>
        <div className="mt-4 flex flex-wrap gap-2">
          <button type="button" className="btn-primary px-4 py-2 text-[13px]" onClick={() => answer(true)}>OK, count it</button>
          <button type="button" className="btn px-4 py-2 text-[13px]" onClick={() => answer(false)}>Don't count it</button>
        </div>
      </div>
    </div>
  );
}
