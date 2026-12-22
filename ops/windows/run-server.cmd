@echo off
setlocal
for %%I in ("%~dp0..\..") do set "ROOT=%%~fI"
cd /d "%ROOT%"
set "PY=%ROOT%\.venv\Scripts\pythonw.exe"
if not exist "%PY%" set "PY=pythonw.exe"
"%PY%" "%ROOT%\swarmholler" %*
exit /b %ERRORLEVEL%
