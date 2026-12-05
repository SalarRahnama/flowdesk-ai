import assert from "node:assert/strict";
import { test } from "node:test";
import { bodyBytes, money } from "../src/lib/support-format.ts";

test("formats USD with two decimal digits", () => assert.equal(money("4123", "USD", 2), "USD 41.23"));
test("formats JPY with no decimal digits", () => assert.equal(money("3200", "JPY", 0), "JPY 3,200"));
test("formats KWD with three decimal digits", () => assert.equal(money("8", "KWD", 3), "KWD 0.008"));
test("preserves order totals beyond the JavaScript safe integer range", () => {
  assert.equal(money("9007199254740993", "USD", 2), "USD 90,071,992,547,409.93");
});
test("counts UTF-8 bytes and JSON overhead at the intake boundary", () => {
  const body = { email: "customer@example.com", subject: "Help", message: "" };
  const base = bodyBytes(body);
  const message = "é".repeat(Math.floor((4096 - base) / 2)) + "a".repeat((4096 - base) % 2);
  assert.equal(bodyBytes({ ...body, message }), 4096);
  assert.equal(bodyBytes({ ...body, message: message + "é" }), 4098);
  assert.equal(bodyBytes({ ...body, message: message + '"' }), 4098);
});
