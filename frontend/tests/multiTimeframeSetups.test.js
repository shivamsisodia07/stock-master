import assert from "node:assert/strict";
import test from "node:test";
import { rankMultiTimeframeSetups } from "../src/features/stocks/multiTimeframeSetups.js";

function zone(type, proximal, distal, id) {
  return { type, proximal, distal, id, score: 6, pattern: "DBR", freshness: "fresh" };
}

function stockFixture() {
  return {
    price: 100,
    quarterly_demand: zone("demand", 90, 88, "q-demand"),
    quarterly_supply: zone("supply", 120, 122, "q-supply"),
    monthly_demand: zone("demand", 96, 94, "m-demand"),
    monthly_supply: zone("supply", 116, 118, "m-supply"),
    weekly_demand: zone("demand", 92, 90, "w-demand"),
    weekly_supply: zone("supply", 112, 114, "w-supply"),
    demand: zone("demand", 98, 96, "d-demand"),
    supply: zone("supply", 108, 110, "d-supply"),
    trends: {
      monthly: { trend: "UPTREND" },
      weekly: { trend: "UPTREND" },
      daily: { trend: "UPTREND" },
    },
  };
}

test("ranks aligned location/trend/execution setups by entry distance then location overlap", () => {
  const charts = {
    "60m": {
      trends: { "60m": { trend: "UPTREND" } },
      zones_by_timeframe: {
        weekly: [zone("demand", 99, 98, "weekly-execution")],
        daily: [zone("demand", 99, 98, "daily-execution")],
        "60m": [zone("demand", 99, 98, "hourly-execution")],
      },
    },
    "15m": {
      zones_by_timeframe: { "15m": [zone("demand", 99, 98, "15m-execution")] },
    },
  };

  const ranked = rankMultiTimeframeSetups(stockFixture(), charts);

  assert.deepEqual(ranked.map((setup) => setup.code), ["DIT", "MIT", "WIT", "QIT"]);
  assert.equal(ranked[0].candidates[0].executionZone.id, "15m-execution");
  assert.equal(ranked[0].candidates[0].locationDistancePct, 0);
  assert.ok(ranked[0].candidates[0].rewardRisk > 0);
});

test("excludes setups when the intermediate SMA 7 trend opposes the location zone", () => {
  const stock = stockFixture();
  stock.trends.daily = { trend: "DOWNTREND" };
  const charts = {
    "60m": {
      trends: { "60m": { trend: "DOWNTREND" } },
      zones_by_timeframe: {
        weekly: [zone("demand", 99, 98, "weekly-execution")],
        daily: [zone("demand", 99, 98, "daily-execution")],
        "60m": [zone("demand", 99, 98, "hourly-execution")],
      },
    },
    "15m": {
      zones_by_timeframe: { "15m": [zone("demand", 99, 98, "15m-execution")] },
    },
  };

  const ranked = rankMultiTimeframeSetups(stock, charts);

  assert.equal(ranked.find((setup) => setup.code === "WIT").candidates.length, 0);
  assert.equal(ranked.find((setup) => setup.code === "DIT").candidates.length, 0);
});

test("builds short setups from supply zones when the SMA 7 trend is down", () => {
  const stock = stockFixture();
  stock.trends = {
    monthly: { trend: "DOWNTREND" },
    weekly: { trend: "DOWNTREND" },
    daily: { trend: "DOWNTREND" },
  };
  stock.quarterly_supply = zone("supply", 110, 112, "q-supply");
  stock.monthly_supply = zone("supply", 108, 110, "m-supply");
  stock.weekly_supply = zone("supply", 106, 108, "w-supply");
  stock.supply = zone("supply", 104, 106, "d-supply");
  const charts = {
    "60m": {
      trends: { "60m": { trend: "DOWNTREND" } },
      zones_by_timeframe: {
        weekly: [zone("supply", 105, 107, "weekly-supply")],
        daily: [zone("supply", 103, 105, "daily-supply")],
        "60m": [zone("supply", 102, 104, "hourly-supply")],
      },
    },
    "15m": {
      zones_by_timeframe: { "15m": [zone("supply", 101, 103, "15m-supply")] },
    },
  };

  const ranked = rankMultiTimeframeSetups(stock, charts);
  const dailySetup = ranked.find((setup) => setup.code === "DIT").candidates[0];

  assert.equal(dailySetup.direction, "SHORT");
  assert.equal(dailySetup.entry, 101);
  assert.equal(dailySetup.stop, 103);
  assert.ok(dailySetup.target < dailySetup.entry);
});
