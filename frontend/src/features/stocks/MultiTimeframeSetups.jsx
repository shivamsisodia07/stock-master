import React, { useEffect, useMemo, useState } from "react";
import LoadingIndicator from "../../components/LoadingIndicator.jsx";
import { getStockChart } from "../../lib/api.js";
import { money } from "../../lib/format.js";
import { rankMultiTimeframeSetups } from "./multiTimeframeSetups.js";

const INTRADAY_TIMEFRAMES = ["60m", "15m"];
const TIMEFRAME_LABELS = {
  daily: "Daily",
  weekly: "Weekly",
  monthly: "Monthly",
  quarterly: "Quarterly",
  "60m": "60-minute",
  "15m": "15-minute",
};

function distanceLabel(value) {
  return value < 0.01 ? "Overlaps location" : `${value.toFixed(2)}% from location`;
}

function SetupCandidate({ candidate }) {
  const locationLow = Math.min(candidate.locationZone.proximal, candidate.locationZone.distal);
  const locationHigh = Math.max(candidate.locationZone.proximal, candidate.locationZone.distal);

  return (
    <div className={`stock-trade-row ${candidate.direction === "LONG" ? "demand" : "supply"} multi-timeframe-trade-row`}>
      <div className="stock-trade-type">
        <strong>{candidate.direction} · {candidate.executionZone.pattern}</strong>
        <span>{candidate.executionZone.score}/7 · {candidate.executionZone.freshness || "zone"}</span>
      </div>
      <div className="multi-timeframe-trade-context">
        <span>{candidate.entryDistancePct.toFixed(2)}% from current price to entry</span>
        <span>{candidate.locationZone.type} location {money(locationLow)}–{money(locationHigh)}</span>
        <span>{distanceLabel(candidate.locationDistancePct)}</span>
      </div>
      <dl>
        <div><dt>Entry</dt><dd>{money(candidate.entry)}</dd></div>
        <div><dt>Stop</dt><dd>{money(candidate.stop)}</dd></div>
        <div><dt>Target</dt><dd>{money(candidate.target)}</dd></div>
        <div><dt>Reward / risk</dt><dd>{candidate.rewardRisk.toFixed(1)}R</dd></div>
      </dl>
    </div>
  );
}

export default function MultiTimeframeSetups({ stock }) {
  const [charts, setCharts] = useState({});
  const [errors, setErrors] = useState({});
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;
    setCharts({});
    setErrors({});
    setLoading(true);

    Promise.allSettled(
      INTRADAY_TIMEFRAMES.map((timeframe) => getStockChart(stock.symbol, timeframe, controller.signal)),
    ).then((results) => {
      if (!active) return;
      const nextCharts = {};
      const nextErrors = {};
      results.forEach((result, index) => {
        const timeframe = INTRADAY_TIMEFRAMES[index];
        if (result.status === "fulfilled") nextCharts[timeframe] = result.value;
        else if (!controller.signal.aborted) {
          nextErrors[timeframe] = result.reason?.message || `Unable to load ${TIMEFRAME_LABELS[timeframe]} data.`;
        }
      });
      setCharts(nextCharts);
      setErrors(nextErrors);
      setLoading(false);
    });

    return () => {
      active = false;
      controller.abort();
    };
  }, [stock.symbol]);

  const setups = useMemo(() => rankMultiTimeframeSetups(stock, charts), [stock, charts]);
  const candidateCount = setups.reduce((total, setup) => total + setup.candidates.length, 0);

  return (
    <section className="stock-trades-section multi-timeframe-setups">
      <div className="stock-section-heading">
        <div>
          <h2>Possible multi-timeframe setups</h2>
          <p>Location zone → intermediate 7-SMA trend → lower-timeframe execution. Sorted by entry distance, then execution-zone proximity to location.</p>
        </div>
        <span>{candidateCount} setups</span>
      </div>
      {loading && <div className="multi-timeframe-loading"><LoadingIndicator compact label="Loading intraday execution zones…" /></div>}
      {Object.entries(errors).map(([timeframe, message]) => (
        <div className="error-banner" role="alert" key={timeframe}>
          {TIMEFRAME_LABELS[timeframe]} data unavailable: {message}
        </div>
      ))}
      <div className="stock-trades-grid">
        {setups.map((setup) => (
          <article className="stock-timeframe-card multi-timeframe-setup-card" key={setup.code}>
            <div className="stock-timeframe-heading">
              <strong>{setup.code} · {TIMEFRAME_LABELS[setup.location]} location</strong>
            </div>
            <p className="multi-timeframe-setup-map">
              {TIMEFRAME_LABELS[setup.location]} → {TIMEFRAME_LABELS[setup.trend]} SMA 7 → {TIMEFRAME_LABELS[setup.execution]} execution
            </p>
            <div className="multi-timeframe-trend">
              <span>Intermediate trend</span>
              <strong>{setup.trend?.trend || "Unavailable"}</strong>
              {Number.isFinite(setup.trend?.sma7) && <small>SMA 7 {money(setup.trend.sma7)}</small>}
            </div>
            {setup.candidates.length
              ? setup.candidates.map((candidate) => <SetupCandidate key={`${candidate.locationZone.id}-${candidate.executionZone.id}`} candidate={candidate} />)
              : (
                <div className="empty-alerts multi-timeframe-empty">
                  {errors[setup.execution]
                    ? `${TIMEFRAME_LABELS[setup.execution]} execution data is unavailable.`
                    : `No same-direction ${TIMEFRAME_LABELS[setup.execution]} zone matches the location and 7-SMA trend.`}
                </div>
              )}
          </article>
        ))}
      </div>
      <p className="multi-timeframe-disclaimer">Reference setups only, not recommendations. SMA trend and zone data can lag; verify the live chart before making decisions.</p>
    </section>
  );
}
