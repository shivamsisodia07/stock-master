"""
Dhan chart screenshotter
------------------------
Opens the Dhan chart for every stock in stocks.txt, takes a screenshot,
and saves it as screenshots/<SYMBOL>.png (overwritten on every run, so the
folder always holds the latest charts). Dated copies are also kept in
archive/<YYYY-MM-DD>/ unless KEEP_HISTORY is False.

First-time setup (one time only):
    pip install playwright
    python -m playwright install chromium
    python dhan_screenshots.py --login

Daily run:
    python dhan_screenshots.py            # runs hidden (headless)
    python dhan_screenshots.py --show     # runs with the browser visible
"""

import argparse
import csv
import datetime
import io
import json
import shutil
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

# ----------------------------- settings ---------------------------------
BASE = Path(__file__).resolve().parent
STOCKS_FILE = BASE / "stocks.txt"
OUT_DIR = BASE / "screenshots"          # latest screenshot per stock
ARCHIVE_DIR = BASE / "archive"          # dated history
PROFILE_DIR = BASE / "browser_profile"  # keeps your Dhan login + chart layout
ID_CACHE = BASE / "security_ids.json"   # symbol -> Dhan security ID

KEEP_HISTORY = True        # also save a dated copy of each screenshot
WAIT_SECONDS = 8           # extra time for the chart to finish drawing
VIEWPORT = {"width": 1920, "height": 1080}

CHART_URL = "https://charts.dhan.co/?ispopup=true&symbol=NSEE{sid}:{sym}"
SCRIP_MASTER = "https://images.dhan.co/api-data/api-scrip-master.csv"
# ------------------------------------------------------------------------


def read_stocks():
    """stocks.txt lines: 'TECHM' or 'TECHM:13538' (symbol:securityID). # = comment."""
    if not STOCKS_FILE.exists():
        sys.exit(f"Missing {STOCKS_FILE}. Create it with one NSE symbol per line.")
    stocks = []
    for line in STOCKS_FILE.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if ":" in line:
            sym, sid = (p.strip() for p in line.split(":", 1))
            stocks.append((sym.upper(), sid))
        else:
            stocks.append((line.upper(), None))
    return stocks


def load_cache():
    try:
        return json.loads(ID_CACHE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def lookup_ids(symbols):
    """Find NSE equity security IDs in Dhan's public scrip master."""
    print("Downloading Dhan scrip master to look up security IDs...")
    req = urllib.request.Request(SCRIP_MASTER, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        text = r.read().decode("utf-8", errors="ignore")

    wanted = set(symbols)
    found, fallback = {}, {}
    for row in csv.DictReader(io.StringIO(text)):
        if row.get("SEM_EXM_EXCH_ID") != "NSE" or row.get("SEM_SEGMENT") != "E":
            continue
        sym = (row.get("SEM_TRADING_SYMBOL") or "").strip().upper()
        if sym not in wanted:
            continue
        sid = (row.get("SEM_SMST_SECURITY_ID") or "").strip()
        if (row.get("SEM_SERIES") or "").strip() == "EQ":
            found[sym] = sid
        else:
            fallback.setdefault(sym, sid)
    for sym, sid in fallback.items():
        found.setdefault(sym, sid)
    return found


def resolve(stocks):
    cache = load_cache()
    for sym, sid in stocks:
        if sid:
            cache[sym] = sid
    missing = [s for s, _ in stocks if s not in cache]
    if missing:
        try:
            cache.update(lookup_ids(missing))
        except Exception as e:
            print(f"  Could not download scrip master ({e}).")
        ID_CACHE.write_text(json.dumps(cache, indent=2), encoding="utf-8")

    result = []
    for sym, _ in stocks:
        if sym in cache:
            result.append((sym, cache[sym]))
        else:
            print(f"  SKIP {sym}: security ID not found. Add it in stocks.txt as {sym}:<id>")
    return result


def open_browser(p, headless):
    return p.chromium.launch_persistent_context(
        user_data_dir=str(PROFILE_DIR),
        headless=headless,
        viewport=VIEWPORT,
        args=["--start-maximized"],
    )


def login_mode(stocks):
    sym, sid = stocks[0]
    with sync_playwright() as p:
        ctx = open_browser(p, headless=False)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(CHART_URL.format(sid=sid, sym=sym))
        print("\nA browser window has opened.")
        print(" 1. Log in to Dhan if asked.")
        print(" 2. Set the chart the way you want it (timeframe, indicators, zones).")
        print("    These settings are remembered for every stock screenshot.")
        input("\nPress Enter here when you're done... ")
        ctx.close()
    print("Login setup complete. Rerun your command without --login to capture screenshots.")


def capture(page, sym, sid, today):
    url = CHART_URL.format(sid=sid, sym=sym)
    page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    try:
        page.wait_for_load_state("networkidle", timeout=20_000)
    except PWTimeout:
        pass  # live charts keep streaming data; that's fine
    page.wait_for_timeout(WAIT_SECONDS * 1000)

    if "login" in page.url.lower():
        raise RuntimeError(
            "Not logged in - rerun your command with --login (remove --show if present)."
        )

    out = OUT_DIR / f"{sym}.png"
    page.screenshot(path=str(out), full_page=False)

    if KEEP_HISTORY:
        day_dir = ARCHIVE_DIR / today
        day_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out, day_dir / f"{sym}.png")
    return out


def run(stocks, headless):
    OUT_DIR.mkdir(exist_ok=True)
    today = datetime.date.today().isoformat()
    ok, failed = 0, []

    with sync_playwright() as p:
        ctx = open_browser(p, headless=headless)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        for i, (sym, sid) in enumerate(stocks, 1):
            for attempt in (1, 2):
                try:
                    out = capture(page, sym, sid, today)
                    print(f"[{i}/{len(stocks)}] {sym:<14} saved -> {out.name}")
                    ok += 1
                    break
                except RuntimeError as e:
                    ctx.close()
                    sys.exit(str(e))
                except Exception as e:
                    if attempt == 2:
                        print(f"[{i}/{len(stocks)}] {sym:<14} FAILED: {e}")
                        failed.append(sym)
        ctx.close()

    print(f"\nDone {datetime.datetime.now():%Y-%m-%d %H:%M}: {ok} saved, {len(failed)} failed"
          + (f" ({', '.join(failed)})" if failed else ""))


def main():
    ap = argparse.ArgumentParser(description="Screenshot Dhan charts for a list of stocks")
    ap.add_argument("--login", action="store_true", help="open browser to log in / set up chart")
    ap.add_argument("--show", action="store_true", help="show the browser while capturing")
    args = ap.parse_args()

    stocks = resolve(read_stocks())
    if not stocks:
        sys.exit("No stocks to process.")

    if args.login:
        login_mode(stocks)
    else:
        run(stocks, headless=not args.show)


if __name__ == "__main__":
    main()