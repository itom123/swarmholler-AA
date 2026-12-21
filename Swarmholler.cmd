@echo off
rem Windows launcher for Swarmholler (counterpart of Swarmholler.command).
rem No arguments: start the always-on LAN server on port 8743 and open this PC's browser.
rem With arguments: pass them straight to the CLI, e.g. Swarmholler.cmd --serve --port 9000
setlocal
chcp 65001 >nul
title Swarmholler - keep this window open
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
if "%~1"=="" (
  curl.exe -fsS --max-time 1 http://127.0.0.1:8743/api/info >nul 2>nul
  if not errorlevel 1 (
    start "" "http://127.0.0.1:8743/"
    endlocal & exit /b 0
  )
  "%PY%" swarmholler --serve --open
) else (
  "%PY%" swarmholler %*
)
if errorlevel 1 (
  echo.
  echo Swarmholler stopped with an error. Read the message above.
  pause
)
endlocal & exit /b %ERRORLEVEL%
