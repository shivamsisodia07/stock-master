import assert from "node:assert/strict";
import test from "node:test";
import { isNseMarketActive, millisecondsUntilNextNseOpen } from "../src/lib/marketHours.js";

test("NSE polling window is limited to weekday market hours", () => {
  const mondayOpen = Date.UTC(2026, 11, 7, 3, 45);
  const mondayAfterClose = Date.UTC(2026, 11, 7, 10, 1);
  const sundayOpenTime = Date.UTC(2026, 11, 6, 3, 45);

  assert.equal(isNseMarketActive(mondayOpen), true);
  assert.equal(isNseMarketActive(mondayAfterClose), false);
  assert.equal(isNseMarketActive(sundayOpenTime), false);
});

test("closed-market polling waits until the next weekday open", () => {
  const fridayAfterClose = Date.UTC(2026, 11, 4, 10, 1);
  const mondayOpen = Date.UTC(2026, 11, 7, 3, 45);

  assert.equal(millisecondsUntilNextNseOpen(fridayAfterClose), mondayOpen - fridayAfterClose);
});
