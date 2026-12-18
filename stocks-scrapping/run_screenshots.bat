@echo off
REM Run with --login once to save your Dhan session; schedule without arguments.
cd /d "%~dp0"
if /I "%~1"=="--login" (
    "%LocalAppData%\Python\pythoncore-3.15-64\python.exe" dhan_screenshots.py %*
) else (
    "%LocalAppData%\Python\pythoncore-3.15-64\python.exe" dhan_screenshots.py %* >> screenshot_log.txt 2>&1
)
