# verify_fresh_setup.ps1 - task 20.4 (Requirements 20.16, 19.5, 19.6, 19.9, 19.15; DDR-11).
# Scripts the documented one-time Windows setup in a clean project copy, launches with
# python app.py, waits for /api/health, reads history, restarts, and confirms history persists.
# Browser opening is not observable here and is recorded as pending manual confirmation.
# Usage:
#   powershell.exe -NoProfile -ExecutionPolicy Bypass -File <copy>\scripts\verify_fresh_setup.ps1 -ProjectRoot <copy>
# The development workspace is refused unless -AllowDevWorkspace is given.
param(
    [Parameter(Mandatory = $true)][string]$ProjectRoot,
    [int]$Port = 8765,
    [switch]$SkipSetup,
    [string]$LogPath = '',
    [int]$TimeoutSeconds = 120,
    [switch]$AllowDevWorkspace
)
$ErrorActionPreference = 'Stop'
$DevWorkspace = 'C:\Contests\Ghostshift'
$root = (Resolve-Path -LiteralPath $ProjectRoot).Path.TrimEnd('\')
if (-not $LogPath) { $LogPath = Join-Path $root 'docs\checks\verify-fresh-setup.txt' }
$checks = Split-Path $LogPath
New-Item -ItemType Directory -Force $checks | Out-Null
Set-Content -LiteralPath $LogPath -Value ('VERIFY_START root=' + $root + ' port=' + $Port) -Encoding UTF8
function Log([string]$Message) {
    $line = (Get-Date -Format s) + ' ' + $Message
    Add-Content -LiteralPath $LogPath -Value $line -Encoding UTF8
    Write-Host $line
}
if (($root -ieq $DevWorkspace) -and -not $AllowDevWorkspace) {
    Log 'RESULT=FAIL reason=refused-dev-workspace (pass a clean project copy as -ProjectRoot)'
    exit 1
}
$base = 'http://127.0.0.1:' + $Port
$StopTimeoutSeconds = 30
$script:started = New-Object System.Collections.ArrayList
$script:stoppedIds = @{}
$script:cleanupErrors = New-Object System.Collections.ArrayList

# Runs one command through cmd.exe so native stderr never becomes a PowerShell error; logs its exit code.
function Invoke-Step([string]$Name, [string]$CommandLine, [string]$Dir) {
    $out = Join-Path $checks ('verify-step-' + $Name + '.txt')
    Push-Location -LiteralPath $Dir
    try {
        & cmd.exe /c ($CommandLine + ' > ' + $out + ' 2>&1')
        $code = $LASTEXITCODE
    } finally { Pop-Location }
    Log ('STEP ' + $Name + ' EXIT=' + $code + ' command=[' + $CommandLine + '] dir=' + $Dir + ' output=' + $out)
    if ($code -ne 0) { throw ('step ' + $Name + ' failed with exit ' + $code) }
}
function Test-PortFree {
    $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Parse('127.0.0.1'), $Port)
    try { $listener.Start(); $listener.Stop(); return $true } catch { return $false }
}
function Wait-PortFree {
    for ($i = 0; $i -lt $StopTimeoutSeconds; $i++) { if (Test-PortFree) { return $true }; Start-Sleep -Seconds 1 }
    return (Test-PortFree)
}
function Wait-Health($Proc) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if ($Proc.HasExited) { throw ('app.py exited with code ' + $Proc.ExitCode + ' before /api/health answered') }
        try {
            $r = Invoke-WebRequest -UseBasicParsing -Uri ($base + '/api/health') -TimeoutSec 2
            if ($r.StatusCode -eq 200) { return }
        } catch { }
        Start-Sleep -Seconds 1
    }
    throw ('/api/health did not answer 200 within ' + $TimeoutSeconds + ' s')
}
function Get-HistoryState {
    $h = Invoke-RestMethod -Uri ($base + '/api/history?window=5') -TimeoutSec 5
    return @{ used = [int]$h.used_count; ids = (@($h.run_ids) -join ',') }
}
function Start-App([string]$Tag) {
    $env:GHOSTSHIFT_PORT = [string]$Port
    $so = Join-Path $checks ('verify-launch-' + $Tag + '-stdout.txt')
    $se = Join-Path $checks ('verify-launch-' + $Tag + '-stderr.txt')
    # Normal launch: python app.py hands off to the project .venv interpreter.
    $p = Start-Process -FilePath 'python' -ArgumentList 'app.py' -WorkingDirectory $root -RedirectStandardOutput $so -RedirectStandardError $se -WindowStyle Hidden -PassThru
    $null = $p.Handle
    Log ('LAUNCH ' + $Tag + ' command=[python app.py] pid=' + $p.Id + ' stdout=' + $so + ' stderr=' + $se)
    return $p
}
# Stops only the process tree this script started (the recorded PID and its children).
# Returns an empty string on confirmed shutdown, otherwise the problems found. Never throws,
# so a cleanup failure cannot replace an earlier setup or verification error.
function Stop-AppTree($Proc, [string]$Tag) {
    if ($null -eq $Proc) { return '' }
    $problems = @()
    $script:stoppedIds[$Proc.Id] = $true
    try {
        if (-not $Proc.HasExited) {
            & cmd.exe /c ('taskkill /PID ' + $Proc.Id + ' /T /F > nul 2>&1')
            $tk = $LASTEXITCODE
            Log ('TASKKILL launch=' + $Tag + ' pid=' + $Proc.Id + ' EXIT=' + $tk)
            # 128 = process not found; acceptable only if the process has in fact exited (checked below).
            if (($tk -ne 0) -and ($tk -ne 128)) { $problems += ('taskkill exit ' + $tk + ' for pid ' + $Proc.Id) }
        } else {
            Log ('TASKKILL not needed launch=' + $Tag + ' pid=' + $Proc.Id + ' already exited code=' + $Proc.ExitCode)
        }
        if (-not $Proc.WaitForExit($StopTimeoutSeconds * 1000)) { $problems += ('pid ' + $Proc.Id + ' did not exit within ' + $StopTimeoutSeconds + ' s') }
        if (-not (Wait-PortFree)) { $problems += ('port ' + $Port + ' still in use ' + $StopTimeoutSeconds + ' s after stopping launch ' + $Tag) }
    } catch {
        $problems += ('shutdown error for pid ' + $Proc.Id + ': ' + $_.Exception.Message)
    }
    if ($problems.Count -eq 0) { Log ('STOP_OK launch=' + $Tag + ' pid=' + $Proc.Id + ' exited=True port_free=True'); return '' }
    $msg = ($problems -join '; ')
    Log ('STOP_FAIL launch=' + $Tag + ' ' + $msg)
    return $msg
}

function Invoke-Launch([string]$Tag) {
    $p = Start-App $Tag
    [void]$script:started.Add($p)
    try {
        Wait-Health $p
        Log ('HEALTH_OK launch=' + $Tag + ' url=' + $base + '/api/health')
        $h = Get-HistoryState
        Log ('HISTORY launch=' + $Tag + ' used_count=' + $h.used + ' run_ids=' + $h.ids)
        Log ('BROWSER_OPEN=pending-manual-confirmation launch=' + $Tag + ' (app.py calls webbrowser.open after /api/health; not observable from this script)')
        return $h
    } finally {
        $err = Stop-AppTree $p $Tag
        if ($err) { [void]$script:cleanupErrors.Add('launch ' + $Tag + ': ' + $err) }
    }
}

$result = 'FAIL'
$reason = ''
try {
    Log ('PYTHON_ON_PATH ' + (Get-Command python).Source)
    Invoke-Step 'prereq-python' 'python --version' $root
    Invoke-Step 'prereq-node' 'node --version' $root
    Invoke-Step 'prereq-npm' 'npm --version' $root
    if ($SkipSetup) { Log 'SETUP skipped (-SkipSetup)' } else {
        # The exact one-time setup commands printed by app.py (SETUP_COMMANDS).
        Invoke-Step 'setup-venv' 'python -m venv .venv' $root
        Invoke-Step 'setup-pip' '.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock.txt' $root
        Invoke-Step 'setup-npm-ci' 'cd frontend && npm ci' $root
        Invoke-Step 'setup-npm-build' 'cd frontend && npm run build' $root
    }
    if (-not (Test-Path -LiteralPath (Join-Path $root 'frontend\dist\index.html'))) { throw 'frontend\dist\index.html is missing after setup' }
    if (-not (Test-PortFree)) { throw ('port ' + $Port + ' is already in use before launch') }
    $db = Join-Path $root 'data\ghostshift.sqlite3'
    if (Test-Path -LiteralPath $db) { Log ('SEED skipped: existing database ' + $db + ' is left untouched') } else {
        Invoke-Step 'seed-history' '.venv\Scripts\python.exe scripts\generate_production_history.py --count 2 --seed-base 1' $root
    }
    $h1 = Invoke-Launch '1'
    if ($script:cleanupErrors.Count -gt 0) { throw 'shutdown of launch 1 was not confirmed (see CLEANUP_ERRORS)' }
    if ($h1.used -lt 1) { throw 'history is empty on launch 1' }
    $h2 = Invoke-Launch '2'
    if ($script:cleanupErrors.Count -gt 0) { throw 'shutdown of launch 2 was not confirmed (see CLEANUP_ERRORS)' }
    if (($h2.used -ne $h1.used) -or ($h2.ids -ne $h1.ids)) {
        throw ('history changed across restart: launch1 used=' + $h1.used + ' ids=' + $h1.ids + '; launch2 used=' + $h2.used + ' ids=' + $h2.ids)
    }
    Log ('PERSISTED used_count=' + $h2.used + ' run_ids=' + $h2.ids)
    $result = 'PASS'
} catch {
    $reason = $_.Exception.Message
} finally {
    foreach ($p in $script:started) {
        if (-not $script:stoppedIds.ContainsKey($p.Id)) {
            $err = Stop-AppTree $p 'final'
            if ($err) { [void]$script:cleanupErrors.Add('final: ' + $err) }
        }
    }
    $alive = @($script:started | Where-Object { -not $_.HasExited }).Count
    if ($alive -gt 0) { [void]$script:cleanupErrors.Add('final: ' + $alive + ' started process(es) still running') }
    if (-not (Test-PortFree)) { [void]$script:cleanupErrors.Add('final: port ' + $Port + ' not free at exit') }
    Log ('CLEANUP started=' + $script:started.Count + ' still_alive=' + $alive + ' cleanup_errors=' + $script:cleanupErrors.Count)
}
# PASS only after every launch passed and final shutdown is confirmed.
if (($result -eq 'PASS') -and ($script:cleanupErrors.Count -eq 0)) { Log 'RESULT=PASS'; exit 0 }
$parts = @()
if ($reason) { $parts += $reason }
if ($script:cleanupErrors.Count -gt 0) { $parts += ('CLEANUP_ERRORS: ' + ($script:cleanupErrors -join '; ')) }
Log ('RESULT=FAIL reason=' + ($parts -join ' | '))
exit 1
