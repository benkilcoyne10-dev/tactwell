import { useState } from "react";
import { post } from "../api";
import { Card, TileHead } from "./Tile";
import { toast } from "./Toasts";
import { useData } from "./useData";

type Choice = { id: string; label: string; action: string };
type Offer = { id: string; rule: string; explanation: string; choices: Choice[]; needs_yes?: boolean;
  acted?: boolean; dismissed?: boolean };
type Page = { rules: { id: string; on: boolean }[]; offers: Offer[]; needs_yes: boolean };

/** Today's cross-domain offers. Draws nothing while every rule is off or nothing is waiting.
 *  A tap is the user's yes: the server refuses anything that isn't an explicit yes. */
export default function ProactiveOffers({ version }: { version: number }) {
  const { data, reload } = useData<Page>("/api/proactive-rules", version, 60_000);
  const [busy, setBusy] = useState("");
  const offers = (data?.offers ?? []).filter((o) => !o.acted && !o.dismissed);
  if (!offers.length) return null;

  const accept = async (offer: Offer, choice: string) => {
    setBusy(offer.id + choice);
    try {
      await post("/api/proactive-rules/accept", { id: offer.id, choice, yes: true });
      toast("Done", { tone: "done" });
      reload();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't do that", { tone: "warn" });
    } finally {
      setBusy("");
    }
  };
  const dismiss = async (offer: Offer) => {
    setBusy(offer.id);
    try {
      await post("/api/proactive-rules/dismiss", { id: offer.id });
      reload();
    } catch (e) {
      toast(e instanceof Error ? e.message : "Couldn't dismiss that", { tone: "warn" });
    } finally {
      setBusy("");
    }
  };

  return (
    <Card className="p-4">
      <TileHead icon="spark" hue="basil" title="Offers" />
      <ul className="mt-2 space-y-3">
        {offers.map((offer) => (
          <li key={offer.id} className="space-y-2">
            <p className="text-sm leading-snug">{offer.explanation}</p>
            <div className="flex flex-wrap gap-1.5">
              {offer.choices.map((c) => (
                <button key={c.id} className="chip press" disabled={!!busy}
                  onClick={() => void accept(offer, c.id)}>{c.label}</button>
              ))}
              <button className="chip press text-faint" disabled={!!busy}
                onClick={() => void dismiss(offer)}>Not now</button>
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}
