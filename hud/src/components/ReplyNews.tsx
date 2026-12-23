import { useState } from "react";
import { NAME } from "../brand";
import type { Msg } from "../useBasil";

/** What a screen reader hears when Basil answers: the whole reply, once, when it's finished. The chat bubble
 * stays outside any live region, or it'd be read word by word as it streams. Replies from before this screen
 * opened (the history that loads in) stay quiet. */
export default function ReplyNews({ messages }: { messages: Msg[] }) {
  const [since] = useState(() => Date.now() / 1000);
  const last = [...messages].reverse().find((m) => m.role === "basil" && !m.streaming && m.text);
  return (
    <div className="sr-only" aria-live="polite">
      {last && last.ts >= since && <p key={last.ts}>{NAME}: {last.text}</p>}
    </div>
  );
}
