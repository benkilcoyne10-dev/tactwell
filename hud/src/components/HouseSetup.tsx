import { useEffect, useState } from "react";
import { api, post } from "../api";
import { DEVICE_REQUEST_URL, PUBLIC_NAME } from "../brand";

type Setup = {
  ask: boolean; devices: string[]; house: "off" | "demo" | "live"; restart_needed: boolean; locked: string;
};

const load = () => api<Setup>("/api/house-setup");

/** "Do you use Home Assistant?", under Settings. */
function HouseForm({ now, done }: { now: Setup; done: (s: Setup) => void }) {
  const [ha, setHa] = useState(now.devices.includes("home_assistant"));
  // older answers are no longer asked about, and are kept as they were saved
  const devices = [...now.devices.filter((d) => d !== "home_assistant"), ...(ha ? ["home_assistant"] : [])];
  const [demo, setDemo] = useState(now.house === "demo");
  const [found, setFound] = useState("");
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState("");
  const run = async (job: () => Promise<void>) => {
    setBusy(true); setWhy("");
    try { await job(); }
    catch (e) { setWhy(e instanceof Error ? e.message : "Couldn't save that"); }
    finally { setBusy(false); }
  };
  const send = (body: object) => run(async () => done(await post<Setup>("/api/house-setup", body)));
  const look = () => run(async () => {
    setFound((await post<{ line: string }>("/api/house-setup/find", { consent: true })).line);
  });
  const pick = (yes: boolean, label: string) => (
    <label className="flex items-center gap-2 text-[13px] text-text">
      <input type="radio" name="ha" checked={ha === yes} onChange={() => setHa(yes)} />
      {label}
    </label>
  );
  return (
    <form className="flex flex-col gap-3" onSubmit={(e) => {
      e.preventDefault();
      const house = demo ? "demo" : "off";
      void send(now.locked ? { devices } : demo !== (now.house === "demo") ? { devices, house } : { devices });
    }}>
      <p className="text-[12px] text-dim">
        Through Home Assistant: lights, door locks, a thermostat and a garage door.
        Controlling a real house is not yet verified on a clean install.
      </p>
      {pick(true, "I use Home Assistant")}
      {pick(false, "Not yet")}
      <div className="text-[12px] text-dim">
        <button type="button" className="btn py-1.5" disabled={busy} onClick={() => void look()}>Look for devices on this network</button>
        <p className="mt-1 text-faint">Only when pressed. It asks homeassistant.local:8123 and looks for Google Cast speakers.</p>
        {found && <p role="status" className="mt-1">{found}</p>}
      </div>
      {ha && (
        <div className="rounded-xl bg-white/[0.04] p-3 text-[12px] text-dim">
          <p>
            To connect: set HA_URL, HA_TOKEN and HARDWARE_MODE=live in <code>.env</code>, add your device map and restart.
            Steps: README, “Moving to your real house”.
          </p>
        </div>
      )}
      {now.locked ? <p className="text-[12px] text-dim">{now.locked}</p>
        : (
          <label className="flex items-center gap-2 text-[13px] text-text">
            <input type="checkbox" checked={demo} onChange={(e) => setDemo(e.target.checked)} />
            Show me a demo house (made-up rooms, no real devices)
          </label>
        )}
      {now.restart_needed && <p role="status" className="text-[12px] text-warn">Restart {PUBLIC_NAME} to apply the house change.</p>}
      {why && <p role="alert" className="text-[12px] text-bad">{why}</p>}
      <div className="flex gap-2">
        <button type="submit" className="btn-primary px-4 py-2 text-[13px]" disabled={busy}>Save</button>
      </div>
    </form>
  );
}

export default function HouseCard() {
  const [now, setNow] = useState<Setup | null>(null);
  useEffect(() => { load().then(setNow).catch(() => {}); }, []);
  return now && <HouseForm key={JSON.stringify(now)} now={now} done={setNow} />;
}

/** The first run offers only what works on a clean install: the demo house, in one press. */
function DemoOffer({ done }: { done: (s: Setup) => void }) {
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState("");
  const send = async (body: object) => {
    setBusy(true); setWhy("");
    try { done(await post<Setup>("/api/house-setup", body)); }
    catch (e) { setWhy(e instanceof Error ? e.message : "Couldn't save that"); }
    finally { setBusy(false); }
  };
  return (
    <div className="flex flex-col gap-3">
      <p className="text-[13px] text-text">Try it on a demo house: made-up rooms, no real devices.</p>
      {why && <p role="alert" className="text-[12px] text-bad">{why}</p>}
      <div className="flex gap-2">
        <button type="button" className="btn-primary px-4 py-2 text-[13px]" disabled={busy}
          onClick={() => void send({ devices: [], house: "demo" })}>Use the demo house</button>
        <button type="button" className="btn py-2" disabled={busy} onClick={() => void send({ skip: true })}>Not now</button>
      </div>
      {DEVICE_REQUEST_URL && (
        <a className="text-[12px] text-dim underline" href={DEVICE_REQUEST_URL} target="_blank" rel="noreferrer">
          Request a device
        </a>
      )}
    </div>
  );
}

/** The first run is over: start the guide's tour if the name step asked for it. */
function firstRunDone() {
  document.documentElement.dataset.firstRun = "done"; // NamePrompt waits for this: one question at a time
  dispatchEvent(new Event("tactwell:first-run-done"));
  try { if (localStorage.getItem("tactwell.tour") === "1") localStorage.setItem("tactwell.tour", "go"); } catch { return; }
  dispatchEvent(new Event("tactwell:tour"));
}

/** Asked once, on a new install only (the server decides). */
export function HouseFirstRun() {
  const [now, setNow] = useState<Setup | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => { load().then((s) => { setNow(s); setOpen(s.ask); }).catch(() => {}); }, []);
  useEffect(() => { if (now && !open) firstRunDone(); }, [now, open]);
  if (!open || !now) return null;
  return (
    <div className="fixed inset-0 z-[90] grid place-items-center overflow-y-auto bg-black/70 p-4">
      <div role="dialog" aria-modal="true" aria-label="Your home" className="panel w-full max-w-sm p-5">
        <h2 className="title mb-3">Your home</h2>
        {now.ask
          ? <DemoOffer done={(s) => { setNow(s); setOpen(s.restart_needed); }} />
          : (
            <>
              <p className="text-[13px] text-text">Saved. Restart {PUBLIC_NAME} to open the demo house. It is a simulator.</p>
              <button type="button" className="btn-primary mt-3 px-4 py-2 text-[13px]" onClick={() => setOpen(false)}>OK</button>
            </>
          )}
        <p className="mt-3 text-[11.5px] text-faint">You can change this later in Assistant, Settings.</p>
      </div>
    </div>
  );
}
