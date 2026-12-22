# Re-registers the three Babel services as invisible background tasks.
#
# Why: the tasks used to start python.exe in the interactive session, so each one opened a
# console window; closing that window (Ctrl+C / X) killed the service (exit 0xC000013A).
#
# Now each task:
#   - runs pythonw.exe (no console window at all; logsetup.py already redirects stdout/stderr
#     to babel/logs/<name>.log),
#   - runs as S4U ("run whether user is logged on or not"), i.e. in session 0, so nothing ever
#     shows on the desktop or taskbar and logging off does not stop it,
#   - starts at boot and is re-checked every 2 minutes: with MultipleInstances=IgnoreNew a live
#     instance is left alone and a dead one is restarted,
#   - has no 72-hour execution limit.
#
# Usage (normal PowerShell, no elevation needed for your own account):
#   powershell -NoProfile -ExecutionPolicy Bypass -File ops\windows\install-babel-tasks.ps1
#   ... -Interactive   fallback if S4U is refused: same, but in your session (still no window)
param(
    [string]$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path,
    [switch]$Interactive,
    [int]$WatchdogMinutes = 2
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path $Root).Path
$pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw)) { throw "Missing $pythonw" }

$units = [ordered]@{
    'Babel Library Service'   = 'babel\server.py'
    'Babel Enrichment Worker' = 'babel\worker.py'
    'Babel Mail Connector'    = 'babel\mail_connector.py'
}

$user = "$env:USERDOMAIN\$env:USERNAME"
$logon = if ($Interactive) { 'Interactive' } else { 'S4U' }
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType $logon -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -Hidden -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)

foreach ($name in $units.Keys) {
    $script = Join-Path $root $units[$name]
    if (-not (Test-Path -LiteralPath $script)) { throw "Missing $script" }
    $action = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$script`"" -WorkingDirectory $root
    $boot = if ($Interactive) { New-ScheduledTaskTrigger -AtLogOn -User $user } else { New-ScheduledTaskTrigger -AtStartup }
    $watchdog = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) `
        -RepetitionInterval (New-TimeSpan -Minutes $WatchdogMinutes)
    $desc = "Babel ($($units[$name])) - headless: pythonw, $logon, boot + ${WatchdogMinutes}-min watchdog. Logs: babel\logs. Installed by ops\windows\install-babel-tasks.ps1"
    Register-ScheduledTask -TaskName $name -Action $action -Trigger @($boot, $watchdog) -Principal $principal `
        -Settings $settings -Description $desc -Force | Out-Null
    Write-Output "Registered '$name' ($logon, pythonw) -> $script"
}
