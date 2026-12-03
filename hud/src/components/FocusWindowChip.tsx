import { post } from "../api";
import Icon from "./Icon";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Win = {
  window: { start: string; end: string; start_iso: string; end_iso: string; minutes: number; now: boolean } | null;
  why?: string; scheduled?: boolean;
};

/** Today's best focus window, from when the user actually finishes things, as a tile: the window big, one action pill.
 *  Tap to start it now, or to have it start on its own; tap again to call it off. Hidden while a focus block runs. */
export default function FocusWindowChip({ version }: { version: number }) {
  const { data, reload } = useData<Win>("/api/focus/window", version, 10 * 60000);
  const focus = useData<{ active: boolean }>("/api/focus", version, 60000).data;
  const w = data?.window;
  if (!w || focus?.active) return null;
  const tap = async () => {
    try {
      if (w.now) {
        const left = Math.max(5, Math.round((new Date(w.end_iso).getTime() - Date.now()) / 60000));
        await post("/api/focus", { minutes: left, label: "Focus window" });
        toast(`Focus until ${w.end}: everything that isn't urgent waits`, { icon: "focus", tone: "done" });
      } else if (data?.scheduled) {
        await post("/api/focus/window", { cancel: true });
        toast("Focus window called off", { tone: "done" });
      } else {
        await post("/api/focus/window", { start: w.start_iso, end: w.end_iso });
        toast(`Focus starts on its own at ${w.start}`, { icon: "focus", tone: "done" });
      }
    } catch { toast("Couldn't set that up", { tone: "warn" }); }
    void reload();
  };
  const action = w.now ? "Start now" : data?.scheduled ? "Call off" : "Auto-start";
  return (
    <button className="deck-card press flex min-h-[68px] w-full items-center gap-3 p-3 text-left"
      title={data?.why ? `Why: ${data.why}` : undefined} onClick={() => void tap()}>
      <span className="icon-tile hue-violet"><Icon name="focus" size={16} /></span>
      <span className="min-w-0 flex-1">
        <span className="block text-[12px] font-medium text-faint">
          {w.now ? "Your focus window is now" : data?.scheduled ? "Focus starts on its own" : "Best focus window"}
        </span>
        <span className="num block text-[17px]">{w.start}–{w.end}</span>
      </span>
      <span className={`chip shrink-0 ${w.now || data?.scheduled ? "chip-glow" : ""}`}>{action}</span>
    </button>
  );
}
