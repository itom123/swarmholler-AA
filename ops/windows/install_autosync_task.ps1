param(
    [switch]$Remove,
    [string]$TaskName = 'Swarmholler AA - local authority sync',
    [int]$IntervalMinutes = 5
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$script = Join-Path $repo 'tools\auto_sync.py'
$pythonw = 'C:\Python314\pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw)) {
    $pythonw = (Get-Command pythonw.exe -ErrorAction Stop).Source
}

if ($Remove) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Output "Removed scheduled task: $TaskName"
    return
}

if (-not (Test-Path -LiteralPath $script)) { throw "Missing $script" }

$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute $pythonw -Argument "-I -B `"$script`"" -WorkingDirectory $repo
$atLogon = New-ScheduledTaskTrigger -AtLogOn -User $user
$repeating = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$description = 'Local-authority auto-sync for E:\Documents E\swarmholler-AA. Checkpoints stable edits after a quiet interval and mirrors the local tree to itom123/swarmholler-AA main and review branch. Never pulls into the live checkout.'

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger @($atLogon, $repeating) -Settings $settings -Principal $principal -Description $description -Force | Out-Null
$task = Get-ScheduledTask -TaskName $TaskName
$info = $task | Get-ScheduledTaskInfo
Write-Output ("Installed: {0} | State={1} | NextRun={2} | Every={3} min" -f $TaskName, $task.State, $info.NextRunTime, $IntervalMinutes)
Write-Output ("Action: {0} {1}" -f $task.Actions[0].Execute, $task.Actions[0].Arguments)
