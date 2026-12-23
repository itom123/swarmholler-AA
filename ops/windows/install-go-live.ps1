param(
    [switch]$Remove,
    [string]$ReleaseHome,
    [string]$TaskName = 'Swarmholler AA - go live',
    [int]$IntervalMinutes = 2,
    [int]$WaitMinutes = 30
)

$ErrorActionPreference = 'Stop'
$live = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $ReleaseHome) { $ReleaseHome = Join-Path (Split-Path $live -Parent) 'swarmholler-release' }
$python = Join-Path $live '.venv\Scripts\python.exe'
$pythonw = Join-Path $live '.venv\Scripts\pythonw.exe'
$source = Join-Path $live 'tools\go_live.py'
$tool = Join-Path $ReleaseHome 'tools\go_live.py'
$guard = Join-Path $ReleaseHome 'guard\tool_guard.py'
$launch = Join-Path $ReleaseHome 'tools\launch_service.py'
$saved = Join-Path $ReleaseHome 'saved-tasks.json'

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$elevated = ([Security.Principal.WindowsPrincipal]$identity).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
foreach ($path in @($python, $pythonw, $source)) { if (-not (Test-Path -LiteralPath $path)) { throw "Missing $path" } }

$scheduler = New-Object -ComObject Schedule.Service
$scheduler.Connect()
$folder = $scheduler.GetFolder('\')

function Invoke-Tool([string]$Path, [string[]]$Arguments) {
    & $python -I -B $Path --live $live --home $ReleaseHome @Arguments | Out-Host
    return $LASTEXITCODE
}

function Set-Command([string]$Name, [string]$Execute, [string]$Arguments, [string]$Directory) {
    $action = New-ScheduledTaskAction -Execute $Execute -Argument $Arguments -WorkingDirectory $Directory
    Set-ScheduledTask -TaskName $Name -Action $action | Out-Null
}

function Restore-Tasks {
    foreach ($item in (Get-Content -LiteralPath $saved -Raw -Encoding UTF8 | ConvertFrom-Json)) {
        Set-Command $item.task $item.execute $item.arguments $item.directory
        $folder.GetTask($item.task).SetSecurityDescriptor($item.security, 0)
        Write-Output "Restored '$($item.task)'"
    }
}

$services = & $python -I -B $source --live $live --home $ReleaseHome --tasks | ConvertFrom-Json
if (-not $services) { throw 'The list of services could not be read' }
$needsElevation = @($services | Where-Object { (Get-ScheduledTask -TaskName $_.task -ErrorAction SilentlyContinue).Principal.LogonType -eq 'S4U' })
if ($needsElevation.Count -and -not $elevated) { throw 'Run this from an elevated PowerShell: it changes the service tasks.' }

if ($Remove) {
    if (-not (Test-Path -LiteralPath $saved)) { throw "Nothing to restore: $saved does not exist" }
    if (Invoke-Tool $tool @('--mode', 'off', '--wait-minutes', "$WaitMinutes")) { throw 'A go-live run is still in progress. Nothing was changed; try again later.' }
    if (Invoke-Tool $tool @('--wait-idle', '--wait-minutes', "$WaitMinutes")) { throw 'The services are busy. Automatic go-live is off; nothing else was changed. Try again later.' }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Restore-Tasks
    if (Invoke-Tool $tool @('--hand-back', '--wait-minutes', "$WaitMinutes")) { throw 'The tasks are restored, but the services did not all come back. Check them now.' }
    Move-Item -LiteralPath $saved -Destination ($saved + '.' + (Get-Date -Format 'yyyyMMddTHHmmss')) -Force
    Write-Output "Done. $ReleaseHome is kept; delete it when you no longer need it."
    return
}

if (Invoke-Tool $source @('--prepare')) { throw 'Not installed. Nothing was restarted and no task was changed.' }

if (-not (Test-Path -LiteralPath $saved)) {
    if (Invoke-Tool $tool @('--wait-idle', '--wait-minutes', "$WaitMinutes")) { throw 'Not installed: the services are busy. Nothing was restarted and no task was changed.' }
    $records = foreach ($service in $services) {
        $task = Get-ScheduledTask -TaskName $service.task
        $action = $task.Actions[0]
        [pscustomobject]@{
            service = $service.service; task = $service.task; execute = $action.Execute; arguments = $action.Arguments
            directory = $action.WorkingDirectory; security = $folder.GetTask($service.task).GetSecurityDescriptor(4)
        }
    }
    [IO.File]::WriteAllText($saved, (ConvertTo-Json -InputObject @($records) -Depth 4), (New-Object Text.UTF8Encoding $false))

    try {
        foreach ($record in $records) {
            $rest = $record.arguments -replace '^\s*((-I|-B)\s+)*("[^"]*\.py"|\S+\.py)\s*', ''
            Set-Command $record.task $pythonw ("-I -B `"$launch`" $($record.service) $rest").Trim() $live
            $registered = $folder.GetTask($record.task)
            $rights = $registered.GetSecurityDescriptor(4)
            $grant = "(A;;FA;;;$($identity.User.Value))"
            if (-not $rights.Contains($grant)) { $registered.SetSecurityDescriptor($rights + $grant, 0) }
            Write-Output "Moved '$($record.task)' to the release folder"
        }
        if (Invoke-Tool $tool @('--switch-over', '--wait-minutes', "$WaitMinutes")) { throw 'The services did not pass their checks.' }
    }
    catch {
        Write-Warning "$_ Going back to the live folder."
        Restore-Tasks
        if (Invoke-Tool $tool @('--hand-back', '--even-if-busy')) { Write-Warning 'The services did not all come back. Check them now.' }
        Move-Item -LiteralPath $saved -Destination ($saved + '.failed') -Force
        throw 'Not installed. The tasks start from the live folder again.'
    }
}

$action = New-ScheduledTaskAction -Execute $pythonw -Argument "-I -B `"$guard`"" -WorkingDirectory $ReleaseHome
$logon = New-ScheduledTaskTrigger -AtLogOn -User $identity.Name
$repeat = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 1)
$principal = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger @($logon, $repeat) -Settings $settings -Principal $principal -Description 'Takes tested commits on main live: restarts services, deploys pages, rolls back on failure.' -Force | Out-Null
if ($needsElevation.Count) { & (Join-Path $PSScriptRoot 'start-with-windows.ps1') }
Write-Output "Installed '$TaskName', every $IntervalMinutes minutes. Mode and last result:"
Invoke-Tool $tool @('--status') | Out-Null
