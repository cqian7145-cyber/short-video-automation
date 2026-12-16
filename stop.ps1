$ErrorActionPreference = 'Stop'
$pidFile = Join-Path $PSScriptRoot 'studio.pid'
if (-not (Test-Path -LiteralPath $pidFile)) { Write-Host 'Studio PID file is absent.'; return }
$studioId = [int](Get-Content -LiteralPath $pidFile)
$studioProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$studioId"
if ($studioProcess -and $studioProcess.CommandLine -notmatch 'uvicorn\s+studio\.api:app') {
    throw 'The saved PID is now used by another process.'
}
if ($studioProcess) {
    Stop-Process -Id $studioId
    Wait-Process -Id $studioId -Timeout 10 -ErrorAction SilentlyContinue
}
Remove-Item -LiteralPath $pidFile
Write-Host 'Studio stopped. In-flight Flow jobs will be flagged for reconciliation on restart.'
