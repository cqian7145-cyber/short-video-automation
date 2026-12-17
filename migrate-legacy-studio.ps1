[CmdletBinding(SupportsShouldProcess)]
param([ValidateRange(1, 65535)][int]$Port = 8000)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts\studio-process.ps1')
$root = (Get-Item -LiteralPath $PSScriptRoot).FullName
$file = Join-Path $root 'studio.pid'
$lock = Enter-StudioLaunchLock -Root $root
try {
    $record = Read-StudioPidFile -Path $file
    if (-not $record -or -not $record.PSObject.Properties['legacyPid']) {
        Write-Host 'No legacy Studio PID record to migrate.'
        return
    }
    $legacyPid = $record.legacyPid
    $legacy = Get-CimInstance Win32_Process -Filter "ProcessId=$legacyPid"
    if (-not $legacy) {
        if ($PSCmdlet.ShouldProcess($file, 'Remove a stale legacy PID record')) {
            Remove-Item -LiteralPath $file
        }
        return
    }
    $python = Join-Path $root '.venv\Scripts\python.exe'
    $expectedCommand = "(?i)^\s*""?" + [regex]::Escape($python) + '(?:"|\s)'
    if (($legacy.ExecutablePath -ne $python -and $legacy.CommandLine -notmatch $expectedCommand) -or
        $legacy.CommandLine -notmatch 'uvicorn\s+studio\.api:app(?:\s|$)') {
        throw 'Legacy PID cannot be verified against the Python executable and command for this checkout.'
    }
    $health = Get-StudioReportedHealth -Port $Port
    if (-not $health) { throw 'The expected port has no readable Studio health endpoint.' }
    $owners = @(Get-NetTCPConnection -State Listen -LocalPort $Port |
        Where-Object { $_.LocalAddress -eq '127.0.0.1' } |
        Select-Object -ExpandProperty OwningProcess -Unique)
    if ($owners.Count -ne 1) { throw 'Could not verify one loopback listener for Studio.' }
    $serverId = [int]$owners[0]
    if ($health.PSObject.Properties['pid'] -and $serverId -ne $health.pid) {
        throw 'The health endpoint PID and loopback listener PID differ.'
    }
    if ($serverId -ne $legacyPid) {
        $child = Get-CimInstance Win32_Process -Filter "ProcessId=$serverId"
        if (-not $child -or $child.ParentProcessId -ne $legacyPid) {
            throw 'The port listener is outside the legacy Studio process tree.'
        }
    }
    $launcher = Get-StudioProcessIdentity (Get-Process -Id $legacyPid)
    $server = Get-StudioProcessIdentity (Get-Process -Id $serverId)
    if (-not (Find-StudioOwnedProcess $launcher) -or -not (Find-StudioOwnedProcess $server)) {
        throw 'Legacy Studio exited during verification.'
    }
    if ($PSCmdlet.ShouldProcess("Studio launcher $legacyPid and server $serverId on port $Port", 'Adopt legacy PID record')) {
        $next = [ordered]@{ launcher = $launcher; server = $server; port = $Port }
        $temp = Join-Path $root ("studio.pid.migrate-" + [guid]::NewGuid().ToString('N'))
        try {
            $next | ConvertTo-Json -Compress -Depth 3 | Set-Content -LiteralPath $temp -Encoding Ascii
            [System.IO.File]::Replace($temp, $file, [NullString]::Value)
        } finally {
            if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp }
        }
        Write-Host 'Legacy Studio adopted. Use .\status.ps1 or .\stop.ps1.'
    }
} finally {
    $lock.Dispose()
}
