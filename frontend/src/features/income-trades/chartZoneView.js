function isInZone(status) {
  return status === "IN DEMAND";
}

function isNearZone(status) {
  return status === "NEAR DEMAND";
}

function numberOrNull(value) {
  if (value == null || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

export function selectChartZoneRows(
  rows,
  { query = "", zone = "all", signal = "all", sort = "symbol" } = {},
) {
  const normalizedQuery = query.trim().toLowerCase();
  const filteredRows = rows.filter((row) => {
    const matchesSearch = !normalizedQuery
      || row.symbol?.toLowerCase().includes(normalizedQuery)
      || row.name?.toLowerCase().includes(normalizedQuery);
    const hasDemandZone = Boolean(row.demand_zones?.length);
    const matchesZone = zone === "all"
      || (zone === "demand" && hasDemandZone)
      || (zone === "none" && !hasDemandZone);
    const status = row.demand_status;
    const matchesSignal = signal === "all"
      || (signal === "active" && (isInZone(status) || isNearZone(status)))
      || (signal === "inside" && isInZone(status))
      || (signal === "near" && isNearZone(status))
      || (signal === "no-demand" && status === "NO DEMAND ZONE");
    return matchesSearch && matchesZone && matchesSignal;
  });

  const symbolOrder = (left, right) => left.symbol.localeCompare(right.symbol);
  return filteredRows.sort((left, right) => {
    if (sort === "price-desc" || sort === "price-asc") {
      const leftPrice = numberOrNull(left.price);
      const rightPrice = numberOrNull(right.price);
      if (leftPrice == null) return rightPrice == null ? symbolOrder(left, right) : 1;
      if (rightPrice == null) return -1;
      const difference = sort === "price-desc"
        ? rightPrice - leftPrice
        : leftPrice - rightPrice;
      return difference || symbolOrder(left, right);
    }
    if (sort === "demand-gap") {
      const leftGap = numberOrNull(left.gap_percent);
      const rightGap = numberOrNull(right.gap_percent);
      if (leftGap == null) return rightGap == null ? symbolOrder(left, right) : 1;
      if (rightGap == null) return -1;
      return leftGap - rightGap || symbolOrder(left, right);
    }
    return symbolOrder(left, right);
  });
}
