@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" zlib_accounts_ui.py %*
) else (
  python zlib_accounts_ui.py %*
)
endlocal
