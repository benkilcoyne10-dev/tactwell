import { NAME } from "../brand";
import { useEffect, useRef, useState } from "react";
import { api, post } from "../api";
import { shortDay } from "../replay";
import { frameSize, type ScanResult } from "../scan";
import Icon from "./Icon";

/** Scan with the tablet: the back camera, one big Scan button; Basil reads the page once, files it and says what it
 *  is, the labeled total and due date, with "Add to key dates" only when a due date was printed. */
export default function ScanPanel() {
  const video = useRef<HTMLVideoElement>(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<ScanResult | null>(null);

  useEffect(() => {
    let stream: MediaStream | undefined, gone = false;
    navigator.mediaDevices?.getUserMedia({ video: { facingMode: "environment", width: 1920 } })
      .then((s) => { stream = s; if (gone) s.getTracks().forEach((t) => t.stop()); else if (video.current) video.current.srcObject = s; })
      .catch(() => setMsg(`No camera here: allow it for ${NAME}.`));
    return () => { gone = true; stream?.getTracks().forEach((t) => t.stop()); };
  }, []);

  const run = (f: () => Promise<void>) => { setBusy(true); setMsg(""); f().catch((e: Error) => setMsg(e.message)).finally(() => setBusy(false)); };
  const scan = () => run(async () => {
    const v = video.current!, { w, h } = frameSize(v.videoWidth, v.videoHeight), c = document.createElement("canvas");
    c.width = w; c.height = h;
    c.getContext("2d")!.drawImage(v, 0, 0, w, h);
    const body = await new Promise<Blob | null>((ok) => c.toBlob(ok, "image/jpeg", 0.9));
    setRes(null);
    setRes(await api<ScanResult>("/api/scans", { method: "POST", body }));
  });
  const addDue = () => run(async () => {
    await post(`/api/scans/${res!.name}/keydate`);
    setRes({ ...res!, keydate: true });
  });

  const addDate = (date: string) => run(async () => {
    await post(`/api/scans/${res!.name}/keydate`, { date });
    setRes({ ...res!, proposals: res!.proposals!.map((p) => (p.date === date ? { ...p, added: true } : p)) });
  });

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-5">
      <video ref={video} autoPlay playsInline muted className="aspect-[4/3] w-full rounded-3xl bg-black object-cover" />
      <button className="btn-primary h-16 text-[20px]" onClick={scan} disabled={busy}>
        <Icon name="vision" size={22} /> {busy ? "Reading…" : "Scan"}
      </button>
      {msg && <p className="text-[17px] text-warn">{msg}</p>}
      {res && (
        <section className="deck-card p-6" aria-live="polite">
          <p className="deck-display text-[24px] leading-snug">{res.summary}</p>
          {res.due && !res.proposals?.length && (
            <button className="btn mt-4 h-14 px-6 text-[17px]" onClick={addDue} disabled={busy || res.keydate}>
              <Icon name="calendar" size={18} /> {res.keydate ? "On your key dates" : "Add to key dates"}
            </button>
          )}
          {res.proposals?.map((p) => (
            <div key={p.date} className="mt-4 flex items-center gap-4 border-t border-edge pt-4">
              <div className="min-w-0 flex-1">
                <div className="text-[19px] text-text">{shortDay(p.date)}{p.mission && <span className="text-faint"> · {p.mission}</span>}</div>
                <q className="text-[15px] text-dim">{p.line}</q>
              </div>
              <button className="btn h-14 shrink-0 px-6 text-[17px]" onClick={() => addDate(p.date)} disabled={busy || p.added}>
                <Icon name="calendar" size={18} /> {p.added ? "Added" : "Add"}
              </button>
            </div>
          ))}
        </section>
      )}
    </div>
  );
}
