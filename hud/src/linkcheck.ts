// A socket can stay "open" after the link under it has died (a phone that slept, a network switch). A ping
// finds out: the server reads in order, so its pong also proves everything written before that ping arrived.

export const PING_EVERY_MS = 30_000;
export const PONG_WAIT_MS = 6_000;

export function linkCheck(write: (data: string) => void, onDead: () => void, onArrived: (ids: string[]) => void,
  waitMs = PONG_WAIT_MS) {
  const pings: string[][] = []; // per unanswered ping, the message ids it confirms
  let deadline: ReturnType<typeof setTimeout> | undefined;
  const stop = () => { clearTimeout(deadline); deadline = undefined; };
  return {
    /** Call right after writing the messages `ids` (or with none, just to check the link). */
    ping(ids: string[] = []) {
      pings.push(ids);
      write(JSON.stringify({ type: "ping" }));
      deadline ??= setTimeout(onDead, waitMs); // a later ping never pushes an earlier one's deadline back
    },
    /** Every incoming message shows the link is alive; only a pong confirms messages. */
    heard(type: string) {
      stop();
      if (type === "pong") {
        const ids = pings.shift();
        if (ids?.length) onArrived(ids);
      }
      if (pings.length) deadline = setTimeout(onDead, waitMs);
    },
    stop,
  };
}

/** Why a live house can't be read, from the server's note (basil/hal/offline.py), without the part written for
 *  Basil's model. null for a house that isn't set up yet. */
export function houseDownWhy(note: string | undefined): string | null {
  const why = note?.match(/^The house can't be reached: (.*?)\. There are no live readings/s)?.[1];
  return why ? `${why[0].toUpperCase()}${why.slice(1)}.` : null;
}
