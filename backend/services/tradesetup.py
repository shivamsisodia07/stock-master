from __future__ import annotations

import math
from datetime import datetime, timezone

import pandas as pd
import yfinance as yf

from backend.data.universe import get_universe
from backend.services.zone_scanner import detect_zones


SETUPS = {
    "HIT": {"full_name": "Hourly Intraday Trade", "location": "4H", "trend": "1H", "execution": "15m", "holding": "Minutes to 1 day", "max_stop_pct": 1.5, "risk_per_trade": "0.25–0.5%"},
    "DIT": {"full_name": "Daily Intraday Trade", "location": "Daily", "trend": "4H", "execution": "1H", "holding": "1–3 days", "max_stop_pct": 2.5, "risk_per_trade": "0.5%"},
    "WIT": {"full_name": "Weekly Intraday Trade", "location": "Weekly", "trend": "Daily", "execution": "1H", "holding": "1–7 days", "max_stop_pct": 4, "risk_per_trade": "0.5–1%"},
    "MIT": {"full_name": "Monthly Intraday Trade", "location": "Monthly", "trend": "Weekly", "execution": "Daily", "holding": "1–6 weeks", "max_stop_pct": 10, "risk_per_trade": "1%"},
    "QIT": {"full_name": "Quarterly Intraday Trade", "location": "Quarterly", "trend": "Monthly", "execution": "Weekly", "holding": "2–6 months", "max_stop_pct": 15, "risk_per_trade": "1%"},
    "YIT": {"full_name": "Yearly Intraday Trade", "location": "Yearly", "trend": "Quarterly", "execution": "Monthly", "holding": "1–3+ years", "max_stop_pct": 25, "risk_per_trade": "0.5–1%"},
}


def ema(series: pd.Series, periods: int) -> pd.Series:
    return series.ewm(span=periods, adjust=False).mean()


def atr(candles: pd.DataFrame, periods: int = 14) -> pd.Series:
    previous_close = candles["Close"].shift(1)
    true_range = pd.concat([
        candles["High"] - candles["Low"],
        (candles["High"] - previous_close).abs(),
        (candles["Low"] - previous_close).abs(),
    ], axis=1).max(axis=1)
    return true_range.rolling(periods).mean()


def _single_ticker_frame(frame: pd.DataFrame, ticker: str) -> pd.DataFrame:
    if getattr(frame.columns, "nlevels", 1) > 1:
        values = {}
        for field in ("Open", "High", "Low", "Close", "Volume"):
            series = None
            for column in frame.columns:
                if ticker in column and str(column[-1]).lower() == field.lower():
                    series = frame[column]
                    break
            values[field] = series
        if any(series is None for series in values.values()):
            return pd.DataFrame()
        frame = pd.DataFrame(values)
    frame = frame.rename(columns=str.title)
    return frame.dropna(subset=["Open", "High", "Low", "Close"]).copy()


def download_candles(ticker: str, period: str, interval: str) -> pd.DataFrame:
    frame = yf.download(tickers=ticker, period=period, interval=interval, auto_adjust=True,
                         progress=False, threads=True, timeout=30)
    if frame is None or frame.empty:
        return pd.DataFrame()
    result = _single_ticker_frame(frame, ticker)
    result.index = pd.to_datetime(result.index)
    if getattr(result.index, "tz", None) is not None:
        result.index = result.index.tz_convert(None)
    return result


def resample_ohlc(candles: pd.DataFrame, rule: str, offset: str | None = None) -> pd.DataFrame:
    if candles.empty:
        return pd.DataFrame()
    resampler = candles.resample(rule, offset=offset) if offset else candles.resample(rule)
    return resampler.agg({
        "Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum",
    }).dropna()


def candles_to_dict(frame: pd.DataFrame, intraday: bool = False) -> list[dict]:
    rows = []
    for index, row in frame.iterrows():
        rows.append({
            "date": int(index.replace(tzinfo=timezone.utc).timestamp()) if intraday else str(index.date()),
            "open": float(row["Open"]),
            "high": float(row["High"]),
            "low": float(row["Low"]),
            "close": float(row["Close"]),
            "volume": int(row["Volume"]) if "Volume" in row and pd.notna(row["Volume"]) else 0,
        })
    return rows


def trend_is_up(trend: pd.DataFrame) -> bool:
    if len(trend) < 10:
        return False
    recent = trend.tail(5)
    earlier = trend.iloc[-10:-5]
    return (recent["High"].max() >= earlier["High"].max()
            and recent["Low"].min() >= earlier["Low"].min())


def ema_support(trend: pd.DataFrame) -> bool:
    if len(trend) < 50:
        return False
    close = trend["Close"]
    return bool(ema(close, 20).iloc[-1] > ema(close, 50).iloc[-1])


def execution_trigger(execution: pd.DataFrame) -> bool:
    if execution.empty:
        return False
    close = execution["Close"]
    fast = ema(close, 9)
    return bool(close.iloc[-1] > fast.iloc[-1])


def load_setup_candles(symbol: str, mode: str) -> dict[str, pd.DataFrame]:
    ticker = symbol if symbol.upper().endswith(".NS") else f"{symbol.upper()}.NS"
    if mode == "HIT":
        hourly = download_candles(ticker, "60d", "60m")
        execution = download_candles(ticker, "60d", "15m")
        return {"location": resample_ohlc(hourly, "4h", offset="3h45min"), "trend": hourly, "execution": execution}
    if mode == "DIT":
        location = download_candles(ticker, "2y", "1d")
        hourly = download_candles(ticker, "730d", "60m")
        return {"location": location, "trend": resample_ohlc(hourly, "4h", offset="3h45min"), "execution": hourly}
    if mode == "WIT":
        execution = download_candles(ticker, "730d", "60m")
        daily = download_candles(ticker, "10y", "1d")
        return {"location": resample_ohlc(daily, "1W-FRI"), "trend": daily, "execution": execution}
    if mode == "MIT":
        daily = download_candles(ticker, "10y", "1d")
        return {"location": resample_ohlc(daily, "1ME"), "trend": resample_ohlc(daily, "1W-FRI"), "execution": daily}
    if mode in ("QIT", "YIT"):
        monthly = download_candles(ticker, "max", "1mo")
        if mode == "QIT":
            return {"location": resample_ohlc(monthly, "3ME"), "trend": monthly, "execution": resample_ohlc(monthly, "1W-FRI")}
        return {"location": resample_ohlc(monthly, "1YE"), "trend": resample_ohlc(monthly, "3ME"), "execution": monthly}
    raise ValueError("Unsupported trade setup")


def analyze_symbol(symbol: str, mode: str, now: datetime | None = None) -> dict | None:
    mode = mode.upper()
    if mode not in SETUPS:
        raise ValueError("Mode must be one of HIT, DIT, WIT, MIT, QIT, YIT")
    data = load_setup_candles(symbol, mode)
    location, trend, execution = data["location"], data["trend"], data["execution"]
    if location.empty or trend.empty or execution.empty:
        return None

    detector_timeframe = {
        "HIT": "4h",
        "DIT": "daily",
        "WIT": "weekly",
        "MIT": "monthly",
        "QIT": "quarterly",
        "YIT": "yearly",
    }[mode]
    zones = detect_zones(
        candles_to_dict(location, intraday=detector_timeframe == "4h"),
        detector_timeframe,
        now=now or datetime.now(timezone.utc),
    )
    demand_zones = [zone for zone in zones if zone["type"] == "demand"]
    if not demand_zones:
        return None

    price = float(execution["Close"].iloc[-1])
    latest_low = float(execution["Low"].iloc[-1])
    in_zone = None
    for zone in demand_zones:
        low, high = min(zone["proximal"], zone["distal"]), max(zone["proximal"], zone["distal"])
        if low <= price <= high or low <= latest_low <= high:
            in_zone = zone
            break
    trend_aligned = ema_support(trend)
    if in_zone is None or not trend_aligned:
        return None

    distal = float(in_zone["distal"])
    atr_values = atr(execution)
    atr_value = float(atr_values.iloc[-1]) if len(atr_values) and pd.notna(atr_values.iloc[-1]) else 0
    risk = price - (distal - (0.25 * atr_value))
    target = price + (2 * risk) if risk > 0 else None
    risk_pct = risk / price * 100 if risk > 0 else None
    stop_within_limit = risk_pct is not None and risk_pct <= SETUPS[mode]["max_stop_pct"]
    supply_zones = [zone for zone in zones if zone["type"] == "supply"]
    next_supply_lows = [
        min(float(zone["proximal"]), float(zone["distal"]))
        for zone in supply_zones
        if min(float(zone["proximal"]), float(zone["distal"])) > price
    ]
    supply_low = min(next_supply_lows) if next_supply_lows else None
    supply_clear = target is not None and (supply_low is None or supply_low >= target)
    triggered = execution_trigger(execution)
    return {
        "symbol": symbol.upper(),
        "mode": mode,
        "setup": SETUPS[mode]["full_name"],
        "status": "SIGNAL" if triggered and stop_within_limit and supply_clear else "WATCH",
        "location": round(float(min(in_zone["proximal"], in_zone["distal"])), 2),
        "zone_low": round(distal, 2),
        "zone_high": round(float(max(in_zone["proximal"], in_zone["distal"])), 2),
        "close": round(price, 2),
        "stop": round(distal - (0.25 * atr_value), 2) if risk > 0 else None,
        "target": round(target, 2) if target is not None else None,
        "risk_pct": round(risk_pct, 2) if risk_pct is not None else None,
        "max_stop_pct": SETUPS[mode]["max_stop_pct"],
        "stop_within_limit": stop_within_limit,
        "supply_low": round(supply_low, 2) if supply_low is not None else None,
        "supply_high": next(
            (round(max(float(zone["proximal"]), float(zone["distal"])), 2)
             for zone in supply_zones
             if min(float(zone["proximal"]), float(zone["distal"])) == supply_low),
            None,
        ),
        "supply_clear": supply_clear,
        "ema_support": trend_aligned,
        "trend": "EMA 20 > EMA 50",
        "triggered": triggered,
        "trigger": "Close above EMA 9" if triggered else "Waiting for close above EMA 9",
        "bar": str(execution.index[-1]),
    }


def scan_nifty100(mode: str) -> dict:
    mode = mode.upper()
    universe, universe_info = get_universe()
    rows, failures = [], []
    for symbol, _ in universe:
        try:
            result = analyze_symbol(symbol, mode)
            if result:
                rows.append(result)
        except Exception as error:
            failures.append({"symbol": symbol, "error": str(error)})
    return {
        "mode": mode,
        "setup": SETUPS[mode],
        "universe": universe_info,
        "scanned": len(universe),
        "matched": len(rows),
        "failed": failures,
        "rows": sorted(rows, key=lambda row: (row["status"] != "SIGNAL", row["risk_pct"] or math.inf)),
    }
