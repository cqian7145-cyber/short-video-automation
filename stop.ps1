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
    if ($record -and $record.PSObject.Properties['legacyPid'] -and (Test-LegacyStudioActive $record.legacyPid)) {
        throw 'The active legacy Studio PID requires verified migration. Run .\migrate-legacy-studio.ps1 first.'
    }
    if ($record) {
        Stop-StudioProcessTree -Identity $record.launcher
        Stop-StudioProcessTree -Identity $record.server
    }
    Remove-Item -LiteralPath $pidFile
    Write-Host 'Studio stopped. In-flight Flow jobs may require reconciliation after restarting.'
} finally {
    $launchLock.Dispose()
}
