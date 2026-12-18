import { post } from "../api";
import { toast } from "./Toasts";
import { useData } from "./useData";

export type FlagsPage = { off: string[]; switches: { id: string; label: string; off_does: string; on: boolean }[]; cards?: string[] };

/** Which overnight features are on. Everything is on until the user switches it off (and while the feed loads). */
export function useFlags(version = 0) {
  const { data, reload } = useData<FlagsPage>("/api/flags", version);
  const off = new Set(data?.off ?? []);
  // "owner" is off on a new install; its cards wait for the answer, so they never flash up there
  const owner = !!data && !off.has("owner");
  return { on: (id: string) => !off.has(id), owner, switches: data?.switches ?? [], cards: data?.cards, reload };
}

/** One tap to switch an overnight feature off (or back on), shown only where the switch means something. */
export default function FlagSwitch({ id, version = 0, className = "" }: { id: string; version?: number; className?: string }) {
  const { switches, reload } = useFlags(version);
  const sw = switches.find((s) => s.id === id);
  if (!sw) return null;
  const flip = async () => {
    try {
      await post("/api/flags", { id, on: !sw.on });
      toast(sw.on ? `${sw.label} switched off` : `${sw.label} back on`, { tone: "done" });
      reload();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't switch it", { tone: "warn" });
    }
  };
  return (
    <button className={`chip shrink-0 py-1 text-[12px] hover:brightness-125 ${className}`} onClick={() => void flip()}
      title={sw.on ? sw.off_does : "Turn it back on"} aria-label={sw.on ? `Switch off ${sw.label}` : `Turn ${sw.label} back on`}>
      {sw.on ? "Turn off" : "Turn on"}
    </button>
  );
}
