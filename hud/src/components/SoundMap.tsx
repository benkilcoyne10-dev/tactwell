import { useData } from "./useData";

type Device = {
  key: string; name: string; room: string; link: string; what: string; job: string;
  delay_ms: number | null; delay: string; connected: boolean | null; note: string;
};

/** Every speaker and mic: where it is, how it's joined, its delay (and whether that was measured), and its job. */
export default function SoundMap({ version }: { version: number }) {
  const { data } = useData<{ devices: Device[] }>("/api/soundmap", version, 30000);
  if (!data?.devices.length) return null;
  const on = data.devices.filter((d) => d.connected).length;
  return (
    <details className="mt-5 border-t border-white/[0.06] pt-4">
      <summary className="flex cursor-pointer items-center gap-2">
        <span className="deck-eyebrow">Sound map</span>
        <span className="ml-auto text-[11.5px] text-faint">{on} of {data.devices.length} seen now</span>
      </summary>
      <ul className="mt-2 space-y-2">
        {data.devices.map((d) => (
          <li key={d.key} className="flex gap-2 text-[12.5px] leading-snug">
            <span className={`dot mt-1.5 shrink-0 ${d.connected ? "bg-glow" : d.connected === false ? "bg-warn" : "bg-white/20"}`} />
            <div className="min-w-0">
              <div className="text-dim">
                {d.name} <span className="text-faint">· {d.room} · {d.what}</span>
                <span className="sr-only">{d.connected ? ", connected" : d.connected === false ? ", not connected" : ", not checked"}</span>
              </div>
              <div className="text-[11.5px] text-faint">
                {d.link} · {d.delay_ms == null ? "delay not measured" : `${d.delay_ms} ms, ${d.delay}`} · {d.job}
                {d.note && <span className="text-warn"> · {d.note}</span>}
              </div>
            </div>
          </li>
        ))}
      </ul>
    </details>
  );
}
