import { NAME } from "../brand";
import { hm } from "../clock";
import { post } from "../api";
import { useData } from "./useData";

type Entry = { ts: number; kind: string; what: string; source: string; outcome: string };
type Autostart = { enabled: boolean; supported: boolean; app_installed: boolean };

/** Open the Basil app at Windows sign-in (a shortcut in the Startup folder that waits for Basil first). */
function OpenAtSignIn({ version }: { version: number }) {
  const { data, reload } = useData<Autostart>("/api/autostart", version, 0);
  if (!data?.supported) return null;
  const toggle = async () => {
    try { await post("/api/autostart", { enabled: !data.enabled }); } catch { /* stays as it was */ }
    void reload();
  };
  return (
    <div className="mt-3 flex items-start gap-3">
      <button className="switch mt-0.5 shrink-0" role="switch" aria-checked={data.enabled} data-on={data.enabled} aria-label={`Open ${NAME} when I sign in`}
        onClick={() => void toggle()} />
      <div className="text-[13px]">
        Open {NAME} when I sign in
        <p className="mt-0.5 text-[11.5px] leading-snug text-faint">
          {data.enabled
            ? `Waits for ${NAME} to be up, then opens ${data.app_installed ? `the ${NAME} app` : `${NAME} in the browser`}.`
            : `Off: open ${NAME} yourself (Ctrl+Alt+B).`}
        </p>
      </div>
    </div>
  );
}

/** Basil at the controls of this PC: the on/off switch and what he did lately (every command, app and key). */
export default function PcControl({ version }: { version: number }) {
  const { data, reload } = useData<{ enabled: boolean; history: Entry[]; supported?: boolean }>("/api/pc", version, 60000);
  if (!data || data.supported === false) return null; // Windows-only: hidden on a Mac
  const toggle = async () => { await post("/api/pc", { enabled: !data.enabled }); void reload(); };
  return (
    <div className="mt-5 border-t border-white/[0.06] pt-4">
      <div className="flex items-start gap-3">
        <button className="switch mt-0.5 shrink-0" role="switch" aria-checked={data.enabled} data-on={data.enabled} aria-label={`${NAME} can use this computer`}
          onClick={() => void toggle()} />
        <div className="text-[13px]">
          <span className="deck-eyebrow">This computer</span>
          <p className="mt-0.5 text-[11.5px] leading-snug text-faint">
            {data.enabled
              ? `${NAME} can open apps and files, switch and close windows, play and pause, lock the screen and run commands when you ask. Anything that changes or deletes waits for your yes; security settings and passwords are off limits. "Hands off my computer" turns it off.`
              : `Off: ${NAME} won't touch this computer until you turn this back on or say "you can use my computer".`}
          </p>
        </div>
      </div>
      <OpenAtSignIn version={version} />
      {data.history.length > 0 && (
        <ul className="mt-2.5 space-y-1 text-[11.5px]">
          {data.history.slice(0, 8).map((h, i) => (
            <li key={i} className="flex gap-2">
              <span className="w-12 shrink-0 font-mono text-faint">{hm(h.ts * 1000)}</span>
              <span className="min-w-0 flex-1 truncate font-mono text-dim" title={h.what}>{h.what}</span>
              <span className={`shrink-0 ${h.outcome.startsWith("refused") ? "text-warn" : "text-faint"}`}>{h.outcome}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
