param([ValidateRange(1,65535)][int]$Port = 8000)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts\studio-process.ps1')

$root = (Get-Item -LiteralPath $PSScriptRoot).FullName
$lock = Enter-StudioLaunchLock -Root $root
$pidFile = Join-Path $root 'studio.pid'
$temporary = $null
try {
    if (-not (Test-Path -LiteralPath $pidFile -PathType Leaf)) { throw 'No legacy Studio PID file found.' }
    $legacy = 0
    $text = (Get-Content -LiteralPath $pidFile -Raw -Encoding UTF8).Trim()
    if (-not [int]::TryParse($text, [ref]$legacy) -or $legacy -le 0) {
        throw 'The PID record is not a legacy numeric PID. Nothing was changed.'
    }

    $launchProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$legacy"
    if (-not $launchProcess -or $launchProcess.CommandLine -notmatch 'uvicorn\s+studio\.api:app') {
        throw 'The old PID cannot be identified as a live Studio launcher. Nothing was changed.'
    }
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/system" -TimeoutSec 3
    $serverId = 0
    if (-not [int]::TryParse([string]$health.pid, [ref]$serverId) -or $serverId -le 0) {
        throw 'The API did not identify the Studio server PID. Nothing was changed.'
    }
    $serverInfo = Get-CimInstance Win32_Process -Filter "ProcessId=$serverId"
    $listener = @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue |
                   Where-Object { $_.LocalAddress -eq '127.0.0.1' -and $_.OwningProcess -eq $serverId })
    $expectedExe = Join-Path $root '.venv\Scripts\python.exe'
    $sameCheckout = ($health.checkout -and $health.checkout -eq $root) -or
                    ($launchProcess.ExecutablePath -and $launchProcess.ExecutablePath -eq $expectedExe)
    if (-not $serverInfo -or $serverInfo.CommandLine -notmatch 'uvicorn\s+studio\.api:app' -or
        ($serverId -ne $legacy -and $serverInfo.ParentProcessId -ne $legacy) -or
        -not $listener -or -not $sameCheckout) {
        throw 'Listener, process ancestry and checkout could not all be verified. Nothing was changed.'
    }

    $launcher = Get-Process -Id $legacy
    $server = Get-Process -Id $serverId
    $record = [ordered]@{
        launcher = Get-StudioProcessIdentity $launcher
        server = Get-StudioProcessIdentity $server
        port = $Port
        instance = $health.instance
    }
    $suffix = [guid]::NewGuid().ToString('N')
    $temporary = Join-Path $root "studio.repair-$suffix.pid"
    $backup = Join-Path $root "studio.legacy-$suffix.pid"
    $record | ConvertTo-Json -Depth 3 -Compress | Set-Content -LiteralPath $temporary -Encoding Ascii
    [IO.File]::Replace($temporary, $pidFile, $backup)
    Write-Host "Studio PID record migrated. Backup: $backup"
} finally {
    if ($temporary -and (Test-Path -LiteralPath $temporary)) { Remove-Item -LiteralPath $temporary }
    $lock.Dispose()
}
