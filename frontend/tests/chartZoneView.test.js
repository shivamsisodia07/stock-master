import assert from "node:assert/strict";
import test from "node:test";
import { selectChartZoneRows } from "../src/features/income-trades/chartZoneView.js";

const rows = [
  {
    symbol: "MOTHERSON",
    name: "Samvardhana Motherson",
    price: 120,
    gap_percent: 2,
    demand_zones: [{ low: 100, high: 105 }],
    supply_zones: [],
    demand_status: "NEAR DEMAND",
    supply_status: "NO SUPPLY ZONE",
  },
  {
    symbol: "SBIN",
    price: 800,
    gap_percent: 0.5,
    demand_zones: [{ low: 750, high: 760 }],
    supply_zones: [{ low: 810, high: 820 }],
    demand_status: "FAR",
    supply_status: "IN SUPPLY",
  },
  {
    symbol: "BEL",
    price: 300,
    gap_percent: null,
    demand_zones: [],
    supply_zones: [],
    demand_status: "NO DEMAND ZONE",
    supply_status: "NO SUPPLY ZONE",
  },
];

test("filters chart rows by search, zone type, and signal", () => {
  const selected = selectChartZoneRows(rows, {
    query: "moth",
    zone: "demand",
    signal: "near",
  });

  assert.deepEqual(selected.map((row) => row.symbol), ["MOTHERSON"]);
});

test("filters stocks with no demand zone", () => {
  const selected = selectChartZoneRows(rows, { signal: "no-demand" });

  assert.deepEqual(selected.map((row) => row.symbol), ["BEL"]);
});

test("sorts by price or demand distance and places missing values last", () => {
  assert.deepEqual(
    selectChartZoneRows(rows, { sort: "price-desc" }).map((row) => row.symbol),
    ["SBIN", "BEL", "MOTHERSON"],
  );
  assert.deepEqual(
    selectChartZoneRows(rows, { sort: "demand-gap" }).map((row) => row.symbol),
    ["SBIN", "MOTHERSON", "BEL"],
  );
});
