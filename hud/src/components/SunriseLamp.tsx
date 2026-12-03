import { useState } from "react";
import { post } from "../api";
import { Card, TileHead } from "./Tile";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Lamp = {
  available: boolean; why?: string; on?: boolean; entity_id?: string | null; next_sunrise?: string | null;
  choices?: { entity_id: string; name: string }[];
};

/** Settings tile: Home Assistant turns the chosen plug or light on at sunrise, even with the PC off. */
export default function SunriseLamp({ version }: { version: number }) {
  const { data, reload } = useData<Lamp>("/api/sunrise-lamp", version);
  const [busy, setBusy] = useState(false);
  const [picked, setPicked] = useState("");
  const entity = picked || data?.entity_id || "";
  const rise = data?.next_sunrise ? new Date(data.next_sunrise) : null;

  const save = async (enabled: boolean, entity_id: string) => {
    setBusy(true);
    try {
      await post("/api/sunrise-lamp", { enabled, entity_id: entity_id || null });
      toast("Sunrise lamp saved", { tone: "done" });
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't save the sunrise lamp", { tone: "warn" });
    } finally {
      reload();
      setBusy(false);
    }
  };

  return (
    <Card className="p-5">
      <TileHead icon="spark" hue="sky" title="Sunrise lamp" />
      <p className="mt-1 text-[11.5px] text-faint">
        {!data ? "Checking Home Assistant…" : !data.available ? data.why
          : "Home Assistant turns it on at sunrise every day, even with the PC off."}
      </p>
      {data?.available && (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
          <select className="min-w-0 flex-1 basis-48 rounded-lg border border-white/10 bg-ink/60 px-3 py-2 text-[13px]"
            aria-label="Plug or light" value={entity} disabled={busy}
            onChange={(e) => { setPicked(e.target.value); if (data.on) void save(true, e.target.value); }}>
            <option value="" disabled>Pick a plug or light</option>
            {data.choices?.map((c) => <option key={c.entity_id} value={c.entity_id}>{c.name}</option>)}
          </select>
          <button className="switch" role="switch" aria-checked={!!data.on} data-on={!!data.on} aria-label="Sunrise lamp"
            disabled={busy || (!data.on && !entity)} onClick={() => void save(!data.on, entity)} />
          {rise && (
            <div className="w-full text-[11.5px] text-faint">
              Next sunrise: {rise.toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" })}
            </div>
          )}
        </div>
      )}
    </Card>
  );
}
