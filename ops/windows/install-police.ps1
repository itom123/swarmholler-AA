param(
    [switch]$Remove,
    [string]$TaskName = 'Swarmholler AA - page police',
    [int]$IntervalMinutes = 10
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$pythonw = Join-Path $repo '.venv\Scripts\pythonw.exe'
$script = Join-Path $repo 'tools\page_police.py'
foreach ($needed in $pythonw, $script) { if (-not (Test-Path -LiteralPath $needed)) { throw "Missing $needed" } }

if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Output "Removed: $TaskName"
    return
}

$action = New-ScheduledTaskAction -Execute $pythonw -Argument "-B `"$script`" work" -WorkingDirectory $repo
$trigger = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(2)) -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes)
$settings = New-ScheduledTaskSettingsSet -Hidden -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -Priority 7 -ExecutionTimeLimit (New-TimeSpan -Hours 3)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'Finds damaged translated pages and repairs the reader. docs/POLICE.md explains it.' -Force | Out-Null
Write-Output "Installed: $TaskName, every $IntervalMinutes minutes"
