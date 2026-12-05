import assert from "node:assert/strict";
import test from "node:test";
import { matchesMaxPrice } from "../src/features/scanner/zones.js";

test("maximum-price filter includes its boundary and leaves higher prices out", () => {
  const stock = { price: 250 };

  assert.equal(matchesMaxPrice(stock, "250"), true);
  assert.equal(matchesMaxPrice(stock, "249"), false);
  assert.equal(matchesMaxPrice(stock, ""), true);
});

test("maximum-price filter rejects invalid limits and invalid stock prices", () => {
  assert.equal(matchesMaxPrice({ price: 250 }, "not-a-price"), false);
  assert.equal(matchesMaxPrice({ price: Number.NaN }, ""), false);
});
