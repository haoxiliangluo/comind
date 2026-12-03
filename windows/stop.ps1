$ErrorActionPreference = 'Stop'

function Write-Info([string]$Message) {
    Write-Host "[comind] $Message" -ForegroundColor Green
}

function Write-Warn([string]$Message) {
    Write-Host "[comind] $Message" -ForegroundColor Yellow
}

function Stop-CoMindTree([int]$TargetPid) {
    $proc = Get-Process -Id $TargetPid -ErrorAction SilentlyContinue
    if (-not $proc) {
        return $false
    }
    if ($proc.ProcessName -notin @('python', 'CoMind')) {
        Write-Warn "Skipping PID $TargetPid ($($proc.ProcessName)): not a CoMind process."
        return $false
    }
    & taskkill /PID $TargetPid /T /F 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Stop-Process -Id $TargetPid -Force -ErrorAction SilentlyContinue
    }
    Write-Info "Stopped backend process $TargetPid"
    return $true
}

function Get-WritableDirectory([string[]]$Candidates) {
    foreach ($candidate in $Candidates) {
        if (-not $candidate) {
            continue
        }
        try {
            New-Item -ItemType Directory -Force -Path $candidate -ErrorAction Stop | Out-Null
            $probe = Join-Path $candidate '.write-test'
            Set-Content -Path $probe -Value 'ok' -Encoding UTF8 -ErrorAction Stop
            Remove-Item -Path $probe -Force -ErrorAction Stop
            return $candidate
        }
        catch {
        }
    }
    return (Join-Path $env:TEMP 'CoMind')
}

$DataRoot = if ($env:SMM_DATA_DIR) {
    $env:SMM_DATA_DIR
} else {
    Get-WritableDirectory @(
        (Join-Path $env:LOCALAPPDATA 'CoMind'),
        (Join-Path $HOME '.comind'),
        (Join-Path $env:TEMP 'CoMind')
    )
}

$PidFile = Join-Path $DataRoot 'comind.pid'
$Stopped = $false
if (Test-Path $PidFile) {
    try {
        $TargetPid = [int](Get-Content $PidFile -ErrorAction Stop | Select-Object -First 1)
        if (Stop-CoMindTree $TargetPid) {
            $Stopped = $true
        }
    }
    catch {
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
}

$Port = if ($env:SMM_PORT) { $env:SMM_PORT } else { '8789' }
$Listeners = netstat -ano | Select-String 'LISTENING'
foreach ($line in $Listeners) {
    $parts = $line.ToString().Trim() -split '\s+'
    if ($parts.Length -ge 5 -and $parts[1] -match ":$Port$") {
        $TargetPid = [int]$parts[-1]
        if (Stop-CoMindTree $TargetPid) {
            $Stopped = $true
        }
    }
}

if (-not $Stopped) {
    Write-Info 'No CoMind backend process was running.'
}
