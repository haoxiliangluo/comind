<#
.SYNOPSIS
    Register, update or remove the CoMind logon auto-start scheduled task.

.DESCRIPTION
    The task always targets the repository-root "start.cmd" launcher instead of
    windows\start.ps1 directly. That launcher locates the real start script at
    runtime, so reorganizing the scripts folder never silently breaks auto-start
    (a hardcoded path would fail with "the argument to the -File parameter does
    not exist" and the task would stay broken until someone noticed).

    Safe to run repeatedly; an existing task with the same name is replaced.

.PARAMETER TaskName
    Name of the scheduled task. Default: CoMind.

.PARAMETER OpenBrowser
    Open the browser at logon. Default is headless (-NoBrowser), which is what
    most people want for an auto-started local service.

.PARAMETER Remove
    Unregister the task instead of creating it.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\windows\install-autostart.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\windows\install-autostart.ps1 -Remove
#>
[CmdletBinding()]
param(
    [string]$TaskName = 'CoMind',
    [switch]$OpenBrowser,
    [switch]$Remove
)

$ErrorActionPreference = 'Stop'

function Write-Info([string]$Message) {
    Write-Host "[comind] $Message" -ForegroundColor Green
}

function Write-Warn([string]$Message) {
    Write-Host "[comind] $Message" -ForegroundColor Yellow
}

# Repository root = parent of this script's folder, so the task is portable.
$Root = Split-Path -Parent $PSScriptRoot
$Launcher = Join-Path $Root 'start.cmd'
$UserId = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name

if ($Remove) {
    $existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $existing) {
        Write-Warn "Scheduled task '$TaskName' does not exist; nothing to remove."
        return
    }
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Info "Removed scheduled task '$TaskName'."
    return
}

if (-not (Test-Path -LiteralPath $Launcher)) {
    throw "Launcher not found: $Launcher. Add start.cmd at the repository root before enabling auto-start."
}

$actionParams = @{
    Execute          = $Launcher
    WorkingDirectory = $Root
}
if (-not $OpenBrowser) {
    $actionParams['Argument'] = '-NoBrowser'
}

$action = New-ScheduledTaskAction @actionParams
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $UserId
$principal = New-ScheduledTaskPrincipal -UserId $UserId -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Principal $principal `
    -Settings $settings `
    -Force | Out-Null

$task = Get-ScheduledTask -TaskName $TaskName
Write-Info "Registered scheduled task '$TaskName' (trigger: at logon)."
Write-Info "  Execute   : $($task.Actions[0].Execute)"
Write-Info "  Arguments : $($task.Actions[0].Arguments)"
Write-Info "  WorkDir   : $($task.Actions[0].WorkingDirectory)"
Write-Info 'Remove it with: powershell -ExecutionPolicy Bypass -File .\windows\install-autostart.ps1 -Remove'