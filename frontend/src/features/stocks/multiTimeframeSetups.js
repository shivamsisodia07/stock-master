const SETUPS = [
  { code: "QIT", location: "quarterly", trend: "monthly", execution: "weekly" },
  { code: "MIT", location: "monthly", trend: "weekly", execution: "daily" },
  { code: "WIT", location: "weekly", trend: "daily", execution: "60m" },
  { code: "DIT", location: "daily", trend: "60m", execution: "15m" },
];

const STANDARD_ZONE_FIELDS = {
  daily: { demand: "demand", supply: "supply" },
  weekly: { demand: "weekly_demand", supply: "weekly_supply" },
  monthly: { demand: "monthly_demand", supply: "monthly_supply" },
  quarterly: { demand: "quarterly_demand", supply: "quarterly_supply" },
};

function stockZones(stock, timeframe) {
  const fields = STANDARD_ZONE_FIELDS[timeframe];
  if (!fields) return [];
  return Object.entries(fields).flatMap(([type, field]) => {
    const zone = stock[field];
    return zone ? [{ ...zone, type: zone.type || type }] : [];
  });
}

function executionZones(stock, timeframe, charts) {
  if (timeframe === "60m" || timeframe === "15m") {
    return charts[timeframe]?.zones_by_timeframe?.[timeframe] || [];
  }
  const chartZones = charts["60m"]?.zones_by_timeframe?.[timeframe];
  return chartZones?.length ? chartZones : stockZones(stock, timeframe);
}

function zoneBounds(zone) {
  return {
    low: Math.min(zone.proximal, zone.distal),
    high: Math.max(zone.proximal, zone.distal),
  };
}

function distanceBetweenZonesPct(left, right, price) {
  const leftBounds = zoneBounds(left);
  const rightBounds = zoneBounds(right);
  const gap = Math.max(rightBounds.low - leftBounds.high, leftBounds.low - rightBounds.high, 0);
  return gap / Math.max(price, 0.01) * 100;
}

function compareSetups(left, right) {
  return left.entryDistancePct - right.entryDistancePct
    || left.locationDistancePct - right.locationDistancePct
    || Number(right.executionZone.score || 0) - Number(left.executionZone.score || 0);
}

function currentTrend(setup, stock, charts) {
  if (setup.trend === "60m") return charts["60m"]?.trends?.["60m"] || null;
  return stock.trends?.[setup.trend] || null;
}

function buildCandidates(setup, stock, charts, trend, locationZones) {
  if (!trend || !Number.isFinite(stock.price)) return [];

  const execution = executionZones(stock, setup.execution, charts);
  const candidates = [];
  for (const locationZone of locationZones) {
    const direction = locationZone.type === "demand" ? 1 : -1;
    const expectedTrend = direction === 1 ? "UPTREND" : "DOWNTREND";
    if (trend.trend !== expectedTrend) continue;

    for (const executionZone of execution) {
      if (executionZone.type !== locationZone.type) continue;
      const entry = Number(executionZone.proximal);
      const stop = Number(executionZone.distal);
      const risk = Math.abs(entry - stop);
      if (!Number.isFinite(entry) || !Number.isFinite(stop) || entry <= 0 || risk <= 0) continue;
      if ((direction === 1 && stop >= entry) || (direction === -1 && stop <= entry)) continue;

      const opposingZones = locationZones
        .filter((zone) => zone.type !== locationZone.type)
        .filter((zone) => (Number(zone.proximal) - entry) * direction > 0)
        .sort((left, right) => Math.abs(left.proximal - entry) - Math.abs(right.proximal - entry));
      const opposingTarget = Number(opposingZones[0]?.proximal);
      const target = Number.isFinite(opposingTarget) && opposingTarget > 0
        ? opposingTarget
        : entry + direction * risk * 2;
      const rewardRisk = ((target - entry) * direction) / risk;
      if (!Number.isFinite(rewardRisk) || rewardRisk <= 0) continue;

      candidates.push({
        setup,
        direction: direction === 1 ? "LONG" : "SHORT",
        locationZone,
        executionZone,
        trend,
        entry,
        stop,
        target,
        rewardRisk,
        entryDistancePct: Math.abs(stock.price - entry) / entry * 100,
        locationDistancePct: distanceBetweenZonesPct(executionZone, locationZone, stock.price),
      });
    }
  }
  return candidates.sort(compareSetups);
}

export function rankMultiTimeframeSetups(stock, charts = {}) {
  return SETUPS.map((setup, index) => {
    const locationZones = stockZones(stock, setup.location);
    const trend = currentTrend(setup, stock, charts);
    return {
      ...setup,
      index,
      trend,
      candidates: buildCandidates(setup, stock, charts, trend, locationZones).slice(0, 3),
    };
  }).sort((left, right) => {
    const bestLeft = left.candidates[0];
    const bestRight = right.candidates[0];
    if (!bestLeft && !bestRight) return left.index - right.index;
    if (!bestLeft) return 1;
    if (!bestRight) return -1;
    return compareSetups(bestLeft, bestRight);
  });
}
