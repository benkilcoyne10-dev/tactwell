// Scores the front page chat: node page/chat-check/score.mjs [questions.txt | blind.txt]
// Each line of the file is "question | expected topic[,also fine]". "none" means the chat must say it isn't sure.
import { readFileSync } from "node:fs";
const here = new URL("./", import.meta.url), file = process.argv[2] || "questions.txt", w = {}, bad = [];
new Function("window", readFileSync(new URL("../chat.js", here), "utf8"))(w);
const { topics, jobs, match } = w.chat;
let right = 0, wrong = 0, real = 0, none = 0, admitted = 0, offers = 0;
for (const l of readFileSync(new URL(file, here), "utf8").split(/\r?\n/).filter((l) => l.includes("|"))) {
  const [q, want] = l.split("|").map((s) => s.trim()), m = match(q), got = m.sure ? m.id : "none", good = want.split(",").includes(got);
  if (want === "none") { none++; admitted += good; } else { real++; right += good; }
  if (good) continue;
  if (got !== "none") wrong++;
  bad.push(`${q}: want ${want}, got ${got} (${(m.score || 1).toFixed(2)}; near ${m.close})`);
}
// every example the page offers leads somewhere, and a topic's own button leads to that topic
for (const [id, t] of Object.entries(topics)) {
  const own = match(t[0]); offers += 1 + t[4].length;
  if (!own.sure || own.id !== id) bad.push(`button "${t[0]}" goes to ${own.id}, not ${id}`);
  if (t[4].length < 3 || t[4].length > 4) bad.push(`${id} offers ${t[4].length} examples`);
  for (const e of t[4]) { const m = match(e); if (!m.sure || m.id === id) bad.push(`${id}: example "${e}" goes to ${m.sure ? m.id : "nothing"}`); }
}
for (const [id, e] of Object.entries(jobs)) { offers++; if (match(e).id !== id) bad.push(`example "${e}" goes to ${match(e).id}, not ${id}`); }
console.log(`${file}: ${right} of ${real} questions right, ${admitted} of ${none} off-topic ones admitted, ${wrong} confidently wrong; ${offers} offered examples followed`);
if (bad.length) console.log(bad.join("\n"));
process.exit(bad.length ? 1 : 0);
