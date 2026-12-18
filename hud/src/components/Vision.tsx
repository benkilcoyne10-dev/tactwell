import { useEffect, useState } from "react";
import { api, post, withToken } from "../api";
import { timeAgo } from "../lib";
import type { Basil } from "../useBasil";
import { Card, TileHead } from "./Tile";
import { useAction, useData } from "./useData";

type Analysis = { summary: string; objects: { label: string; confidence: number; location: string }[]; events: string[]; severity: string; should_alert: boolean; answer: string };
type Camera = { id: string; name: string; room: string; source: string; latest: Analysis | null; analysed_at?: number | null; error?: string | null };

type Seen = { events: { ts: number; camera: string; text: string; thumb: string | null }[]; simulated: boolean };

const SEVERITY: Record<string, string> = { info: "text-dim", notice: "text-glow", warning: "text-warn", critical: "text-bad" };
const OLD_READ_S = 3600; // past this a read no longer describes the frame under it

/** Live frames from every camera with Claude's latest read laid over them. */
export default function Vision({ basil }: { basil: Basil }) {
  const cams = useData<Camera[]>("/api/cameras", basil.version);
  const seen = useData<Seen>("/api/cameras/events", basil.version);
  const [tick, setTick] = useState(0);
  const [question, setQuestion] = useState("");
  const act = useAction();
  const [dead, setDead] = useState<Record<string, boolean>>({});

  useEffect(() => {
    const id = window.setInterval(() => setTick((t) => t + 1), 2000);
    return () => window.clearInterval(id);
  }, []);

  const list = cams.data ?? [];
  if (cams.data && !list.length) {
    // No cameras (the house is off until Home Assistant is live): one honest tile, no dead "Ask" box
    return (
      <Card className="p-5">
        <TileHead icon="vision" hue="amber" title="Cameras">
          <span className="chip">Not connected yet</span>
        </TileHead>
        <p className="mt-2 text-[11px] text-faint">Frames and Claude's reads show here once cameras join Home Assistant.</p>
      </Card>
    );
  }

  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {list.map((c) => {
        const old = !!c.analysed_at && Date.now() / 1000 - c.analysed_at > OLD_READ_S;
        const read = old ? null : c.latest;
        return (
        <Card key={c.id} className="space-y-2.5 p-5">
          <TileHead icon="vision" hue="amber" title={c.name}>
            <span className="chip">{c.source}</span>
          </TileHead>
          <div className="relative overflow-hidden rounded-xl bg-ink">
            {/* stays mounted while hidden, so the next frame that loads brings the tile back */}
            <img
              src={withToken(`/api/cameras/${c.id}/frame.jpg?t=${tick}`)}
              alt={c.name}
              className={`aspect-video w-full object-cover ${dead[c.id] ? "invisible" : ""}`}
              onError={() => setDead((d) => ({ ...d, [c.id]: true }))}
              onLoad={() => setDead((d) => (d[c.id] ? { ...d, [c.id]: false } : d))}
            />
            {dead[c.id] && <p className="absolute inset-0 grid place-items-center text-xs text-warn">No picture</p>}
            {read && !dead[c.id] && (
              <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/85 to-transparent p-2 text-xs">
                <div className={SEVERITY[read.severity] ?? ""}>
                  {read.should_alert ? <span className="chip chip-warn mr-2 py-0.5">Alert</span> : null}
                  {read.summary}
                </div>
                <div className="mt-1 flex flex-wrap gap-1">
                  {read.objects.map((o, i) => (
                    <span key={i} className="rounded-md bg-black/60 px-1.5 py-0.5">
                      {o.label} {Math.round(o.confidence * 100)}% · {o.location}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </div>
          {c.analysed_at ? <p className="text-[11px] text-faint">Read {timeAgo(c.analysed_at)}</p> : null}
          {c.error && <p className="text-[11px] text-warn">The last read failed.</p>}
          <div className="flex gap-2">
            <button className="btn" disabled={act.busy} onClick={() => void act.run(() => post(`/api/cameras/${c.id}/analyze`, { question: question || undefined }).then(() => cams.reload()))}>
              Look now
            </button>
            {basil.state?.hardware === "simulator" && (
              <label className="btn cursor-pointer">
                Upload image
                <input
                  type="file"
                  accept="image/*"
                  className="hidden"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) void act.run(() => api(`/api/cameras/${c.id}/upload`, { method: "POST", body: file }).then(() => cams.reload()));
                  }}
                />
              </label>
            )}
          </div>
          {read?.answer && <p className="text-sm">{read.answer}</p>}
        </Card>
        );
      })}
      {!!seen.data?.events?.length && (
        <Card className="p-5 sm:col-span-2">
          <TileHead icon="vision" hue="amber" title="Last 24 hours">
            {seen.data.simulated && <span className="chip chip-warn">Simulated</span>}
          </TileHead>
          <ul className="mt-2.5 space-y-2">
            {seen.data.events.map((e) => (
              <li key={`${e.ts}-${e.camera}`} className="flex items-center gap-3 text-sm">
                {e.thumb ? (
                  <img src={withToken(`/api/cameras/thumbs/${e.thumb}`)} alt="" className="h-12 w-20 shrink-0 rounded-lg object-cover" />
                ) : (
                  <span className="h-12 w-20 shrink-0 rounded-lg bg-ink" />
                )}
                <span>{e.text}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Card className="p-5 sm:col-span-2">
        <TileHead icon="spark" hue="sky" title="Ask the cameras" />
        <input aria-label="Question about the camera" className="input mt-2.5" value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="Is there a package on the porch?" />
        {act.error && <p className="mt-2 text-[11px] text-bad">{act.error}</p>}
        {!basil.state?.brain_available && <p className="mt-2 text-[11px] text-warn">Reads need an Anthropic key; frames still update.</p>}
      </Card>
    </div>
  );
}
