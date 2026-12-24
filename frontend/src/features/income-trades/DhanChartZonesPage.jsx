import React, { useEffect, useMemo, useState } from "react";
import LoadingIndicator from "../../components/LoadingIndicator.jsx";
import WorkspaceLayout, { Breadcrumb } from "../../components/WorkspaceLayout.jsx";
import {
  getLatestDhanChartZones,
  getPublicLatestDhanChartZones,
} from "../../lib/api.js";
import { useCloudSync } from "../../lib/firebaseSync.jsx";
import useAlerts from "../alerts/useAlerts.js";
import useWatchlist from "../watchlist/useWatchlist.js";
import { selectChartZoneRows } from "./chartZoneView.js";

const CHART_SCAN_COMMAND = String.raw`Set-Location 'C:\Users\LENOVO\Downloads\shivam\stock-master'
& '..\stock_master_env_1.0.0\Scripts\python.exe' -m backend.jobs.dhan_chart_scan_service --login`;

const ZONE_FILTERS = [
  ["demand", "Stocks with demand zones"],
  ["all", "All listed stocks"],
  ["none", "Stocks without demand zones"],
];
const SIGNAL_FILTERS = [
  ["all", "Any demand status"],
  ["active", "In or near demand"],
  ["inside", "In demand zone"],
  ["near", "Near demand zone"],
  ["no-demand", "No demand zone"],
];
const SORT_OPTIONS = [
  ["symbol", "Symbol A–Z"],
  ["price-desc", "Price: high to low"],
  ["price-asc", "Price: low to high"],
  ["demand-gap", "Nearest demand zone"],
];

function formatPrice(value) {
  const price = Number(value);
  return Number.isFinite(price)
    ? `₹${price.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
    : "—";
}

function formatZones(zones) {
  if (!Array.isArray(zones) || !zones.length) return "—";
  return zones
    .map((zone) => `${zone.timeframe ? `${zone.timeframe}: ` : ""}${formatPrice(zone.low)} – ${formatPrice(zone.high)}`)
    .join(", ");
}

function formatGap(value) {
  const gap = value == null ? NaN : Number(value);
  return Number.isFinite(gap) ? `${gap.toFixed(2)}%` : "—";
}

function formatTimestamp(value) {
  if (!value) return "";
  const timestamp = new Date(value);
  return Number.isNaN(timestamp.getTime())
    ? ""
    : timestamp.toLocaleString("en-IN", { timeZone: "Asia/Kolkata" });
}

export default function DhanChartZonesPage({ navigate }) {
  const watchlist = useWatchlist();
  const alerts = useAlerts([], false);
  const { configured } = useCloudSync();
  const getChartZones = configured
    ? getLatestDhanChartZones
    : getPublicLatestDhanChartZones;
  const [snapshot, setSnapshot] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState("demand");
  const [signalFilter, setSignalFilter] = useState("all");
  const [sort, setSort] = useState("symbol");

  useEffect(() => {
    let active = true;
    let controller;

    async function initialize() {
      try {
        const latest = await getChartZones();
        if (active) {
          setSnapshot(latest);
          setError("");
        }
      } catch (requestError) {
        if (active) setError(requestError.message || "Unable to load chart scans.");
      } finally {
        if (active) setLoading(false);
      }
    }

    initialize();
    const timer = window.setInterval(() => {
      if (!active) return;
      controller?.abort();
      controller = new AbortController();
      getChartZones(controller.signal)
        .then((latest) => {
          if (active) {
            setSnapshot(latest);
            setError("");
          }
        })
        .catch((requestError) => {
          if (active && requestError.name !== "CanceledError") {
            setError(requestError.message || "Unable to refresh chart-scan status.");
          }
        });
    }, 15000);

    return () => {
      active = false;
      window.clearInterval(timer);
      controller?.abort();
    };
  }, [getChartZones]);

  const results = snapshot?.results || [];
  const visibleRows = useMemo(() => {
    return selectChartZoneRows(results, {
      query: search,
      zone: filter,
      signal: signalFilter,
      sort,
    });
  }, [results, search, filter, signalFilter, sort]);

  const statusLabel = snapshot?.status === "running"
    ? "CAPTURING CHARTS"
    : snapshot?.status === "partial"
      ? "PARTIAL RESULTS"
    : snapshot?.status === "complete"
      ? "LATEST SCAN READY"
      : snapshot?.status === "failed"
        ? "SCAN FAILED"
        : "SAVED RESULTS ONLY";

  return (
    <WorkspaceLayout
      view="trade-setups"
      navigate={navigate}
      watchlistCount={watchlist.symbols.length}
      alertCount={alerts.rules.length}
      remoteStockSearch
    >
      <header className="topbar">
        <Breadcrumb navigate={navigate} current="Listed stock chart zones" />
        <div className="top-actions">
          <div className="market-status">
            <i
              style={{
                background: snapshot?.status === "failed"
                  ? "var(--red)"
                  : ["running", "partial"].includes(snapshot?.status)
                    ? "var(--amber)"
                    : "var(--green)",
              }}
            />
            <span>{statusLabel}</span>
          </div>
        </div>
      </header>

      <div className="mtf-page">
        <header className="mtf-hero">
          <div>
            <div className="eyebrow"><span className="eyebrow-line" />MONGODB · NSE</div>
            <h1>Listed Stocks <span>Demand &amp; Supply</span></h1>
            <p>This page reads the latest MongoDB scan. Start the Dhan chart service from a terminal to refresh it.</p>
          </div>
        </header>

        {error && <div className="mtf-error" role="alert">{error}</div>}
        {snapshot?.status === "failed" && (
          <div className="mtf-error" role="alert">
            {snapshot.error || "The latest chart scan failed."} Previous scan results are not kept.
          </div>
        )}
        {snapshot?.status === "partial" && (
          <div className="mtf-error" role="status">
            Showing {snapshot.scanned} successful results; {snapshot.failed} image(s) could not be analyzed.
            {snapshot.error && ` ${snapshot.error}`}
          </div>
        )}

        <section className="mtf-scanner-section" aria-labelledby="dhan-scan-title">
          <div className="mtf-section-heading mtf-scanner-heading">
            <div>
              <span className="mtf-kicker">LATEST SESSION ONLY</span>
              <h2 id="dhan-scan-title">
                Scraped stocks <span className="results-count">{visibleRows.length}</span>
              </h2>
              <p>
                {snapshot?.status === "running"
                  ? "A scan is running in a terminal. Saved results will appear here when it finishes."
                  : ["complete", "partial"].includes(snapshot?.status)
                    ? `${snapshot.scanned} stocks${snapshot.failed ? ` · ${snapshot.failed} failed` : ""} · Updated ${formatTimestamp(snapshot.completed_at)} IST`
                    : snapshot?.status === "failed"
                      ? "No results are available for the current market session."
                      : "No saved chart scan is available for the current market session."}
              </p>
            </div>
            <span className={`mtf-data-source ${["complete", "partial"].includes(snapshot?.status) ? "is-live" : "is-sample"}`}>
              {snapshot?.status === "running" ? "RUNNING" : snapshot?.status?.toUpperCase() || "WAITING"}
            </span>
          </div>

          <div className="dhan-scan-controls">
            <label>
              <span>Search stock</span>
              <input
                type="search"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="e.g. HDFCBANK"
              />
            </label>
            <label>
              <span>Demand zones</span>
              <select value={filter} onChange={(event) => setFilter(event.target.value)}>
                {ZONE_FILTERS.map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </label>
            <label>
              <span>Signal</span>
              <select value={signalFilter} onChange={(event) => setSignalFilter(event.target.value)}>
                {SIGNAL_FILTERS.map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </label>
            <label>
              <span>Sort by</span>
              <select value={sort} onChange={(event) => setSort(event.target.value)}>
                {SORT_OPTIONS.map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </label>
          </div>

          {loading && (
            <div className="mtf-loading">
              <LoadingIndicator label="Loading the latest MongoDB scan…" />
            </div>
          )}
          {!loading && visibleRows.length > 0 && (
            <div className="dhan-card-grid">
              {visibleRows.map((row) => (
                <article className="dhan-zone-card" key={row.symbol}>
                  <header className="dhan-zone-card-header">
                    <div>
                      <h3>{row.symbol}</h3>
                      {row.name && <span>{row.name}</span>}
                    </div>
                    {row.dhan_chart_url && (
                      <a
                        className="dhan-card-chart-link"
                        href={row.dhan_chart_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        aria-label={`Open ${row.symbol} Dhan chart`}
                      >
                        Open chart ↗
                      </a>
                    )}
                  </header>

                  <div className="dhan-card-price">
                    <span>Current price</span>
                    <strong>{formatPrice(row.price)}</strong>
                  </div>

                  <div className="dhan-card-zones">
                    <section className="dhan-card-zone demand">
                      <div className="dhan-card-zone-heading">
                        <strong>Demand zones</strong>
                        <span className={`mtf-status ${["IN DEMAND", "NEAR DEMAND"].includes(row.demand_status) ? "signal" : "watch"}`}>
                          {row.demand_status || "—"}
                        </span>
                      </div>
                      <p>{formatZones(row.demand_zones)}</p>
                      {row.demand_status === "IN DEMAND" && (
                        <p className="dhan-card-zone-timeframes">
                          {row.inside_demand_timeframes?.length
                            ? `Current price is inside ${row.inside_demand_timeframes.join(", ")} demand zone${row.inside_demand_timeframes.length === 1 ? "" : "s"}.`
                            : "Current price is inside a demand zone."}
                        </p>
                      )}
                    </section>
                    <section className="dhan-card-zone supply">
                      <div className="dhan-card-zone-heading">
                        <strong>Supply zones</strong>
                        <span className={`mtf-status ${["IN SUPPLY", "NEAR SUPPLY"].includes(row.supply_status) ? "signal" : "watch"}`}>
                          {row.supply_status || "—"}
                        </span>
                      </div>
                      <p>{formatZones(row.supply_zones)}</p>
                    </section>
                  </div>

                  <footer className="dhan-card-footer">
                    <span>Distance to nearest demand zone</span>
                    <strong>{formatGap(row.gap_percent)}</strong>
                  </footer>
                </article>
              ))}
            </div>
          )}
          {!loading && visibleRows.length === 0 && (
            <div className="mtf-empty" role="status">
              {["complete", "partial"].includes(snapshot?.status) ? (
                "No stocks match your current search and filters."
              ) : snapshot?.status === "running" ? (
                "Waiting for the terminal scan to finish."
              ) : snapshot ? (
                <div>
                  <p>No MongoDB scan is available. Start the service from the project root:</p>
                  <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{CHART_SCAN_COMMAND}</pre>
                  <p>Complete Dhan sign-in if prompted. The service saves each completed scan to MongoDB; this page reads that saved report.</p>
                </div>
              ) : (
                "Saved results could not be loaded. Check the backend connection and try again."
              )}
            </div>
          )}
        </section>

        <footer className="mtf-page-footer">
          <strong>Chart zones are estimated from screenshot colors and OCR; verify them against the source charts.</strong>
          <span>For educational purposes only. This scanner is not a buy or sell recommendation.</span>
        </footer>
      </div>
    </WorkspaceLayout>
  );
}
