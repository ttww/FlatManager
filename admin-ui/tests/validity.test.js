import assert from "node:assert/strict";
import { test } from "node:test";
import { displayDateTime, parseDateTime, validityWindow } from "../src/lib/validity.ts";

test("typed and selected dates produce the same apartment time", () => {
  const local = "2028-02-29T09:05";
  assert.equal(parseDateTime(" 29.2.2028, 9:05 "), local);
  assert.equal(parseDateTime(displayDateTime(local)), local);
  assert.equal(parseDateTime(local), local);
  assert.equal(displayDateTime(local), "29.02.2028 09:05");
});

test("incomplete and impossible dates cannot roll over into another day", () => {
  for (const value of ["", "01.02.2027", "29.02.2027 10:00", "31.04.2027 09:30",
    "01.01.2027 24:00", "01.01.2027 23:60"]) {
    assert.equal(parseDateTime(value), "");
  }
});

test("validity is compared in chronological order across years", () => {
  const start = "31.12.2026 22:30";
  const end = "01.01.2027 00:00";
  assert.deepEqual(validityWindow({ valid_from: start, valid_until: end }), {
    valid_from: "2026-12-31T22:30", valid_until: "2027-01-01T00:00",
  });
  for (const until of [start, end]) {
    assert.throws(() => validityWindow({ valid_from: end, valid_until: until }), /later/);
  }
});
