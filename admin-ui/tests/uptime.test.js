import assert from "node:assert/strict";
import { test } from "node:test";
import { duration, uptimeWindow } from "../src/lib/uptime.ts";

const now = Date.parse("2026-12-31T16:30:00Z");
const ago = seconds => new Date(now - seconds * 1000).toISOString();
const run = (age, uptime_s, restart_count) => ({
  reported_at: ago(age), uptime_s, restart_count, reset_reason: "Power on",
});

test("the last report bounds uptime and an unseen restart has no timestamp or cause", () => {
  const data = uptimeWindow({
    as_of: ago(0), runs: [run(600, 104387, 2), run(60, 400, 5)], outages: [],
  }, 1);
  assert.equal(data.visible.length, 2);
  assert.equal(data.events.length, 1);
  assert.equal(data.latest.at, now - 460000);
  assert.equal(data.latest.until, now - 60000);
  assert.equal(data.latest.missed, 2);
  assert.equal(data.latest.reason, "Power on");
  assert.equal(duration(104387), "1d 4h 59m 47s");
});

test("a heartbeat outage crossing the selected boundary is clipped only in the total", () => {
  const data = uptimeWindow({
    as_of: ago(0), runs: [run(70, 8000, null)],
    outages: [
      { offline_at: ago(7000), recovered_at: ago(6200) },
      { offline_at: ago(3900), recovered_at: ago(3500) },
      { offline_at: ago(45), recovered_at: null },
    ],
  }, 1 / 24);
  assert.equal(data.offlineMs, 145000);
  assert.equal(data.events.length, 2);
  assert.equal(data.events[0].ongoing, true);
  assert.equal(data.events[1].at, now - 3900000);
  assert.equal(data.visible.length, 1);
});

test("empty, stale and reset counters never introduce invented restarts", () => {
  const empty = { as_of: ago(0), runs: [], outages: [] };
  assert.equal(uptimeWindow(empty, 1).latest, undefined);
  const runs = [run(93000, 800, 14), run(91000, 1700, 0), run(90000, 12, null)];
  assert.equal(uptimeWindow({ ...empty, runs }, 1).visible.length, 0);
  assert.deepEqual(uptimeWindow({ ...empty, runs }, 7).visible.map(r => r.missed), [0, 0, 0]);
});
