param([ValidateRange(1, 65535)][int]$Port = 8000)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts\studio-process.ps1')

$record = Read-StudioPidFile -Path (Join-Path $PSScriptRoot 'studio.pid')
if (-not $record -or $record.PSObject.Properties['legacyPid']) {
    if ($record) {
        Write-Host "Legacy Studio PID: $($record.legacyPid). Use .\migrate-legacy-studio.ps1 to adopt a verified instance."
    } else {
        Write-Host 'Studio has no active PID record for this checkout.'
    }
    $health = Get-StudioReportedHealth -Port $Port
    if ($health) {
        Write-Host "A Studio health endpoint responded at http://127.0.0.1:$Port. Checkout ownership is unverified."
        [pscustomobject]@{ ProcessId = $health.pid; WorkerHealthy = $health.worker } | Format-List
    }
    return
}
$server = Find-StudioOwnedProcess -Identity $record.server
$launcher = Find-StudioOwnedProcess -Identity $record.launcher
if (-not $server -and -not $launcher) {
    Write-Host 'Studio is stopped. Next startup can clear the stale PID record.'
    return
}

$port = 8000
if ($record.PSObject.Properties['port']) {
    $port = [int]$record.port
}
if ($port -lt 1 -or $port -gt 65535) { throw 'Invalid Studio port in PID record.' }
$baseUrl = "http://127.0.0.1:$port"
Write-Host "Studio process exists for $baseUrl"
try {
    $health = Invoke-RestMethod -Uri "$baseUrl/api/system" -TimeoutSec 3
} catch {
    Write-Warning 'Studio has not responded to its health endpoint.'
    return
}
$matchesInstance = $record.PSObject.Properties['instance'] -and $health.instance -eq $record.instance
$matchesPid = $server -and $health.pid -eq $server.Id
if (-not $matchesInstance -and -not $matchesPid) {
    Write-Warning 'The responding process does not match the recorded Studio instance.'
    return
}

[pscustomobject]@{
    Url = $baseUrl
    ProcessId = $health.pid
    WorkerHealthy = $health.worker
    Phase = $health.worker_status.phase
    LastHeartbeat = $health.worker_status.heartbeat_at
    WorkerError = $health.worker_status.error
} | Format-List
if ($health.queue) { $health.queue | ConvertTo-Json -Compress }
