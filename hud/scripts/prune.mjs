// Prune old HUD builds from dist/assets. Vite keeps every build's files (vite.config.ts: emptyOutDir false) so a tab
// still running an older build can load its lazy pages. Only recent builds matter for that, and with dozens of builds a
// night the folder grew by about 100 MB a day. Kept: every file the current build uses (followed from dist/index.html
// through the code that names them), the last KEEP_BUILDS builds, and anything from the last KEEP_HOURS hours, whichever
// keeps more. A build writes its files in one burst, so a quiet gap of more than BURST_GAP_S seconds between files
// marks the build before it. Everything else goes, with its .br and .gz copies. A tab left open past that reloads
// onto the current build (src/main.tsx, vite:preloadError). Run by `npm run build`;
// `node scripts/prune.mjs --dry-run [--builds N] [--hours N]` only reports.
import { existsSync, readdirSync, readFileSync, statSync, unlinkSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

export const KEEP_BUILDS = 10;
export const KEEP_HOURS = 12;
const BURST_GAP_S = 30;
const TEXT = /\.(js|mjs|css|html|svg|json)$/;
const SIDECAR = /\.(br|gz)$/;
const NAMED = /[\w.-]+\.(?:js|mjs|css|svg|png|jpe?g|webp|gif|ico|woff2?|ttf|otf|json|wasm)\b/g;

/** The oldest time (ms) still inside the newest `keepBuilds` builds, telling builds apart by the gaps between file
 *  writes. -Infinity when there are no more builds than that. */
export function buildCutoff(times, keepBuilds) {
  const secs = [...new Set(times.map((t) => Math.floor(t / 1000)))].sort((a, b) => b - a);
  let builds = 0;
  let last = Infinity;
  let cutoff = -Infinity;
  for (const s of secs) {
    if (last - s > BURST_GAP_S) builds += 1; // a quiet gap: an older build starts here
    if (builds > keepBuilds) return cutoff * 1000;
    cutoff = s;
    last = s;
  }
  return -Infinity;
}

/** What stays and what goes. `files`: the names in the assets folder (compressed copies included); `read(name)` is a
 *  text file's contents, `mtime(name)` its modified time in ms. `used` is the current build, followed from index.html. */
export function planPrune(files, indexHtml, read, mtime, now = Date.now(),
  { keepBuilds = KEEP_BUILDS, keepHours = KEEP_HOURS } = {}) {
  const base = files.filter((f) => !SIDECAR.test(f));
  const names = new Set(base);
  const used = new Set();
  const queue = [indexHtml];
  while (queue.length) {
    for (const hit of queue.pop().match(NAMED) ?? []) {
      if (!names.has(hit) || used.has(hit)) continue;
      used.add(hit);
      if (TEXT.test(hit)) queue.push(read(hit));
    }
  }
  // whichever keeps more: the last few builds, or everything from the last few hours
  const cutoff = Math.min(buildCutoff(base.map(mtime), keepBuilds), now - keepHours * 3_600_000);
  const keep = new Set(base.filter((f) => used.has(f) || mtime(f) >= cutoff));
  const drop = files.filter((f) => !keep.has(f.replace(SIDECAR, "")));
  return { keep: [...keep], drop, used: [...used] };
}

function main() {
  const dist = join(import.meta.dirname, "..", "dist");
  const dir = join(dist, "assets");
  const index = join(dist, "index.html");
  if (!existsSync(dir) || !existsSync(index)) {
    console.log("prune: no build yet");
    return;
  }
  const flag = (name, fallback) => {
    const at = process.argv.indexOf(name);
    return at > 0 ? Number(process.argv[at + 1]) : fallback;
  };
  const keepBuilds = flag("--builds", KEEP_BUILDS);
  const keepHours = flag("--hours", KEEP_HOURS);
  const dry = process.argv.includes("--dry-run");
  const files = readdirSync(dir).filter((f) => statSync(join(dir, f)).isFile());
  const beside = join(dist, "beside.html"); // the hotkey window's own page, built apart (vite.config.ts)
  const pages = readFileSync(index, "utf8") + (existsSync(beside) ? readFileSync(beside, "utf8") : "");
  const { keep, drop, used } = planPrune(files, pages,
    (n) => readFileSync(join(dir, n), "utf8"), (n) => statSync(join(dir, n)).mtimeMs, Date.now(), { keepBuilds, keepHours });
  if (!used.length) { // a build that names no files is broken: never prune against it
    console.log("prune: the current build names no files; nothing removed");
    return;
  }
  let bytes = 0;
  for (const f of drop) {
    const p = join(dir, f);
    bytes += statSync(p).size;
    if (!dry) unlinkSync(p);
  }
  console.log(`prune${dry ? " (dry run)" : ""}: kept ${keep.length} files (the current build's ${used.length}, the last ` +
    `${keepBuilds} builds or ${keepHours} h, whichever is more); ${dry ? "would remove" : "removed"} ${drop.length} files, ` +
    `${(bytes / 1e6).toFixed(1)} MB`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) main();
