@echo off
setlocal
for %%I in ("%~dp0..\..") do set "ROOT=%%~fI"
cd /d "%ROOT%"
set "PY=%ROOT%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
start "" /b /belownormal /wait "%PY%" swarmholler %*
exit /b %ERRORLEVEL%
