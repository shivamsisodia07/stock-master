# Dhan Chart Screenshot Scanner

This folder contains tools to capture Dhan chart screenshots for the symbols in `stocks.txt` and scan those images for prices inside or near green demand zones.

## Requirements

- Windows
- Python 3.10 or newer
- A Dhan account for the one-time browser sign-in
- Playwright and its Chromium browser for screenshot capture
- Pillow, NumPy, and Tesseract OCR for image analysis

Use the same Python interpreter for installing packages and running the scripts. The included `run_screenshots.bat` currently calls:

```text
%LocalAppData%\Python\pythoncore-3.15-64\python.exe
```

If Python is installed elsewhere, update that path in `run_screenshots.bat`.

## Install

In PowerShell, from this folder:

```powershell
$python = "$env:LocalAppData\Python\pythoncore-3.15-64\python.exe"
& $python -m pip install playwright
& $python -m playwright install chromium
& $python -m pip install -r requirements-image-scan.txt
winget install --id UB-Mannheim.TesseractOCR -e
```

The scanner can also find Tesseract at its standard `C:\Program Files\Tesseract-OCR` install location if it is not on `PATH`.

## Sign in to Dhan once

The screenshotter uses the persistent `browser_profile` folder to keep its browser session. Start the interactive login setup from Git Bash in this folder:

```bash
cmd.exe /c "run_screenshots.bat --login"
```

Sign in to Dhan in the Chromium window. When finished, return to the terminal and press **Enter**. Keep `browser_profile` private; it contains your browser session data.

## Capture screenshots

Run manually from Git Bash:

```bash
cmd.exe /c run_screenshots.bat
```

The batch file runs `dhan_screenshots.py` without showing the browser. The newest images are written to `screenshots/`, and dated copies are saved under `archive/YYYY-MM-DD/`. Output is appended to `screenshot_log.txt`.

The archive retains only the current date and the most recent earlier archive date. Older dated folders are removed when a capture run starts; unrelated files and folders are left untouched.

`stocks.txt` contains one symbol per line. Security IDs are looked up automatically and cached in `security_ids.json`. To change the list, edit `stocks.txt`.

## Run a one-time scan for Trade Setups

The Trade Setups page only reads the latest saved chart-zone snapshot. Opening or refreshing the page never starts a Dhan scan. If no current snapshot exists, run the scan from PowerShell so Dhan can request an interactive sign-in when needed.

If Dhan is not signed in, complete the one-time login first:

```powershell
Set-Location 'C:\Users\LENOVO\Downloads\shivam\stock-master\stocks-scrapping'
cmd /c run_screenshots.bat --login
```

Sign in in the Chromium window, return to PowerShell, and press **Enter**. Keep the saved `browser_profile/` private and use the same Windows account that runs the backend.

Then run the listed-stock capture and zone analysis from the project root:

```powershell
Set-Location 'C:\Users\LENOVO\Downloads\shivam\stock-master'
& '..\stock_master_env_1.0.0\Scripts\python.exe' -m backend.services.dhan_chart_scan
```

Keep the terminal open until it reports completion or an error. Install dependencies from `backend/requirements.txt`, install Playwright Chromium once, and install Tesseract OCR before scanning. The scanner uses only symbols in `stocks.txt` and saves the latest data snapshot to `backend/data/dhan_chart_zones_latest.json`; the website reads and displays that snapshot.

## Run the continuous chart scan service

The service scans immediately on startup and then every 12 hours from service start. It uses the configured timeframe in the saved Dhan browser profile, analyzes demand/supply zones with a 10% near-zone threshold, and overwrites the JSON report at `stock_data/dhan_chart_scan_report.json` (next to the project folder). Set `DHAN_SCAN_REPORT_DIR` to use a different report directory. Service logs are written to `logs/dhan_chart_scan_service.log` next to the project folder; the log rotates at 10 MB and retains five backups. It does not write chart results to MongoDB.

For the first run, start the service with `--login` in a terminal with an interactive browser available. Sign in to Dhan and press Enter when prompted; scanning starts immediately afterward. For later starts, omit `--login` and keep using the same browser profile. If chart analysis fails for individual stocks, the service retries only those stocks and preserves successful results. It allows two retries after the initial attempt, waiting one minute between attempts, then exits with an error if failures remain.

From the project root in a Linux/WSL shell, run it inside tmux:

```bash
tmux new -s dhan-chart-scan
python3 -m backend.jobs.dhan_chart_scan_service --login
```

Detach with `Ctrl-b`, then `d`. To reattach, use `tmux attach -t dhan-chart-scan`. After the first login, restart the service without `--login`. The machine must have a graphical browser available for interactive login; use the same persistent `stocks-scrapping/browser_profile` for login and scanning.

Only the latest market-session snapshot is kept. Old weekday results are cleared on the next weekday; Friday's snapshot remains available during the weekend.

## Optional command-line image scan

For manual image analysis, scan an existing folder with:

```powershell
python scan_demand_zones.py --dir screenshots
```

The output includes each detected demand and supply range, the screenshot's current price, and proximity status. Use `--json` for machine-readable output or `--help` for all options. OCR and pixel detection can be imperfect, so verify candidates against the original charts.

## Notes

The analyzer estimates prices from chart text and the right-hand price scale, and detects zones from screenshot colors. OCR and pixel detection can be imperfect, so verify candidates against the original charts. This is an image-analysis aid, not investment advice.
