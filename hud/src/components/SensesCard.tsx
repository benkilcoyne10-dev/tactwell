import { useState } from "react";
import { del, post } from "../api";
import { when } from "../automations";
import { dryLine, keptLine, undoneLine, waiting, type Offer, type SensesPage } from "../senses";
import { Card, TileHead } from "./Tile";
import { toast } from "./Toasts";
import { useData } from "./useData";

/** One habit: the sentence with its count, a dot for each of its last days, and what the rule would have done. */
function Found({ offer, children }: { offer: Offer; children: React.ReactNode }) {
  return (
    <div>
      <p className="text-[17px] font-medium leading-snug">{offer.says}</p>
      {offer.marks.length > 0 && (
        <div className="mt-3 flex gap-1.5" role="img" aria-label={`${offer.marks.filter(([, hit]) => hit).length} of the last ${offer.marks.length} days`}>
          {offer.marks.map(([day, hit]) => (
            <span key={day} title={`${day}: ${hit ? "yes" : "no"}`} className={`h-2 w-2 rounded-full ${hit ? "bg-glow" : "bg-white/15"}`} />
          ))}
        </div>
      )}
      <details className="mt-3 text-[12.5px] text-dim">
        <summary className="cursor-pointer">{dryLine(offer.dry)}</summary>
        {offer.dry.rows.length > 0 && (
          <ul className="mt-2 space-y-1 text-faint">
            {offer.dry.rows.map((r) => <li key={r.at}><span className="num">{when(r.at)}</span> {r.why}</li>)}
          </ul>
        )}
        {offer.dry.note && <p className="mt-2 text-faint">{offer.dry.note}</p>}
      </details>
      <div className="mt-4 flex flex-wrap items-center gap-2">{children}</div>
    </div>
  );
}

/** Noticed (SENSES.md): one habit of the home at a time, with its count and a dry run, and a button that takes it over.
 *  In the demo house it opens on a sample home's 60 made-up days. */
export default function SensesCard({ version }: { version: number }) {
  const { data, reload } = useData<SensesPage>("/api/senses", version, 60000);
  const [busy, setBusy] = useState("");
  const [why, setWhy] = useState("");
  const [sure, setSure] = useState(false);
  if (!data) return null;
  const run = async (what: string, fn: () => Promise<unknown>) => {
    setBusy(what); setWhy("");
    try { await fn(); await reload(); } catch (e) { setWhy(e instanceof Error ? e.message : "That didn't work"); } finally { setBusy(""); }
  };
  const answer = (choice: "yes" | "no" | "mine") => run("answer", async () => {
    await post("/api/senses/answer", { answer: choice });
    toast(choice === "yes" ? "Taken over. If you keep putting it back, it offers to change it."
      : choice === "mine" ? "That light stays yours. It won't offer it again." : "It won't bring that up again.", { tone: "done" });
  });
  const settle = (id: string, choice: string) => run(id, () => post("/api/senses/settle", { id, choice }));
  return (
    <Card className="relative overflow-hidden p-5 xl:col-span-2">
      <TileHead icon="home" hue="amber" title="Noticed">
        {data.demo && <span className="chip">Sample home</span>}
      </TileHead>
      <div className="mt-4 space-y-5">
        {data.offer && (
          <Found offer={data.offer}>
            <button className="btn-primary text-[13px]" disabled={!!busy} onClick={() => void answer("yes")}>Take it over</button>
            <button className="btn text-[13px]" disabled={!!busy} onClick={() => void answer("mine")}>Keep it as mine</button>
            <button className="btn-ghost text-[13px]" disabled={!!busy} onClick={() => void answer("no")}>No</button>
          </Found>
        )}
        {data.undone.map((u) => (
          <div key={u.id}>
            <p className="text-[14px]">{u.text}</p>
            <p className="mt-1 text-[12.5px] text-dim">{undoneLine(u)}</p>
            <div className="mt-3 flex flex-wrap gap-2">
              {u.adjust && <button className="btn-primary text-[13px]" disabled={!!busy} onClick={() => void settle(u.id, "adjust")}>{u.adjust}</button>}
              <button className="btn text-[13px]" disabled={!!busy} onClick={() => void settle(u.id, "stop")}>Stop it</button>
              <button className="btn-ghost text-[13px]" disabled={!!busy} onClick={() => void settle(u.id, "leave")}>Leave it</button>
            </div>
          </div>
        ))}
        {data.demo && <Sample version={version} />}
        {data.on && !data.demo && waiting(data) && <p className="text-[14px] text-dim">{waiting(data)}</p>}
        {data.rules.length > 0 && (
          <ul className="space-y-1.5 text-[12.5px]">
            {data.rules.map((r) => (
              <li key={r.id} className="flex items-baseline gap-2">
                <span className="min-w-0 flex-1 text-dim">{r.text}</span>
                <span className="shrink-0 text-faint">{r.on ? "On" : "Off"}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
      {why && <p className="mt-3 text-[12.5px] text-warn" role="alert">{why}</p>}
      <div className="mt-5 border-t border-white/[0.06] pt-4">
        {!data.on && <p className="text-[13px]">Turn this on and it looks for habits in how the home is used, then offers to take over one at a time.</p>}
        <p className="mt-1 text-[12px] text-faint">{data.on ? keptLine(data) : data.keeps}</p>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button className="btn text-[13px]" disabled={!!busy} onClick={() => void run("switch", () => post(`/api/senses/${data.on ? "off" : "on"}`))}>
            {data.on ? "Turn off" : "Turn on"}
          </button>
          {data.events > 0 && (
            <button className="btn-ghost text-[13px]" disabled={!!busy} onBlur={() => setSure(false)}
              onClick={() => { if (!sure) { setSure(true); return; } setSure(false); void run("wipe", () => del("/api/senses/events")); }}>
              {sure ? "Delete for good" : "Delete what it kept"}
            </button>
          )}
        </div>
      </div>
    </Card>
  );
}

/** The demo house: the same code over 60 made-up days. "Show me" plays the light in the simulated house only. */
function Sample({ version }: { version: number }) {
  const { data, reload } = useData<{ offers: Offer[] }>("/api/senses/sample", version, 0);
  const [n, setN] = useState(0);
  const [busy, setBusy] = useState(false);
  const [why, setWhy] = useState("");
  const offer = data?.offers[n % (data.offers.length || 1)];
  if (!offer) return <p className="text-[14px] text-dim">Reading 60 made-up days.</p>;
  const take = async () => {
    setBusy(true); setWhy("");
    try { await post("/api/senses/sample/take", { n: n % data.offers.length }); await reload(); }
    catch (e) { setWhy(e instanceof Error ? e.message : "That didn't work"); } finally { setBusy(false); }
  };
  return (
    <div>
      <p className="mb-2 text-[12.5px] text-faint">From 60 made-up days in this demo house. Nothing here is real.</p>
      <Found offer={offer}>
        <button className={`${offer.taken ? "btn" : "btn-primary"} text-[13px]`} disabled={busy} onClick={() => void take()}>
          {offer.taken ? "Show me again" : "Take it over"}
        </button>
        {data.offers.length > 1 && <button className="btn-ghost text-[13px]" onClick={() => setN(n + 1)}>Show another</button>}
      </Found>
      {why && <p className="mt-3 text-[12.5px] text-warn" role="alert">{why}</p>}
    </div>
  );
}
