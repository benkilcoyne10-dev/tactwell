import { useEffect, useState } from "react";
import { api, del, post } from "../api";
import { timeAgo } from "../lib";
import { toast } from "./Toasts";

type Status = {
  available: boolean; connected: boolean; from_env: boolean; waiting_for_code: boolean; editable: boolean;
  last: { at: number; ok: boolean; error?: string } | null;
};

/** Connect Garmin: sign in once on this PC. The password only goes to the PC, which sends it to Garmin and keeps
 *  the token Garmin gives back, not the password. */
export default function GarminCard() {
  const [now, setNow] = useState<Status | null>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState("");
  useEffect(() => { api<Status>("/api/garmin").then(setNow).catch(() => {}); }, []);
  if (!now) return null;
  if (!now.available) return <p className="text-[12px] text-faint">Garmin support isn't installed here.</p>;
  const run = async (fn: () => Promise<unknown>, done: (s: Status) => string) => {
    setBusy(true); setWhy("");
    try {
      const next = (await fn()) as Status;
      setNow(next); setCode(""); toast(done(next), { tone: "done" });
    } catch (e) {
      setWhy(e instanceof Error ? e.message : "That didn't work");
      api<Status>("/api/garmin").then(setNow).catch(() => {});
    } finally { setBusy(false); setPassword(""); }
  };
  const signed = (s: Status) => (s.waiting_for_code ? "Garmin sent you a code" : "Garmin connected");
  return (
    <form className="flex flex-col gap-2" onSubmit={(e) => {
      e.preventDefault();
      if (now.waiting_for_code) void run(() => post("/api/garmin/code", { code }), signed);
      else void run(() => post("/api/garmin", { email, password }), signed);
    }}>
      <p className="text-[13px] text-text">Garmin: {now.connected ? "connected" : "not connected"}
        {now.connected && now.last && (now.last.ok ? `, synced ${timeAgo(now.last.at)}` : `, last sync failed ${timeAgo(now.last.at)}`)}
      </p>
      <p className="text-[11.5px] text-faint">
        Uses garminconnect, an unofficial library, not a Garmin API: Garmin can change or block it. Your password is
        sent to Garmin once and not saved; a sign-in token stays on this PC.
      </p>
      {!now.editable && <p className="text-[12px] text-warn">Connect or disconnect in a browser on the PC this runs on.</p>}
      {now.from_env && <p className="text-[12px] text-warn">A Garmin email and password are set in .env. Remove them there to disconnect fully.</p>}
      {now.editable && !now.connected && !now.waiting_for_code && <>
        <input type="email" aria-label="Garmin email" placeholder="Garmin email" autoComplete="off" value={email}
          onChange={(e) => setEmail(e.target.value)} className="input px-3 py-2 text-[15px]" />
        <input type="password" aria-label="Garmin password" placeholder="Garmin password" autoComplete="new-password"
          value={password} onChange={(e) => setPassword(e.target.value)} className="input px-3 py-2 text-[15px]" />
      </>}
      {now.editable && now.waiting_for_code &&
        <input inputMode="numeric" aria-label="Garmin verification code" placeholder="Code Garmin sent" autoComplete="one-time-code"
          value={code} onChange={(e) => setCode(e.target.value.trim())} className="input px-3 py-2 text-[15px]" />}
      {why && <p role="alert" className="text-[12px] text-bad">{why}</p>}
      {now.editable && <div className="flex gap-2">
        {(now.waiting_for_code || !now.connected) &&
          <button type="submit" className="btn-primary px-4 py-2 text-[13px]"
            disabled={busy || (now.waiting_for_code ? !code : !email || !password)}>
            {busy ? "Asking Garmin…" : now.waiting_for_code ? "Send code" : "Connect Garmin"}
          </button>}
        {now.connected && <button type="button" className="btn py-2" disabled={busy}
          onClick={() => { if (window.confirm("Disconnect Garmin? The saved sign-in is deleted; numbers already pulled stay.")) void run(() => del("/api/garmin"), () => "Garmin disconnected"); }}>
          Disconnect
        </button>}
      </div>}
    </form>
  );
}
