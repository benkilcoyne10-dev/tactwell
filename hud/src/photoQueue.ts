// Photos taken or shared while the home PC can't be reached. Words wait in outbox.ts; pictures are too big for
// localStorage, so they wait in this phone's own cache and go, oldest first, when the link is back. Each keeps its id,
// so the PC never takes one twice.

export type QueuedPhoto = { id: string; text: string; images: string[] };
const BOX = "tactwell-photos";
export const MAX_PHOTOS = 20;

/** False when it could not be kept (the phone is full, or this many wait already): the caller keeps the picture. */
export async function keepPhoto(p: QueuedPhoto): Promise<boolean> {
  try {
    const box = await caches.open(BOX);
    if ((await box.keys()).length >= MAX_PHOTOS) return false;
    await box.put(`/photo/${p.id}`, new Response(JSON.stringify(p)));
    return true;
  } catch { return false; }
}

/** The PC answered and will never take this one (too big, not a picture): sending it again can't help. A wrong key
 *  (401), a slow link (408) and "too many" (429) can pass, and so can no answer at all. */
export const refusedForGood = (e: unknown): boolean => {
  const s = (e as { status?: number } | null)?.status ?? 0;
  return s >= 400 && s < 500 && s !== 401 && s !== 408 && s !== 429;
};

let sending = false;
/** Hand each waiting photo to `send` and forget the ones that arrived. Stops at the first that didn't, unless the
 *  PC refused it for good: that one is set aside and told to `refused`, so it can't block the ones after it. */
export async function flushPhotos(send: (p: QueuedPhoto) => Promise<unknown>, refused?: (p: QueuedPhoto, why: string) => void): Promise<number> {
  if (sending || typeof caches === "undefined") return 0;
  sending = true;
  let sent = 0;
  try {
    const box = await caches.open(BOX);
    for (const key of await box.keys()) {
      const p = (await (await box.match(key))?.json()) as QueuedPhoto | undefined;
      let no = false;
      if (p) await send(p).catch((e: unknown) => {
        if (!refusedForGood(e)) throw e;
        no = true;
        refused?.(p, e instanceof Error ? e.message : "");
      });
      await box.delete(key);
      if (!no) sent++;
    }
  } catch { /* still out of reach: the rest wait for the next time */ }
  finally { sending = false; }
  return sent;
}
