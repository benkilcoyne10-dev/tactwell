// Write .br and .gz copies of the built JS, CSS and SVG next to them in dist/assets. Basil's server (aiohttp's
// FileResponse) sends the compressed copy to any browser that accepts it, so the phone downloads about a third of
// the bytes. A copy is redone whenever it's older than its file: names are content hashes, but a build can keep a
// name while its bytes change (a config-only change, or the CSS slimmer), and a stale .br is what phones would get.
// Old builds' files aren't rewritten, so they're skipped. Run by `npm run build`.
import { existsSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { brotliCompressSync, constants, gzipSync } from "node:zlib";

const dir = join(import.meta.dirname, "..", "dist", "assets");
let made = 0;
let raw = 0;
let sent = 0;
/** A compressed copy is missing or older than the file it was made from. */
const stale = (copy, file) => !existsSync(copy) || statSync(copy).mtimeMs < statSync(file).mtimeMs;
if (existsSync(dir)) {
  for (const name of readdirSync(dir)) {
    if (!/\.(js|css|svg)$/.test(name)) continue;
    const file = join(dir, name);
    const body = readFileSync(file);
    if (body.length < 1024) continue; // a tiny file isn't worth the decompression
    if (stale(`${file}.br`, file)) {
      const br = brotliCompressSync(body, {
        params: { [constants.BROTLI_PARAM_QUALITY]: 11, [constants.BROTLI_PARAM_SIZE_HINT]: body.length },
      });
      writeFileSync(`${file}.br`, br);
      made += 1;
      raw += body.length;
      sent += br.length;
    }
    if (stale(`${file}.gz`, file)) writeFileSync(`${file}.gz`, gzipSync(body, { level: 9 }));
  }
}
console.log(made
  ? `precompressed ${made} files: ${(raw / 1000).toFixed(0)} KB -> ${(sent / 1000).toFixed(0)} KB on the wire (brotli)`
  : "precompressed: nothing new");
