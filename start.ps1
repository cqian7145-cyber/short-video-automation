param([switch]$SkipInstall, [switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:PYTHONUTF8='1'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    if (Get-Command py -ErrorAction SilentlyContinue) { & py -3 -m venv .venv }
    else { & python -m venv .venv }
    if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.11 or newer and run again.' }
}
if (-not $SkipInstall) {
    & $python -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Python dependencies could not be installed.' }
    & npm.cmd install --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw 'Install Node.js 22.12+ and run again.' }
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
}
if (-not (Test-Path -LiteralPath 'dist\index.html')) { throw 'Run start.ps1 without -SkipInstall to build the frontend.' }
$pidFile = Join-Path $PSScriptRoot 'studio.pid'
if (Test-Path -LiteralPath $pidFile) {
    $studioId = [int](Get-Content -LiteralPath $pidFile)
    if (Get-Process -Id $studioId -ErrorAction SilentlyContinue) {
        throw 'A Studio PID is still active. Run stop.ps1 before starting another process.'
    }
}
$studioProcess = Start-Process -FilePath $python -ArgumentList '-m','uvicorn','studio.api:app','--host','127.0.0.1','--port','8000' -WorkingDirectory $PSScriptRoot -PassThru -WindowStyle Hidden -RedirectStandardOutput 'studio.out.log' -RedirectStandardError 'studio.err.log'
Set-Content -LiteralPath $pidFile -Value $studioProcess.Id -Encoding Ascii
$ready = $false
for ($retry = 0; $retry -lt 35; $retry += 1) {
    if ($studioProcess.HasExited) { break }
    Start-Sleep -Milliseconds 350
    try {
        $response = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/system' -TimeoutSec 2
        if ($response.worker) { $ready = $true; break }
    } catch {}
}
if (-not $ready) { throw 'Studio did not start. Inspect studio.err.log.' }
Write-Host 'Studio running at http://127.0.0.1:8000'
if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:8000' }
