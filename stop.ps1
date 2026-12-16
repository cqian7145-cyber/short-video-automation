$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts\studio-process.ps1')
$root = (Get-Item -LiteralPath $PSScriptRoot).FullName
$launchLock = Enter-StudioLaunchLock -Root $root
try {
    $pidFile = Join-Path $root 'studio.pid'
    if (-not (Test-Path -LiteralPath $pidFile)) {
        Write-Host 'Studio PID file is absent.'
        return
    }
    $record = Read-StudioPidFile -Path $pidFile
    if ($record) {
        Stop-StudioProcessTree -Identity $record.launcher
        Stop-StudioProcessTree -Identity $record.server
    }
    Remove-Item -LiteralPath $pidFile
    Write-Host 'Studio stopped. In-flight Flow jobs may require reconciliation after restarting.'
} finally {
    $launchLock.Dispose()
}
