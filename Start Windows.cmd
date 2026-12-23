@echo off
rem KeyLevels Pro - Windows launcher. One folder runs on macOS and Windows alike;
rem this file hands over to launcher.py, which detects Windows, prepares .venv-win
rem and runs the read-only setup check before starting the app.
setlocal
cd /d "%~dp0" || exit /b 1
where py >nul 2>nul
if not errorlevel 1 (
    py -3 launcher.py %*
    goto done
)
where python >nul 2>nul
if not errorlevel 1 (
    python launcher.py %*
    goto done
)
echo Python 3 was not found. Install 64-bit Python 3.11 from python.org, then run this again.
if "%~1"=="" pause
exit /b 1
:done
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" if "%~1"=="" pause
exit /b %RC%
