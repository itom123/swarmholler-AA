param(
  [string]$Root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path,
  [string]$TaskName = 'Swarmholler Library (loopback 8743)',
  [string]$BindHost = '127.0.0.1',
  [int]$Port = 8743,
  [string[]]$AllowNet = @(),
  [switch]$Lan
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path $Root).Path
$runner = Join-Path $root 'ops\windows\run-server.cmd'
if (-not (Test-Path $runner)) { throw "Missing runner: $runner" }
if ($Lan -and $BindHost -eq '127.0.0.1') { $BindHost = '0.0.0.0' }
$arguments = @('--serve', '--host', $BindHost, '--port', "$Port")
foreach ($net in $AllowNet) { $arguments += @('--allow-net', $net) }
$action = New-ScheduledTaskAction -Execute $runner -Argument ($arguments -join ' ') -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtStartup
$user = if ($env:USERDOMAIN) { "$env:USERDOMAIN\$env:USERNAME" } else { $env:USERNAME }
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType S4U -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Write-Output "Registered '$TaskName' as $BindHost`:$Port via $runner"
