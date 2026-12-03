import assert from "node:assert/strict";
import { test } from "node:test";
import { apiDate } from "../src/dates.js";

test("API timestamps without a timezone are interpreted as UTC", () => {
  assert.equal(apiDate("2026-01-15T10:00:00").toISOString(), "2026-01-15T10:00:00.000Z");
  assert.equal(apiDate("2026-01-15T10:00:00+02:00").toISOString(), "2026-01-15T08:00:00.000Z");
});
