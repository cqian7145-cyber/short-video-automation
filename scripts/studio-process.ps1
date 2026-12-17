function Enter-StudioLaunchLock {
    param([Parameter(Mandatory)][string]$Root)
    $lockPath = Join-Path $Root '.studio-launch.lock'
    try {
        return [System.IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None')
    } catch [System.IO.IOException] {
        throw 'Another start or stop operation owns the Studio launch lock.'
    }
}

function Get-StudioProcessIdentity {
    param([Parameter(Mandatory)][System.Diagnostics.Process]$Process)
    return [pscustomobject]@{
        id = $Process.Id
        startedUtcTicks = $Process.StartTime.ToUniversalTime().Ticks.ToString()
    }
}

function Find-StudioOwnedProcess {
    param($Identity)
    if (-not $Identity) { return }
    $numericId = 0
    if (-not [int]::TryParse([string]$Identity.id, [ref]$numericId) -or $numericId -lt 1) { return }
    $running = Get-Process -Id $numericId -ErrorAction SilentlyContinue
    if ($running -and $running.StartTime.ToUniversalTime().Ticks.ToString() -eq $Identity.startedUtcTicks) {
        return $running
    }
}

function Read-StudioPidFile {
    param([Parameter(Mandatory)][string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return }
    $raw = (Get-Content -LiteralPath $Path -Raw -Encoding UTF8).Trim()
    $legacyPid = 0
    if ([int]::TryParse($raw, [ref]$legacyPid) -and $legacyPid -gt 0) {
        return [pscustomobject]@{ legacyPid = $legacyPid; launcher = $null; server = $null }
    }
    try {
        $parsed = ConvertFrom-Json -InputObject $raw -ErrorAction Stop
        if (-not $parsed -or -not $parsed.PSObject.Properties['launcher'] -or -not $parsed.PSObject.Properties['server']) {
            throw 'Invalid Studio PID record.'
        }
        return $parsed
    } catch {
        Write-Warning 'Ignoring malformed Studio PID file.'
    }
}

function Stop-StudioProcessTree {
    param($Identity)
    $process = Find-StudioOwnedProcess -Identity $Identity
    if (-not $process) { return }
    # The Windows venv Python redirector can own a separate interpreter process.
    $taskkill = Join-Path $env:SystemRoot 'System32\taskkill.exe'
    $exitCode = (Start-Process -FilePath $taskkill -ArgumentList '/PID', $process.Id, '/T', '/F' -NoNewWindow -PassThru -Wait).ExitCode
    if ($exitCode -ne 0 -and (Find-StudioOwnedProcess -Identity $Identity)) {
        throw "Could not stop Studio process $($process.Id). PID file retained."
    }
    $process.WaitForExit(5000) | Out-Null
    if (Find-StudioOwnedProcess -Identity $Identity) {
        throw "Studio process $($process.Id) has not exited. PID file retained."
    }
}


function Get-StudioReportedHealth {
    param([int]$Port)
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/system" -TimeoutSec 3
        if ($health.PSObject.Properties['worker'] -and $health.PSObject.Properties['flow'] -and $health.PSObject.Properties['root']) {
            return $health
        }
    } catch {
        return
    }
}

function Test-LegacyStudioActive {
    param([int]$LegacyPid)
    if (-not (Get-Process -Id $LegacyPid -ErrorAction SilentlyContinue)) { return $false }
    $legacy = Get-CimInstance Win32_Process -Filter "ProcessId=$LegacyPid" -ErrorAction SilentlyContinue
    return (-not $legacy -or -not $legacy.CommandLine -or $legacy.CommandLine -match 'uvicorn\s+studio\.api:app')
}
