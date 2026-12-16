param([ValidateRange(1,65535)][int]$Port = 8000)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts\studio-process.ps1')

$record = Read-StudioPidFile -Path (Join-Path $PSScriptRoot 'studio.pid')
if (-not $record) {
    Write-Host 'Studio has no active PID record for this checkout.'
    $listeners = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
    if ($listeners.Count -gt 0) {
        $listeners | Select-Object LocalAddress, LocalPort, OwningProcess | Format-Table -AutoSize
    } else {
        Write-Host "No TCP listener was found on port $Port."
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
