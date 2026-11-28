# Temporarily park the Python test hooks so they cannot overlap a manual test run.
# Usage: powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\hooks_toggle.ps1 -Mode pause|restore|status
# Files are moved (not edited) to docs\checks\hooks-paused with a SHA-256 record and
# restored byte-for-byte. The frontend hook is not touched. Log: docs\checks\hooks-toggle.txt
param([Parameter(Mandatory = $true)][ValidateSet('pause', 'restore', 'status')][string]$Mode)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$hooks = Join-Path $root '.kiro\hooks'
$parked = Join-Path $root 'docs\checks\hooks-paused'
$log = Join-Path $root 'docs\checks\hooks-toggle.txt'
$names = @('ghostshift-engine-check.json', 'ghostshift-persistence-check.json', 'ghostshift-forecast-check.json')
function Say([string]$s) { Add-Content -Path $log -Value ("{0} {1}" -f (Get-Date -Format s), $s) -Encoding utf8 }
New-Item -ItemType Directory -Force -Path $parked | Out-Null
$failed = $false
Say "TOGGLE_START mode=$Mode"
foreach ($n in $names) {
    $live = Join-Path $hooks $n
    $park = Join-Path $parked $n
    $rec = "$park.sha256"
    if ($Mode -eq 'pause') {
        if (Test-Path -LiteralPath $park) { Say "ALREADY_PAUSED $n"; continue }
        if (-not (Test-Path -LiteralPath $live)) { Say "MISSING $n"; $failed = $true; continue }
        $h = (Get-FileHash -LiteralPath $live -Algorithm SHA256).Hash
        Set-Content -LiteralPath $rec -Value $h -Encoding ascii
        Move-Item -LiteralPath $live -Destination $park
        if ((Get-FileHash -LiteralPath $park -Algorithm SHA256).Hash -ne $h) { Say "HASH_MISMATCH $n"; $failed = $true } else { Say "PAUSED $n $h" }
    } elseif ($Mode -eq 'restore') {
        if (-not (Test-Path -LiteralPath $park)) {
            if (Test-Path -LiteralPath $live) { Say "ALREADY_ACTIVE $n" } else { Say "MISSING $n"; $failed = $true }
            continue
        }
        $h = (Get-Content -LiteralPath $rec -Raw).Trim()
        if (Test-Path -LiteralPath $live) { Say "CONFLICT $n live copy exists; parked copy kept"; $failed = $true; continue }
        Move-Item -LiteralPath $park -Destination $live
        if ((Get-FileHash -LiteralPath $live -Algorithm SHA256).Hash -ne $h) { Say "HASH_MISMATCH $n"; $failed = $true }
        else { Remove-Item -LiteralPath $rec; Say "RESTORED $n $h" }
    } else {
        $state = if (Test-Path -LiteralPath $live) { 'active' } elseif (Test-Path -LiteralPath $park) { 'paused' } else { 'missing' }
        Say "STATUS $n $state"
    }
}
$active = @(Get-ChildItem -LiteralPath $hooks -Filter *.json | Select-Object -ExpandProperty Name)
Say ("ACTIVE_HOOKS=" + ($active -join ','))
if ($failed) { Say "TOGGLE_DONE mode=$Mode result=FAILED"; exit 1 }
Say "TOGGLE_DONE mode=$Mode result=OK"
exit 0
