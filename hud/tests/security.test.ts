import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { securityView, type SecStatus } from "../src/security.ts";

const c = (id: string, status: string, fix = "") => ({ id, name: id, status, detail: `${id} detail`, key: `${id}:${status}`, ...(fix ? { fix } : {}) });

const BASE: SecStatus = {
  checked_at: "2026-11-28T03:30-06:00", summary: "2 findings", deps_checked_at: null,
  checks: [c("rdp", "warn", "Turn Remote Desktop off"), c("token", "bad", "Set a long token"), c("query_token", "info"), c("firewall", "ok"), c("sac", "ok")],
  findings: [c("rdp", "warn", "Turn Remote Desktop off"), c("token", "bad", "Set a long token")],
  new: [c("token", "bad")], resolved: [c("defender", "warn")],
};

test("findings worst first, new ones flagged, fixes kept", () => {
  const v = securityView(BASE, Date.parse("2026-11-28T10:00-06:00"));
  assert.deepEqual(v.findings.map((f) => [f.id, f.isNew]), [["token", true], ["rdp", false]]);
  assert.equal(v.findings[1].fix, "Turn Remote Desktop off");
  assert.equal(v.tone, "bad");
  assert.equal(v.clear, 2);
  assert.equal(v.notes.length, 1);
  assert.equal(v.resolved[0].id, "defender");
  assert.equal(v.stale, false);
});

test("a check that didn't run is not all clear", () => {
  const v = securityView({ ...BASE, checks: [c("firewall", "ok"), c("defender", "unknown")], findings: [], new: [] }, 0);
  assert.equal(v.tone, "unknown");
});

test("all clear and a missed night", () => {
  const v = securityView({ ...BASE, checks: [c("firewall", "ok")], findings: [], new: [], resolved: [] },
    Date.parse("2026-11-30T10:00-06:00"));
  assert.equal(v.tone, "ok");
  assert.equal(v.stale, true);
  const none = securityView({ ...BASE, checked_at: null, checks: [], findings: [], new: [], resolved: [] }, 0);
  assert.equal(none.ageH, null);
  assert.equal(none.stale, false);
});

test("the voice upload signs in by header, never in its address", () => {
  const src = readFileSync(new URL("../src/components/Console.tsx", import.meta.url), "utf8");
  assert.ok(src.includes("`/api/voice?") && !src.includes("withToken"));
});
