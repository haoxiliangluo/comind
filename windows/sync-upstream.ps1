<#
.SYNOPSIS
    Absorb new work from the hao-comind development line into the windows branch.

.DESCRIPTION
    The windows branch is a long-lived maintenance branch:

      * hao-comind  = development line (features are written here)
      * windows     = maintenance branch, carries only the Windows layer plus a
                      few cross-platform fixes, and keeps merging hao-comind in

    Running this script after hao-comind advances is the whole adaptation loop:

      1. fetch the fork remote
      2. merge hao-comind into the current branch (plain merge, never rewrites
         history, so the follow-up push is a fast-forward)
      3. rebuild the frontend when the incoming commits touched anything that
         feeds dist/ or index.html
      4. run the test suite
      5. remind you to restart the running app

    Files that usually need a human on conflict: chat_service.py, README.md,
    README_EN.md, .github/workflows/ci.yml, tests/test_*.py, and the
    windows\*.ps1 layer.

.PARAMETER Remote
    Remote that hosts the development branch. Default: fork

.PARAMETER UpstreamBranch
    Development branch to absorb. Default: hao-comind

.PARAMETER SkipBuild
    Do not rebuild the frontend even if the incoming commits changed its inputs.

.PARAMETER SkipTests
    Do not run pytest.

.PARAMETER NoFetch
    Skip the fetch step and merge whatever refs already exist locally.

.PARAMETER VerifyOnly
    Skip fetch and merge and run pi-resource sync, frontend build, and tests
    (for example after manually resolving merge conflicts and committing).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\windows\sync-upstream.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\windows\sync-upstream.ps1 -Remote origin -UpstreamBranch main
#>
[CmdletBinding()]
param(
    [string]$Remote = 'fork',
    [string]$UpstreamBranch = 'hao-comind',
    [switch]$SkipBuild,
    [switch]$SkipTests,
    [switch]$NoFetch,
    [switch]$VerifyOnly
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Write-Info([string]$Message) { Write-Host "[sync] $Message" -ForegroundColor Green }
function Write-Warn([string]$Message) { Write-Host "[sync] $Message" -ForegroundColor Yellow }

$Upstream = "$Remote/$UpstreamBranch"
$Branch = (& git rev-parse --abbrev-ref HEAD).Trim()
Write-Info "branch: $Branch   absorbing: $Upstream"

if ($Branch -ne 'windows') {
    Write-Warn "this is not the windows branch; continuing anyway"
}

if ((& git status --porcelain)) {
    Write-Warn 'working tree is not clean. Commit or stash first.'
    exit 1
}

$touched = @()
$forceBuildAndPi = $false
if ($VerifyOnly) {
    Write-Info 'verify-only mode (-VerifyOnly): skipping fetch and merge'
    & git rev-parse --verify --quiet 'HEAD^2' | Out-Null
    if ($LASTEXITCODE -eq 0) {
        $touched = @(& git diff --name-only 'HEAD^1' 'HEAD')
    }
    else {
        $forceBuildAndPi = $true
    }
}
else {
    if ($NoFetch) {
        Write-Warn 'skipping fetch (-NoFetch)'
    }
    else {
        Write-Info "fetching $Remote ..."
        & git fetch $Remote $UpstreamBranch
        if ($LASTEXITCODE -ne 0) { Write-Warn 'fetch failed'; exit 1 }
    }

    $incoming = @(& git log --oneline "HEAD..$Upstream")
    if ($incoming.Count -eq 0) {
        Write-Info "already up to date with $Upstream"
        exit 0
    }

    Write-Info ("incoming commits: " + $incoming.Count)
    $incoming | Select-Object -First 15 | ForEach-Object { Write-Host ("  " + $_) }
    if ($incoming.Count -gt 15) { Write-Host ("  ... and " + ($incoming.Count - 15) + " more") }

    # What the upstream touched (relative to the merge base, i.e. only their side)
    $touched = @(& git diff --name-only "HEAD...$Upstream")
}

$buildInputs = @($touched | Where-Object { $_ -match '^(web/|simple-mind-map/|vendor/|ai-assistant/|pi-ext/|copy\.js$|index\.html$)' })
$depInputs = @($touched | Where-Object { $_ -match '^windows/requirements' })
$piInputs = @($touched | Where-Object { $_ -match '^(skills/|mcp/|scripts/install_pi_resources\.py$)' })

if (-not $VerifyOnly) {
    Write-Info "merging $Upstream into $Branch ..."
    & git merge --no-edit $Upstream
    if ($LASTEXITCODE -ne 0) {
        $conflicts = @(& git diff --name-only --diff-filter=U)
        Write-Warn 'merge stopped with conflicts:'
        $conflicts | ForEach-Object { Write-Host ("  " + $_) }
        Write-Host ''
        Write-Host 'How to resolve:'
        Write-Host '  * index.html is a build artifact - take either side, the next'
        Write-Host '    build regenerates it:   git checkout --theirs index.html'
        Write-Host '  * everything else: edit the file, then git add it'
        Write-Host '  * finish with:  git commit --no-edit'
        Write-Host '  * then rerun with -VerifyOnly to rebuild, sync pi resources, and test:'
        Write-Host '      powershell -ExecutionPolicy Bypass -File .\windows\sync-upstream.ps1 -VerifyOnly'
        Write-Host '  * to give up:   git merge --abort'
        exit 1
    }

    Write-Info ("merged. HEAD = " + (& git log --oneline -1))
}

if ($depInputs.Count -gt 0) {
    Write-Warn ('windows/requirements*.txt changed (' + ($depInputs -join ', ') + ')')
    Write-Warn 'refresh the virtualenv with: powershell -ExecutionPolicy Bypass -File .\windows\install.ps1'
}

$Python = Join-Path $Root '.venv\Scripts\python.exe'
$PiResourcesScript = Join-Path $Root 'scripts\install_pi_resources.py'
if ($VerifyOnly -or $forceBuildAndPi -or $piInputs.Count -gt 0) {
    if ((Test-Path -LiteralPath $Python) -and (Test-Path -LiteralPath $PiResourcesScript)) {
        Write-Info 'syncing pi resources (skills + MCP bridges) ...'
        $env:PYTHONUTF8 = '1'
        & $Python $PiResourcesScript $Root
        if ($LASTEXITCODE -ne 0) {
            Write-Warn 'pi resources install failed (skills/MCP bridges); continuing.'
        }
    }
    elseif (-not (Test-Path -LiteralPath $Python)) {
        Write-Warn '.venv missing; skipping pi resources sync'
    }
}

if ($SkipBuild) {
    Write-Warn 'frontend build skipped (-SkipBuild)'
}
elseif ($forceBuildAndPi -or $buildInputs.Count -gt 0) {
    if ($buildInputs.Count -gt 0) {
        Write-Info ('frontend rebuild needed, upstream touched: ' + (($buildInputs | Select-Object -First 5) -join ', '))
    }
    else {
        Write-Info 'frontend rebuild needed (-VerifyOnly)'
    }
    $node = Get-Command node -ErrorAction SilentlyContinue
    if (-not $node) {
        Write-Warn 'node not found; run windows\install.ps1 to (re)install the toolchain'
    }
    else {
        Push-Location (Join-Path $Root 'web')
        try {
            & node '--openssl-legacy-provider' './node_modules/@vue/cli-service/bin/vue-cli-service.js' build
            if ($LASTEXITCODE -ne 0) { throw 'frontend build failed' }
            & node '../copy.js'
            if ($LASTEXITCODE -ne 0) { throw 'copy.js failed' }
        }
        finally {
            Pop-Location
        }
        Write-Info 'frontend rebuilt (dist/ + index.html)'
    }
}
else {
    Write-Info 'no frontend input changes; build not needed'
}

# index.html is a tracked build artifact. Fold the rebuilt copy into the merge
# commit, otherwise the working tree stays dirty and the clean-tree guard above
# would block the next sync.
if (& git status --porcelain -- index.html) {
    & git add -- index.html
    & git rev-parse --verify --quiet 'HEAD^2' | Out-Null
    if ($LASTEXITCODE -eq 0) {
        & git commit --amend --no-edit | Out-Null
        Write-Info 'index.html (build artifact) folded into the merge commit'
    }
    else {
        Write-Warn 'index.html changed but HEAD is not a merge commit; commit it manually'
    }
}

if ($SkipTests) {
    Write-Warn 'tests skipped (-SkipTests)'
}
else {
    if (-not (Test-Path $Python)) {
        Write-Warn '.venv missing; run windows\install.ps1 first'
    }
    else {
        Write-Info 'running pytest ...'
        $env:PYTHONUTF8 = '1'
        $env:PYTHONPYCACHEPREFIX = Join-Path $env:TEMP 'comind-sync-pycache'
        $BaseTemp = Join-Path $env:TEMP ('comind-sync-' + [Guid]::NewGuid().ToString('N'))
        & $Python -m pytest tests -p no:cacheprovider --basetemp $BaseTemp -q
        if ($LASTEXITCODE -ne 0) {
            Write-Warn 'pytest failed - fix before pushing'
            exit 1
        }
        Write-Info 'pytest passed'
    }
}

if (Get-NetTCPConnection -State Listen -LocalPort 8789 -ErrorAction SilentlyContinue) {
    Write-Warn 'the old backend is still running; restart it so it serves the merged code'
}

Write-Info 'next steps:'
Write-Host ("  git push " + $Remote + " " + $Branch)
Write-Host '  powershell -ExecutionPolicy Bypass -File .\windows\stop.ps1'
Write-Host '  .\start.cmd -NoBrowser'
