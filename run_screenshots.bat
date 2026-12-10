@echo off
REM Double-click this, or point Windows Task Scheduler at it for a daily run.
cd /d "%~dp0"
python dhan_screenshots.py >> screenshot_log.txt 2>&1
