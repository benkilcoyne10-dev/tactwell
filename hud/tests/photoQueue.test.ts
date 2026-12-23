import assert from "node:assert/strict";
import { test } from "node:test";
import { MAX_PHOTOS, flushPhotos, keepPhoto } from "../src/photoQueue.ts";

const box = new Map<string, Response>();
(globalThis as { caches?: unknown }).caches = { open: async () => ({
  keys: async () => [...box.keys()], put: async (k: string, r: Response) => void box.set(k, r),
  match: async (k: string) => box.get(k)?.clone(), delete: async (k: string) => box.delete(k),
}) };
const photo = (id: string) => ({ id, text: "the receipt", images: ["data:image/png;base64,AA=="] });

test("photos go oldest first when the PC is back, each once", async () => {
  assert.equal(await keepPhoto(photo("a")) && await keepPhoto(photo("b")), true);
  const got: string[] = [];
  // two reconnects at once still send each photo once
  const [n, second] = await Promise.all([flushPhotos(async (p) => { got.push(p.id); }), flushPhotos(async (p) => { got.push(p.id); })]);
  assert.deepEqual([got, n, second, box.size], [["a", "b"], 2, 0, 0]);
});

test("one that doesn't arrive stays, and so do those after it", async () => {
  for (const id of ["a", "b", "c"]) await keepPhoto(photo(id));
  const n = await flushPhotos(async (p) => { if (p.id === "b") throw new Error("gone again"); });
  assert.deepEqual([n, [...box.keys()]], [1, ["/photo/b", "/photo/c"]]);
  box.clear();
});

test("one the PC refuses for good is set aside and said, and the rest still go", async () => {
  for (const id of ["a", "b", "c"]) await keepPhoto(photo(id));
  const told: string[] = [];
  const no = (status: number) => Object.assign(new Error("too big"), { status });
  const n = await flushPhotos(async (p) => { if (p.id === "a") throw no(413); }, (p, why) => told.push(`${p.id} ${why}`));
  assert.deepEqual([n, told, box.size], [2, ["a too big"], 0]);
  for (const s of [401, 408, 429, 500, 0]) { // these can pass: it waits
    await keepPhoto(photo("w"));
    assert.equal(await flushPhotos(async () => { throw no(s); }), 0);
    assert.equal(box.size, 1);
    box.clear();
  }
});

test("a full box says so instead of dropping an old photo", async () => {
  for (let i = 0; i < MAX_PHOTOS; i++) await keepPhoto(photo(String(i)));
  assert.equal(await keepPhoto(photo("extra")), false);
});
