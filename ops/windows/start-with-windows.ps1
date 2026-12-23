param(
    [switch]$Remove,
    [ValidateSet('S4U', 'Interactive')][string]$Logon = 'S4U',
    [string[]]$ExistingTasks = @('Swarmholler AA - local authority sync', 'Swarmholler AA - go live', 'Babel Reading Room Sync'),
    [string]$AgentTask = 'Swarmholler AA - fixing agent',
    [string]$NoticeTask = 'Swarmholler AA - notices',
    [string]$AgentArguments = 'work',
    [int]$CheckSeconds = 90,
    [switch]$SkipLogin
)

$ErrorActionPreference = 'Stop'
$live = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$pythonw = Join-Path $live '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw)) { $pythonw = (Get-Command pythonw.exe -ErrorAction Stop).Source }
$sync = Join-Path $live 'tools\auto_sync.py'
$tokenName = 'SWARMHOLLER_GH_TOKEN'
$oldRule = 'swarmholler issues'
$checkTask = $AgentTask + ' (login check)'

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$elevated = ([Security.Principal.WindowsPrincipal]$identity).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($Remove) { $Logon = 'Interactive' }
$needsElevation = $Logon -eq 'S4U' -or @($ExistingTasks | Where-Object { (Get-ScheduledTask -TaskName $_ -ErrorAction SilentlyContinue).Principal.LogonType -eq 'S4U' }).Count
if ($needsElevation -and -not $elevated) { throw 'Run this from an elevated PowerShell: it changes how the tasks start.' }

$scheduler = New-Object -ComObject Schedule.Service
$scheduler.Connect()
$folder = $scheduler.GetFolder('\')
$principal = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType $Logon -RunLevel Limited

function Get-Start {
    if ($Logon -eq 'S4U') { New-ScheduledTaskTrigger -AtStartup } else { New-ScheduledTaskTrigger -AtLogOn -User $identity.Name }
}

function Get-Repeat([int]$Minutes) {
    New-ScheduledTaskTrigger -Once -At ((Get-Date).AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes $Minutes)
}

function Get-Options([int]$Minutes) {
    New-ScheduledTaskSettingsSet -Hidden -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes $Minutes)
}

function Get-Action([string]$Script, [string]$Arguments) {
    $line = "-I -B `"$Script`" $Arguments".Trim()
    New-ScheduledTaskAction -Execute $pythonw -Argument $line -WorkingDirectory $live
}

function Grant-Control([string]$Name) {
    $task = $folder.GetTask($Name)
    $rights = $task.GetSecurityDescriptor(4)
    $grant = "(A;;FA;;;$($identity.User.Value))"
    if (-not $rights.Contains($grant)) { $task.SetSecurityDescriptor($rights + $grant, 0) }
}

function Switch-OldRule([string]$Verb) {
    $autoloop = Join-Path $env:USERPROFILE '.agent-autoloop\app\bin\agent-autoloop.ts'
    if ($SkipLogin -or -not (Test-Path -LiteralPath $autoloop)) { return }
    $ErrorActionPreference = 'Continue'
    & node --disable-warning=ExperimentalWarning $autoloop $Verb $oldRule *> $null
    if ($LASTEXITCODE) { Write-Warning "agent-autoloop could not $Verb '$oldRule'. This does no harm: only one run works at a time." }
}

if (-not $Remove -and -not $SkipLogin) {
    $before = [Environment]::GetEnvironmentVariable($tokenName, 'User')
    $gh = (Get-Command gh.exe -ErrorAction SilentlyContinue).Source
    if (-not $gh) { $gh = 'C:\Program Files\GitHub CLI\gh.exe' }
    $token = & $gh auth token --hostname github.com
    if ($LASTEXITCODE -or -not $token) { throw 'gh is not signed in. Run: gh auth login. Nothing was changed.' }
    [Environment]::SetEnvironmentVariable($tokenName, "$token".Trim(), 'User')
    Remove-Variable token
    try {
        Register-ScheduledTask -TaskName $checkTask -Action (Get-Action $sync '--check-login') -Settings (Get-Options 5) -Principal $principal -Force | Out-Null
        Start-ScheduledTask -TaskName $checkTask
        $end = (Get-Date).AddSeconds($CheckSeconds)
        do {
            Start-Sleep -Seconds 2
            $result = (Get-ScheduledTaskInfo -TaskName $checkTask).LastTaskResult
        } while ($result -in 267009, 267011, 267045 -and (Get-Date) -lt $end)
        if ($result) { throw "The GitHub login does not work without a signed-in user (result $result). The reason is in $env:LOCALAPPDATA\SwarmhollerAutoSync\sync.log. The tasks were not changed." }
        Write-Output 'The GitHub login works without a signed-in user'
    }
    catch {
        [Environment]::SetEnvironmentVariable($tokenName, $before, 'User')
        throw
    }
    finally {
        Unregister-ScheduledTask -TaskName $checkTask -Confirm:$false -ErrorAction SilentlyContinue
    }
}

foreach ($name in $ExistingTasks) {
    $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if (-not $task) { Write-Warning "'$name' does not exist"; continue }
    $repeats = @($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskTimeTrigger' })
    Set-ScheduledTask -TaskName $name -Principal $principal -Trigger (@(Get-Start) + $repeats) | Out-Null
    Grant-Control $name
    Write-Output "'$name' starts with $(if ($Logon -eq 'S4U') { 'Windows' } else { 'your sign-in' })"
}

if ($Remove) {
    Unregister-ScheduledTask -TaskName $AgentTask -Confirm:$false -ErrorAction SilentlyContinue
    Switch-OldRule 'resume'
    if (-not $SkipLogin) { [Environment]::SetEnvironmentVariable($tokenName, $null, 'User') }
    Write-Output 'Done. The tasks need your sign-in again. The notices stay.'
    return
}

Register-ScheduledTask -TaskName $AgentTask -Action (Get-Action (Join-Path $live 'tools\issues.py') $AgentArguments) -Trigger @((Get-Start), (Get-Repeat 5)) -Settings (Get-Options 70) -Principal $principal -Description 'Repairs issues and pull requests, one step per run.' -Force | Out-Null
Grant-Control $AgentTask
Switch-OldRule 'pause'
Write-Output "'$AgentTask' starts with $(if ($Logon -eq 'S4U') { 'Windows' } else { 'your sign-in' })"

$visible = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Limited
$notices = Join-Path $live 'tools\notices.py'
Register-ScheduledTask -TaskName $NoticeTask -Action (Get-Action $notices '') -Trigger @((New-ScheduledTaskTrigger -AtLogOn -User $identity.Name), (Get-Repeat 2)) -Settings (Get-Options 5) -Principal $visible -Description 'Shows the notices of the Swarmholler automation while you are signed in.' -Force | Out-Null
Write-Output "'$NoticeTask' shows notices while you are signed in"
