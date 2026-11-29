param(
    [switch]$NoLaunch
)

$Root = Split-Path -Parent (Split-Path -Parent $PSCommandPath)
$ScriptsDir = Split-Path $PSCommandPath
& (Join-Path $ScriptsDir 'install.ps1') -NoLaunch:$NoLaunch
