import { useEffect, useState } from "react";
import { api } from "../api";
import { isPersonal, spokenCard } from "../spokenCard";
import { STATION, type Msg } from "../useBasil";
import AnswerCards from "./AnswerCards";

/** Beside the wall's caption while he speaks. Loaded on its own so the first screen stays small. */
export default function SpokenCard({ last, now, simulated }: { last: Msg | undefined; now: number; simulated: boolean }) {
  const personal = isPersonal(spokenCard(true, last, now, true)[0]?.card);
  // the reply this yes belongs to: a new reply asks again, so an old yes never carries over
  const [aloneFor, setAloneFor] = useState<number>();
  const ts = last?.ts;
  useEffect(() => {
    if (!personal) return;
    let live = true;
    api<{ alone: boolean }>(`/api/station/alone?room=${encodeURIComponent(STATION || "living_room")}`)
      .then((r) => live && setAloneFor(r.alone === true ? ts : undefined), () => live && setAloneFor(undefined));
    return () => { live = false; };
  }, [personal, ts]);
  const card = spokenCard(true, last, now, aloneFor !== undefined && aloneFor === ts);
  if (card.length === 0) return null;
  return <div className="shrink-0 text-left"><AnswerCards actions={card} simulated={simulated} /></div>;
}
