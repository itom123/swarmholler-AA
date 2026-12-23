param(
    [string]$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path,
    [switch]$Interactive,
    [int]$WatchdogMinutes = 2,
    [int]$ReadingRoomIntervalMinutes = 10
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path $Root).Path
$releaseHome = Join-Path (Split-Path $root -Parent) 'swarmholler-release'
if (Test-Path -LiteralPath (Join-Path $releaseHome 'saved-tasks.json')) {
    throw 'The services start through the release folder. Run install-go-live.ps1 -Remove first, or this would send them back to the live folder.'
}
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

$syncName = 'Babel Reading Room Sync'
$syncScript = Join-Path $root 'babel\reading_room_sync.py'
$clientJson = Join-Path $env:USERPROFILE '.dsh\credentials\google-oauth-client.json'
$tokenJson = Join-Path $env:USERPROFILE '.dsh\credentials\google-drive.json'
if (-not (Test-Path -LiteralPath $syncScript)) { throw "Missing $syncScript" }
$syncAction = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$syncScript`" --client-file `"$clientJson`" --token-file `"$tokenJson`"" -WorkingDirectory $root
$syncWatch = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes $ReadingRoomIntervalMinutes)
$syncSettings = New-ScheduledTaskSettingsSet -Hidden -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 15) `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
$syncDesc = "Babel Reading Room Google Drive sync - headless pythonw, $logon, every $ReadingRoomIntervalMinutes min. Logs: babel\logs\reading-room-sync.log. Installed by ops\windows\install-babel-tasks.ps1"
Register-ScheduledTask -TaskName $syncName -Action $syncAction -Trigger $syncWatch -Principal $principal `
    -Settings $syncSettings -Description $syncDesc -Force | Out-Null
Write-Output "Registered '$syncName' ($logon, pythonw, every $ReadingRoomIntervalMinutes min) -> $syncScript"
