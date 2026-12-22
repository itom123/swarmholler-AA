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
$pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw)) { throw "Missing $pythonw" }
$entry = Join-Path $root 'swarmholler_headless.py'
if (-not (Test-Path -LiteralPath $entry)) { throw "Missing $entry" }
if ($Lan -and $BindHost -eq '127.0.0.1') { $BindHost = '0.0.0.0' }
$arguments = @('--serve', '--host', $BindHost, '--port', "$Port")
foreach ($net in $AllowNet) { $arguments += @('--allow-net', $net) }
$action = New-ScheduledTaskAction -Execute $pythonw -Argument (('-I -B swarmholler_headless.py ' + ($arguments -join ' '))) -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtStartup
$user = if ($env:USERDOMAIN) { "$env:USERDOMAIN\$env:USERNAME" } else { $env:USERNAME }
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType S4U -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Write-Output "Registered '$TaskName' as $BindHost`:$Port via pythonw.exe"
