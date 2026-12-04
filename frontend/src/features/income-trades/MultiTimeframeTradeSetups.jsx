import React, { useEffect, useMemo, useRef, useState } from "react";
import LoadingIndicator from "../../components/LoadingIndicator.jsx";
import WorkspaceLayout, { Breadcrumb } from "../../components/WorkspaceLayout.jsx";
import { getLatestIncomeTradeScan, getStockChart } from "../../lib/api.js";
import PriceChart from "../chart/PriceChart.jsx";
import useMarketData from "../scanner/useMarketData.js";
import useWatchlist from "../watchlist/useWatchlist.js";
import useAlerts from "../alerts/useAlerts.js";

const SETUP_ORDER = ["HIT", "DIT", "WIT", "MIT", "QIT", "YIT"];
const SETUPS = {
  HIT: { name: "Hourly Intraday Trade", location: "4H", trend: "1H", execution: "15m", chartTimeframe: "15m", zoneTimeframe: "4h", holding: "Minutes to 1 day", maxStop: 1.5, risk: "0.25–0.5%", riskValue: 0.375, speed: "FAST" },
  DIT: { name: "Daily Intraday Trade", location: "Daily", trend: "4H", execution: "1H", chartTimeframe: "60m", zoneTimeframe: "daily", holding: "1–3 days", maxStop: 2.5, risk: "0.5%", riskValue: 0.5, speed: "FAST" },
  WIT: { name: "Weekly Intraday Trade", location: "Weekly", trend: "Daily", execution: "1H", chartTimeframe: "60m", zoneTimeframe: "weekly", holding: "1–7 days", maxStop: 4, risk: "0.5–1%", riskValue: 0.75, speed: "MODERATE" },
  MIT: { name: "Monthly Intraday Trade", location: "Monthly", trend: "Weekly", execution: "Daily", chartTimeframe: "daily", zoneTimeframe: "monthly", holding: "1–6 weeks", maxStop: 10, risk: "1%", riskValue: 1, speed: "MODERATE" },
  QIT: { name: "Quarterly Intraday Trade", location: "Quarterly", trend: "Monthly", execution: "Weekly", chartTimeframe: "weekly", zoneTimeframe: "quarterly", holding: "2–6 months", maxStop: 15, risk: "1%", riskValue: 1, speed: "SLOW" },
  YIT: { name: "Yearly Intraday Trade", location: "Yearly", trend: "Quarterly", execution: "Monthly", chartTimeframe: "monthly", zoneTimeframe: "yearly", holding: "1–3+ years", maxStop: 25, risk: "0.5–1%", riskValue: 0.75, speed: "SLOW" },
};

const MOCK_ROWS = [
  { symbol: "RELIANCE", status: "SIGNAL", close: 1012, zone_low: 950, zone_high: 965, stop: 945, target: 1146, risk_pct: 6.6, new: true, triggered: true, ema_support: true, stop_within_limit: true, supply_clear: true, supply_low: 1180, supply_high: 1210 },
  { symbol: "TCS", status: "WATCH", close: 3842, zone_low: 3710, zone_high: 3765, stop: 3688, target: 4148, risk_pct: 4.0, new: false, triggered: false, ema_support: true, stop_within_limit: true, supply_clear: true, supply_low: 4200, supply_high: 4270 },
  { symbol: "INFY", status: "SIGNAL", close: 1498, zone_low: 1410, zone_high: 1432, stop: 1396, target: 1702, risk_pct: 6.8, new: false, triggered: true, ema_support: true, stop_within_limit: true, supply_clear: true, supply_low: 1760, supply_high: 1810 },
  { symbol: "ICICIBANK", status: "WATCH", close: 1264, zone_low: 1198, zone_high: 1212, stop: 1186, target: 1420, risk_pct: 6.2, new: true, triggered: false, ema_support: true, stop_within_limit: true, supply_clear: false, supply_low: 1375, supply_high: 1410 },
  { symbol: "HDFCBANK", status: "SIGNAL", close: 1726, zone_low: 1634, zone_high: 1655, stop: 1618, target: 1942, risk_pct: 6.3, new: false, triggered: true, ema_support: true, stop_within_limit: true, supply_clear: true, supply_low: 2010, supply_high: 2070 },
  { symbol: "LT", status: "WATCH", close: 3580, zone_low: 3415, zone_high: 3462, stop: 3388, target: 3964, risk_pct: 5.4, new: false, triggered: true, ema_support: true, stop_within_limit: true, supply_clear: false, supply_low: 3900, supply_high: 3975 },
];

const EMPTY_ZONES = {};
const REQUIRED_EMAS = ["ema9", "ema20", "ema50"];
const SORTABLE_COLUMNS = [
  ["symbol", "Symbol"],
  ["status", "Status"],
  ["close", "Close"],
  ["zone_low", "Zone low"],
  ["stop", "Stop"],
  ["target", "Target"],
  ["risk_pct", "Risk %"],
];

function formatPrice(value) {
  if (value == null || value === "") return "—";
  return Number.isFinite(Number(value))
    ? `₹${Number(value).toLocaleString("en-IN", { maximumFractionDigits: 2 })}`
    : "—";
}

function formatTimestamp(value) {
  if (!value) return "";
  const timestamp = new Date(value);
  return Number.isNaN(timestamp.getTime()) ? "" : timestamp.toLocaleString();
}

function numericValue(value) {
  if (value == null || value === "") return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function normalizeRows(rows, setup) {
  return rows.map((row) => {
    const risk = numericValue(row.risk_pct);
    const stopWithinLimit = row.stop_within_limit !== false
      && risk != null
      && risk <= setup.maxStop;
    const rawStatus = String(row.status || "WATCH").toUpperCase();
    return {
      ...row,
      symbol: String(row.symbol || "").toUpperCase(),
      status: rawStatus === "SIGNAL" && !stopWithinLimit ? "WATCH" : rawStatus,
      zone_low: numericValue(row.zone_low ?? row.location),
      zone_high: numericValue(row.zone_high ?? row.zone_low ?? row.location),
      close: numericValue(row.close),
      stop: numericValue(row.stop),
      target: numericValue(row.target),
      risk_pct: risk,
      new: row.new === true,
      triggered: row.triggered ?? String(row.status).toUpperCase() === "SIGNAL",
      ema_support: row.ema_support === true,
      stop_within_limit: stopWithinLimit,
      supply_clear: row.supply_clear !== false,
    };
  }).filter((row) => row.symbol && row.close != null);
}

function mockCandles(row, timeframe) {
  const now = Date.now();
  const basePrice = Number(row?.close) || 1000;
  return Array.from({ length: 48 }, (_, index) => {
    const drift = 0.94 + index * 0.00125 + Math.sin(index * 1.31) * 0.004;
    const close = index === 47 ? basePrice : basePrice * drift;
    const open = index === 0 ? close * 0.997 : basePrice * (0.94 + (index - 1) * 0.00125 + Math.sin((index - 1) * 1.31) * 0.004);
    const spread = basePrice * (0.002 + (index % 4) * 0.0004);
    const time = ["15m", "60m"].includes(timeframe)
      ? Math.floor((now - (47 - index) * (timeframe === "15m" ? 15 : 60) * 60 * 1000) / 1000)
      : new Date(now - (47 - index) * 24 * 60 * 60 * 1000).toISOString().slice(0, 10);
    return {
      date: time,
      open,
      high: Math.max(open, close) + spread,
      low: Math.min(open, close) - spread,
      close,
      volume: 100000 + index * 1250,
    };
  });
}

function sortedValue(value) {
  if (value == null || value === "") return Number.NEGATIVE_INFINITY;
  if (typeof value === "number") return value;
  return String(value).toLocaleLowerCase();
}

function ChecklistItem({ label, detail, complete }) {
  return (
    <li className={complete ? "is-complete" : "is-pending"}>
      <span className="mtf-check-icon" aria-hidden="true">{complete ? "✓" : "○"}</span>
      <span><strong>{label}</strong><small>{detail}</small></span>
      <span className="mtf-check-state">{complete ? "MET" : "CHECK"}</span>
    </li>
  );
}

export default function MultiTimeframeTradeSetups({ navigate }) {
  const market = useMarketData();
  const watchlist = useWatchlist();
  const alerts = useAlerts(market.stocks, !market.loading && !market.error);
  const [mode, setMode] = useState("MIT");
  const [snapshot, setSnapshot] = useState(null);
  const [source, setSource] = useState("loading");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refreshVersion, setRefreshVersion] = useState(0);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [sort, setSort] = useState({ key: "status", direction: "asc" });
  const [selectedSymbol, setSelectedSymbol] = useState("");
  const [chartData, setChartData] = useState(null);
  const [chartLoading, setChartLoading] = useState(false);
  const [chartMessage, setChartMessage] = useState("");
  const [chartFullscreen, setChartFullscreen] = useState(false);
  const [chartTimeframe, setChartTimeframe] = useState(SETUPS.MIT.chartTimeframe);
  const [capital, setCapital] = useState("100000");
  const [riskPercent, setRiskPercent] = useState(String(SETUPS.MIT.riskValue));
  const [entryPrice, setEntryPrice] = useState("");
  const [stopPrice, setStopPrice] = useState("");
  const setup = SETUPS[mode];
  const setupTabRefs = useRef([]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    setSource("loading");
    getLatestIncomeTradeScan(controller.signal)
      .then((payload) => {
        setSnapshot(payload);
        setSource("saved");
      })
      .catch((requestError) => {
        if (controller.signal.aborted) return;
        setSnapshot(null);
        setSource("sample");
        setError(`Saved scanner data unavailable: ${requestError.message || "request failed"}. Clearly labeled sample rows are shown instead.`);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [refreshVersion]);

  const result = snapshot?.setups?.find((item) => item.mode === mode) || null;
  const rows = useMemo(() => normalizeRows(
    source === "sample" ? MOCK_ROWS : result?.has_snapshot ? result.rows || [] : [],
    setup,
  ), [source, result, setup]);
  const selectedRow = rows.find((row) => row.symbol === selectedSymbol) || rows[0] || null;

  useEffect(() => {
    setChartLoading(false);
    if (!selectedRow) {
      setChartData(null);
      setChartMessage("");
      return undefined;
    }
    if (source !== "saved") {
      setChartData({ candles: mockCandles(selectedRow, chartTimeframe), zones_by_timeframe: {} });
      setChartMessage("Sample chart candles are illustrative, not live market data.");
      return undefined;
    }

    const controller = new AbortController();
    setChartData(null);
    setChartLoading(true);
    setChartMessage("");
    getStockChart(selectedRow.symbol, chartTimeframe, controller.signal)
      .then(setChartData)
      .catch((requestError) => {
        if (controller.signal.aborted) return;
        setChartData({ candles: mockCandles(selectedRow, chartTimeframe), zones_by_timeframe: {} });
        setChartMessage(`Chart data unavailable: ${requestError.message || "request failed"}. Sample chart candles are shown.`);
      })
      .finally(() => {
        if (!controller.signal.aborted) setChartLoading(false);
      });
    return () => controller.abort();
  }, [selectedRow?.symbol, chartTimeframe, source]);

  useEffect(() => {
    setSelectedSymbol(rows[0]?.symbol || "");
  }, [rows]);

  useEffect(() => {
    setRiskPercent(String(setup.riskValue));
    setChartTimeframe(setup.chartTimeframe);
  }, [mode, setup.chartTimeframe, setup.riskValue]);

  useEffect(() => {
    setEntryPrice(selectedRow?.close == null ? "" : String(selectedRow.close));
    setStopPrice(selectedRow?.stop == null ? "" : String(selectedRow.stop));
  }, [selectedRow?.symbol, selectedRow?.close, selectedRow?.stop]);

  const visibleRows = useMemo(() => {
    const query = search.trim().toLowerCase();
    const filtered = rows.filter((row) => (
      (!query || row.symbol.toLowerCase().includes(query))
      && (statusFilter === "ALL" || row.status === statusFilter)
    ));
    return filtered.sort((first, second) => {
      const firstValue = sortedValue(first[sort.key]);
      const secondValue = sortedValue(second[sort.key]);
      const order = firstValue < secondValue ? -1 : firstValue > secondValue ? 1 : 0;
      return sort.direction === "asc" ? order : -order;
    });
  }, [rows, search, statusFilter, sort]);

  const highlights = useMemo(() => {
    if (!selectedRow) return [];
    const locationZones = chartData?.zones_by_timeframe?.[setup.zoneTimeframe] || [];
    const supply = locationZones.find((zone) => zone.type === "supply");
    const demandZone = selectedRow.zone_low != null && selectedRow.zone_high != null
      ? { type: "demand", distal: selectedRow.zone_low, proximal: selectedRow.zone_high }
      : locationZones.find((zone) => zone.type === "demand");
    const supplyZone = selectedRow.supply_low != null && selectedRow.supply_high != null
      ? { type: "supply", proximal: selectedRow.supply_low, distal: selectedRow.supply_high }
      : supply;
    return [demandZone, supplyZone].filter(Boolean);
  }, [selectedRow, chartData, setup.zoneTimeframe]);

  const tradeLevels = useMemo(() => selectedRow ? [
    { label: "Entry", price: selectedRow.close, color: "#8ba8ff" },
    { label: "Stop", price: selectedRow.stop, color: "#fa7f87" },
    { label: "Target", price: selectedRow.target, color: "#57d6a0" },
  ].filter((level) => level.price != null) : [], [selectedRow]);

  const sizing = useMemo(() => {
    const accountValue = Math.max(0, numericValue(capital) || 0);
    const riskValue = Math.max(0, numericValue(riskPercent) || 0);
    const entry = numericValue(entryPrice);
    const stop = numericValue(stopPrice);
    const riskAmount = accountValue * riskValue / 100;
    const perShareRisk = entry != null && stop != null ? Math.abs(entry - stop) : 0;
    const quantity = perShareRisk > 0 ? Math.floor(riskAmount / perShareRisk) : 0;
    return { riskAmount, quantity, positionValue: quantity * (entry || 0) };
  }, [capital, riskPercent, entryPrice, stopPrice]);

  function changeSort(key) {
    setSort((current) => ({
      key,
      direction: current.key === key && current.direction === "asc" ? "desc" : "asc",
    }));
  }

  function handleSetupKeyDown(event, index) {
    let nextIndex = index;
    if (event.key === "ArrowRight") nextIndex = (index + 1) % SETUP_ORDER.length;
    else if (event.key === "ArrowLeft") nextIndex = (index - 1 + SETUP_ORDER.length) % SETUP_ORDER.length;
    else if (event.key === "Home") nextIndex = 0;
    else if (event.key === "End") nextIndex = SETUP_ORDER.length - 1;
    else return;
    event.preventDefault();
    const nextMode = SETUP_ORDER[nextIndex];
    setMode(nextMode);
    setupTabRefs.current[nextIndex]?.focus();
  }

  return (
    <WorkspaceLayout view="trade-setups" navigate={navigate} watchlistCount={watchlist.symbols.length} alertCount={alerts.rules.length} stocks={market.stocks}>
      <header className="topbar">
        <Breadcrumb navigate={navigate} current="Multi-Timeframe Trade Setups" />
        <div className="top-actions">
          <div className="market-status"><i style={{ background: loading ? "var(--amber)" : error ? "var(--red)" : source === "saved" ? "var(--green)" : "var(--amber)" }} /><span>{loading ? "LOADING SAVED SCAN" : source === "saved" ? "NIFTY 100 · SAVED SNAPSHOT" : source === "sample" ? "SAMPLE DATA" : "NO SAVED SCAN"}</span></div>
        </div>
      </header>

      <div className="mtf-page">
        <header className="mtf-hero">
          <div>
            <div className="eyebrow"><span className="eyebrow-line" />LOCATION · TREND · EXECUTION</div>
            <h1>Multi-Timeframe <span>Trade Setups</span></h1>
            <p>Location tells where, trend tells which direction, execution tells when.</p>
          </div>
          <div className="mtf-disclaimer" role="note">
            <strong>Educational use only</strong>
            <span>Market data and scanner output are informational, not a recommendation to buy or sell.</span>
          </div>
        </header>

        {error && <div className="mtf-error" role="alert">{error}</div>}

        <section className="mtf-selector-section" aria-label="Choose a setup">
          <div className="mtf-section-heading"><div><span className="mtf-kicker">SETUP SELECTOR</span><h2>Choose a timeframe stack</h2></div>                    <div className="mtf-speed" aria-label={`Setup speed: ${setup.speed.toLowerCase()}, fast to slow`}><span>FAST</span>{SETUP_ORDER.map((code) => <i className={mode === code ? "active" : ""} key={code} />)}<span>SLOW</span></div></div>
          <div className="mtf-tabs" role="tablist" aria-label="Trade setup">
            {SETUP_ORDER.map((code, index) => (
              <button
                type="button"
                role="tab"
                id={`setup-tab-${code}`}
                aria-controls="setup-overview"
                aria-selected={mode === code}
                tabIndex={mode === code ? 0 : -1}
                ref={(element) => { setupTabRefs.current[index] = element; }}
                key={code}
                className={mode === code ? "active" : ""}
                onClick={() => setMode(code)}
                onKeyDown={(event) => handleSetupKeyDown(event, index)}
              >
                <strong>{code}</strong><span>{SETUPS[code].location} location</span>
              </button>
            ))}
          </div>
        </section>

        <section className="mtf-overview-card" id="setup-overview" role="tabpanel" aria-labelledby={`setup-tab-${mode}`}>
          <div className="mtf-overview-title"><div><span className="mtf-kicker">{mode} · {setup.name}</span><h2>Three layers, one setup</h2></div><span className={`mtf-speed-tag speed-${setup.speed.toLowerCase()}`}>{setup.speed} SETUP</span></div>
          <div className="mtf-layer-flow">
            <div className="mtf-layer"><span>01 · LOCATION</span><strong>{setup.location}</strong><small>Supply and demand zones</small></div>
            <b aria-hidden="true">→</b>
            <div className="mtf-layer"><span>02 · TREND</span><strong>{setup.trend}</strong><small>EMA 20 vs EMA 50</small></div>
            <b aria-hidden="true">→</b>
            <div className="mtf-layer"><span>03 · EXECUTION</span><strong>{setup.execution}</strong><small>Close above EMA 9</small></div>
          </div>
          <div className="mtf-metrics">
            <div><span>HOLDING WINDOW</span><strong>{setup.holding}</strong></div>
            <div><span>MAX STOP DISTANCE</span><strong>{setup.maxStop}%</strong></div>
            <div><span>RISK PER TRADE · SETUP PROFILE</span><strong>{setup.risk}</strong></div>
          </div>
        </section>

        <section className="mtf-checklist-card">
          <div className="mtf-section-heading"><div><span className="mtf-kicker">ENTRY RULES</span><h2>Checklist for the selected setup</h2></div></div>
          <ul className="mtf-checklist">
            <ChecklistItem label="Demand zone touched" detail="Price or the latest candle low overlaps the selected location zone." complete={selectedRow ? selectedRow.zone_low != null : false} />
            <ChecklistItem label="Trend aligned" detail={`EMA 20 is above EMA 50 on the ${setup.trend} trend timeframe.`} complete={selectedRow?.ema_support === true} />
            <ChecklistItem label="Execution trigger fired" detail={`Execution candle closes above EMA 9 on ${setup.execution}.`} complete={selectedRow?.triggered === true} />
            <ChecklistItem label="Stop within setup limit" detail={`Stop distance does not exceed ${setup.maxStop}% of the entry reference.`} complete={selectedRow?.stop_within_limit === true} />
            <ChecklistItem label="Supply at least 2R away" detail="No detected supply-zone lower edge sits before the two-risk target." complete={selectedRow?.supply_clear === true} />
          </ul>
        </section>

        <section className="mtf-scanner-section" aria-labelledby="mtf-scanner-title">
          <div className="mtf-section-heading mtf-scanner-heading">
            <div><span className="mtf-kicker">NIFTY 100 SCANNER</span><h2 id="mtf-scanner-title">Setup candidates <span className="results-count">{visibleRows.length}</span></h2><p>{result?.has_snapshot ? `Scanned ${result.scanned} symbols${formatTimestamp(result.last_success_at || result.started_at) ? ` · Last successful scan ${formatTimestamp(result.last_success_at || result.started_at)}` : ""}` : source === "sample" ? "Showing clearly labeled sample rows." : "Waiting for the first successful saved scan."}</p></div>
            <button type="button" className="primary-button" disabled={loading} onClick={() => setRefreshVersion((value) => value + 1)}>{loading ? <LoadingIndicator compact label="Loading…" /> : "Refresh saved data ↻"}</button>
          </div>
          {result?.error && <div className="mtf-error" role="status">The latest {mode} scan failed: {result.error}{result.has_snapshot ? " The last successful saved rows are still shown." : ""}</div>}
          <div className="mtf-table-controls">
            <label><span>Search symbol</span><input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="e.g. RELIANCE" /></label>
            <label><span>Status</span><select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}><option value="ALL">All statuses</option><option value="SIGNAL">Signal</option><option value="WATCH">Watch</option></select></label>
            <span className={`mtf-data-source ${source === "saved" ? "is-live" : "is-sample"}`}>{source === "saved" ? "SAVED SNAPSHOT" : source === "sample" ? "SAMPLE DATA" : loading ? "LOADING" : "NO SNAPSHOT"}</span>
          </div>
          {loading && <div className="mtf-loading"><LoadingIndicator label="Loading the latest saved Nifty 100 scan…" /></div>}
          {!loading && visibleRows.length > 0 && (
            <div className="mtf-table-wrap">
              <table className="mtf-table">
                <thead><tr>{SORTABLE_COLUMNS.map(([key, label]) => (
                  <th key={key} aria-sort={sort.key === key ? (sort.direction === "asc" ? "ascending" : "descending") : "none"}>
                    <button type="button" onClick={() => changeSort(key)}>{label}<span aria-hidden="true">{sort.key === key ? (sort.direction === "asc" ? " ↑" : " ↓") : " ↕"}</span></button>
                  </th>
                ))}</tr></thead>
                <tbody>{visibleRows.map((row) => (
                  <tr
                    key={row.symbol}
                    className={selectedRow?.symbol === row.symbol ? "selected" : ""}
                    tabIndex={0}
                    aria-selected={selectedRow?.symbol === row.symbol}
                    onClick={() => setSelectedSymbol(row.symbol)}
                    onKeyDown={(event) => {
                      if (event.target !== event.currentTarget || !["Enter", " "].includes(event.key)) return;
                      event.preventDefault();
                      setSelectedSymbol(row.symbol);
                    }}
                  >
                    <td data-label="Symbol"><button type="button" className="mtf-symbol-button" aria-label={`Select ${row.symbol} for chart`} onClick={() => setSelectedSymbol(row.symbol)}>{row.symbol}{row.new && <span className="mtf-new-tag">NEW</span>}</button></td>
                    <td data-label="Status"><span className={`mtf-status ${row.status === "SIGNAL" ? "signal" : "watch"}`}>{row.status}</span></td>
                    <td data-label="Close">{formatPrice(row.close)}</td>
                    <td data-label="Zone low">{formatPrice(row.zone_low)}</td>
                    <td data-label="Stop">{formatPrice(row.stop)}</td>
                    <td data-label="Target">{formatPrice(row.target)}</td>
                    <td data-label="Risk %">{row.risk_pct == null ? "—" : `${row.risk_pct}%`}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          )}
          {!loading && visibleRows.length === 0 && <div className="mtf-empty" role="status">{result?.has_snapshot || source === "sample" ? "No rows match the current search and status filter." : `No saved ${mode} scan is available yet. The scheduled scan runs at 00:00 Asia/Kolkata.`}</div>}
        </section>

        <section className="mtf-chart-section">
          <div className="mtf-section-heading"><div><span className="mtf-kicker">PRICE CHART</span><h2>{selectedRow ? `${selectedRow.symbol} · ${setup.execution} execution` : "Select a scanner row"}</h2><p>Chart timeframe: {chartTimeframe}. Demand and supply zones, EMA 9/20/50, entry, stop, and target levels.</p></div></div>
          {chartMessage && <div className="mtf-chart-message" role="status">{chartMessage}</div>}
          {chartLoading && <div className="mtf-loading"><LoadingIndicator label="Loading chart data…" /></div>}
          {selectedRow && chartData?.candles?.length > 0 && !chartLoading && (
            <PriceChart
              key={`${selectedRow.symbol}-${chartTimeframe}`}
              candles={chartData.candles}
              zonesByTimeframe={EMPTY_ZONES}
              currentPrice={chartData.current_price || selectedRow.close}
              selectedTimeframe={chartTimeframe}
              symbol={`${selectedRow.symbol}-setup-${mode}`}
              requiredIndicators={REQUIRED_EMAS}
              highlightZones={highlights}
              tradeLevels={tradeLevels}
              fullScreen={chartFullscreen}
              onToggleFullScreen={() => setChartFullscreen((expanded) => !expanded)}
              onTimeframeChange={setChartTimeframe}
            />
          )}
          {selectedRow && chartData && !chartLoading && !chartData.candles?.length && <div className="mtf-chart-message" role="alert">No chart candles are available for this symbol and timeframe.</div>}
          <p className="mtf-chart-attribution">Chart powered by <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView Lightweight Charts</a>.</p>
        </section>

        <section className="mtf-calculator-section">
          <div className="mtf-section-heading"><div><span className="mtf-kicker">POSITION SIZE CALCULATOR</span><h2>Explore share quantity from inputs</h2><p>Illustrative arithmetic only. Confirm all values independently.</p></div></div>
          <div className="mtf-calculator-grid">
            <label><span>Capital (₹)</span><input inputMode="decimal" type="number" min="0" value={capital} onChange={(event) => setCapital(event.target.value)} /></label>
            <label><span>Risk % (editable setup profile)</span><input inputMode="decimal" type="number" min="0" step="0.05" value={riskPercent} onChange={(event) => setRiskPercent(event.target.value)} /></label>
            <label><span>Entry (₹)</span><input inputMode="decimal" type="number" min="0" step="0.05" value={entryPrice} onChange={(event) => setEntryPrice(event.target.value)} /></label>
            <label><span>Stop (₹)</span><input inputMode="decimal" type="number" min="0" step="0.05" value={stopPrice} onChange={(event) => setStopPrice(event.target.value)} /></label>
          </div>
          <div className="mtf-sizing-results" aria-live="polite">
            <div><span>QUANTITY</span><strong>{sizing.quantity.toLocaleString("en-IN")}</strong><small>whole shares</small></div>
            <div><span>POSITION VALUE</span><strong>{formatPrice(sizing.positionValue)}</strong></div>
            <div><span>RISK AMOUNT</span><strong>{formatPrice(sizing.riskAmount)}</strong></div>
          </div>
        </section>

        <div className="mtf-guide-grid">
          <section className="mtf-guide-card">
            <div className="mtf-section-heading"><div><span className="mtf-kicker">SUPPLY & DEMAND GUIDE</span><h2>Base and departure patterns</h2></div></div>
            <div className="mtf-pattern-grid">
              <div><strong>DBR</strong><span>Drop · Base · Rally</span></div>
              <div><strong>RBR</strong><span>Rally · Base · Rally</span></div>
              <div><strong>RBD</strong><span>Rally · Base · Drop</span></div>
              <div><strong>DBD</strong><span>Drop · Base · Drop</span></div>
            </div>
            <h3>Illustrative zone-quality rubric · /10</h3>
            <ul className="mtf-guide-list"><li>Departure strength · up to 2.5</li><li>Freshness · up to 2.5</li><li>Time spent at base · up to 2.5</li><li>Higher-timeframe alignment · up to 2.5</li></ul>
            <div className="mtf-lifecycle"><strong>Lifecycle</strong><span>Fresh</span><b>→</b><span>Tested</span><b>→</b><span>Invalidated / flipped</span></div>
          </section>

          <section className="mtf-guide-card">
            <div className="mtf-section-heading"><div><span className="mtf-kicker">TIMEFRAME STACKING</span><h2>Slow maps, fast refines</h2></div></div>
            <p>A slower timeframe’s supply and demand zones provide context for faster timeframe setups. Use the selected setup’s location layer as the map, then inspect trend and execution layers in sequence.</p>
            <div className="mtf-stacking-rule"><strong>When signals clash</strong><span>The slower timeframe remains the reference context.</span></div>
          </section>
        </div>

        <footer className="mtf-page-footer">
          <strong>Educational interface only · not a buy or sell recommendation.</strong>
          <span>Market data may be delayed or unavailable. Sample rows and candles are illustrative, never live.</span>
          <span>Charts by <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView Lightweight Charts</a>.</span>
        </footer>
      </div>
    </WorkspaceLayout>
  );
}
