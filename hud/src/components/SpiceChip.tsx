import { NAME } from "../brand";
import { useState } from "react";
import { post } from "../api";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Spice = { id: number; employee: string; emoji: string; report: string };

/** Today's dare from Cayenne, the Chief of Mischief, until you say you're in or pass. A run of passes makes
 *  her back off to every other day. */
export default function SpiceChip({ version }: { version: number }) {
  const { data, reload } = useData<{ spice: Spice | null }>("/api/staff/spice", version, 15 * 60000);
  const [open, setOpen] = useState(false);
  const spice = data?.spice;
  if (!spice) return null;
  const answer = async (response: "in" | "pass") => {
    try {
      await post(`/api/staff/work/${spice.id}/respond`, { response });
      toast(response === "in" ? `${spice.emoji} ${spice.employee} approves.` : `${spice.emoji} Fine. Tomorrow, then.`, { tone: "done" });
    } catch { toast(`Couldn't reach ${NAME}`, { tone: "warn" }); }
    void reload();
  };
  return (
    <div className="deck-card flex flex-col gap-2 border border-[rgba(242,120,90,0.25)] p-3">
      <button className="flex items-start gap-2 text-left" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="text-[18px] leading-none" aria-hidden="true">{spice.emoji}</span>
        <span className={`min-w-0 flex-1 text-[13px] leading-snug ${open ? "" : "line-clamp-2"}`}>
          <span className="font-semibold">{spice.employee}: </span>{spice.report}
        </span>
      </button>
      <div className="flex gap-2">
        <button className="chip chip-glow py-1 text-[12px]" onClick={() => void answer("in")}>I'm in</button>
        <button className="chip py-1 text-[12px]" onClick={() => void answer("pass")}>Not today</button>
      </div>
    </div>
  );
}
