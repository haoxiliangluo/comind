param(
    [switch]$NoLaunch
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent (Split-Path -Parent $PSCommandPath)
# requirements.txt ships next to this script (windows\), not at the repo root.
$ScriptsDir = Split-Path $PSCommandPath
Set-Location $Root

function Write-Info([string]$Message) {
    Write-Host "[install] $Message" -ForegroundColor Green
}

function Write-Warn([string]$Message) {
    Write-Host "[install] $Message" -ForegroundColor Yellow
}

function Fail([string]$Message) {
    throw "[install] $Message"
}

function Get-CommandPath([string]$Name) {
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }
    return $null
}

function Resolve-Executable([string[]]$Candidates) {
    foreach ($candidate in $Candidates) {
        if ($candidate -and (Test-Path $candidate)) {
            return $candidate
        }
    }
    return $null
}

function Get-ListeningPid([string]$Port) {
    $listeners = netstat -ano | Select-String 'LISTENING'
    foreach ($line in $listeners) {
        $parts = $line.ToString().Trim() -split '\s+'
        if ($parts.Length -ge 5 -and $parts[1] -match ":$Port$") {
            return $parts[-1]
        }
    }
    return $null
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
    Fail 'No writable data directory was found.'
}

function Find-CommandOrFallback([string]$Name, [string[]]$Fallbacks) {
    $path = Get-CommandPath $Name
    if ($path) {
        return $path
    }
    return (Resolve-Executable $Fallbacks)
}

function Ensure-Command([string]$Name, [string]$WingetId, [string]$DisplayName, [string[]]$Fallbacks) {
    $path = Find-CommandOrFallback $Name $Fallbacks
    if ($path) {
        return $path
    }
    $winget = Get-CommandPath 'winget'
    if ($winget) {
        Write-Info "$DisplayName not found, installing via winget: $WingetId"
        & winget install --id $WingetId -e --accept-package-agreements --accept-source-agreements | Out-Host
        $path = Find-CommandOrFallback $Name $Fallbacks
        if ($path) {
            return $path
        }
    }
    Fail "$DisplayName is required. Install it manually, or make winget available and rerun this script."
}

$env:PYTHONUTF8 = '1'
$PythonFallbacks = @(
    "$env:LocalAppData\Programs\Python\Python312\python.exe",
    "$env:LocalAppData\Programs\Python\Python313\python.exe",
    "$env:ProgramFiles\Python312\python.exe",
    "$env:ProgramFiles\Python313\python.exe"
)
$Python = Find-CommandOrFallback 'python' $PythonFallbacks
if (-not $Python) {
    $Python = Find-CommandOrFallback 'py' @()
}
if (-not $Python) {
    $Python = Ensure-Command 'python' 'Python.Python.3.12' 'Python' $PythonFallbacks
}

$Node = Ensure-Command 'node' 'OpenJS.NodeJS.LTS' 'Node.js' @(
    "$env:ProgramFiles\nodejs\node.exe",
    "${env:ProgramFiles(x86)}\nodejs\node.exe",
    "$env:LocalAppData\Programs\nodejs\node.exe"
)
$Npm = Resolve-Executable @(
    (Join-Path (Split-Path $Node) 'npm.cmd'),
    (Join-Path $env:APPDATA 'npm\npm.cmd'),
    (Join-Path (Split-Path $Node) 'npm'),
    (Join-Path (Split-Path $Node) 'npm.ps1')
)
if (-not $Npm) {
    $Npm = Get-CommandPath 'npm'
}
if (-not $Npm) {
    Fail 'npm is required but was not found.'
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
$MapRoot = if ($env:SMM_MAP_DIR) {
    $env:SMM_MAP_DIR
} else {
    Get-WritableDirectory @(
        (Join-Path $HOME 'comind-maps'),
        (Join-Path $DataRoot 'maps')
    )
}
$SessionRoot = Join-Path $DataRoot 'chat-sessions'
New-Item -ItemType Directory -Force -Path $DataRoot | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $DataRoot 'private') | Out-Null
New-Item -ItemType Directory -Force -Path $SessionRoot | Out-Null
New-Item -ItemType Directory -Force -Path $MapRoot | Out-Null

$Venv = Join-Path $Root '.venv'
$VenvPython = Join-Path $Venv 'Scripts\python.exe'
if (-not (Test-Path $VenvPython)) {
    Write-Info 'Creating virtual environment...'
    & $Python -m venv $Venv
    if ($LASTEXITCODE -ne 0) { Fail 'python -m venv failed.' }
}

Write-Info 'Installing backend dependencies...'
# Prefer windows\requirements.txt; fall back to the repo root for older layouts.
$Requirements = @(
    (Join-Path $ScriptsDir 'requirements.txt'),
    (Join-Path $Root 'requirements.txt')
) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (-not $Requirements) {
    Fail 'requirements.txt not found. Expected windows\requirements.txt.'
}
& $VenvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { Fail 'pip upgrade failed.' }
& $VenvPython -m pip install -r $Requirements
if ($LASTEXITCODE -ne 0) { Fail 'pip install requirements failed.' }
$DevRequirements = @(
    (Join-Path $ScriptsDir 'requirements-dev.txt'),
    (Join-Path $Root 'requirements-dev.txt')
) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if ($DevRequirements) {
    & $VenvPython -m pip install -r $DevRequirements
    if ($LASTEXITCODE -ne 0) { Fail 'pip install dev requirements failed.' }
}

$PiRuntime = Join-Path $DataRoot 'pi-runtime'
$LocalPi = Join-Path $PiRuntime 'node_modules\.bin\pi.cmd'
Write-Info "Installing pi coding agent into $PiRuntime..."
& $Npm install --prefix $PiRuntime --no-audit --fund=false @earendil-works/pi-coding-agent | Out-Host
if ($LASTEXITCODE -ne 0) { Fail 'npm install pi-coding-agent failed.' }
if (-not (Test-Path $LocalPi)) {
    Fail "pi command was not installed at $LocalPi"
}
$env:PI_BIN = $LocalPi

$PiResourcesScript = Join-Path $Root 'scripts\install_pi_resources.py'
if (Test-Path -LiteralPath $PiResourcesScript) {
    & $VenvPython $PiResourcesScript $Root
    if ($LASTEXITCODE -ne 0) {
        Write-Warn 'pi resources install failed (skills/MCP bridges); continuing.'
    }
}

Write-Info 'Building web assets...'
$SimpleMindMapDir = Join-Path $Root 'simple-mind-map'
if (Test-Path (Join-Path $SimpleMindMapDir 'package-lock.json')) {
    Push-Location $SimpleMindMapDir
    try {
        & $Npm ci --omit=dev --no-audit --fund=false
        if ($LASTEXITCODE -ne 0) { Fail 'simple-mind-map npm ci failed.' }
    }
    finally {
        Pop-Location
    }
}
Push-Location (Join-Path $Root 'web')
try {
    if (Test-Path (Join-Path $Root 'web\package-lock.json')) {
        & $Npm ci --no-audit --fund=false
    } else {
        & $Npm install --no-audit --fund=false
    }
    if ($LASTEXITCODE -ne 0) { Fail 'web npm install/ci failed.' }
    & $Npm run build
    if ($LASTEXITCODE -ne 0) { Fail 'web npm run build failed.' }
}
finally {
    Pop-Location
}

if ($NoLaunch) {
    Write-Info 'Build completed. No backend launched because -NoLaunch was set.'
    exit 0
}

& (Join-Path $ScriptsDir 'start.ps1') -NoBrowser
if ($LASTEXITCODE -ne 0) {
    Fail 'Failed to start backend via windows\start.ps1.'
}
Write-Info 'Deployment complete.'
