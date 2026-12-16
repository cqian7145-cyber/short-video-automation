$ErrorActionPreference = 'Stop'
$PSVersionTable | Select-Object PSVersion, PSEdition
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$versionFile = Join-Path $root '.python-version'
if (Test-Path -LiteralPath $versionFile) {
    Write-Host ('Expected Studio Python: ' + (Get-Content -LiteralPath $versionFile -Encoding UTF8 -Raw).Trim())
}
if (Test-Path -LiteralPath $python) {
    & $python --version
} else {
    Write-Host 'Studio .venv is absent.'
}
foreach ($commandName in 'py','python','node','npm.cmd','uv','ffmpeg','ffprobe','gflow-cli','gflow') {
    $tool = Get-Command $commandName -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($tool) {
        Write-Host ("{0}  {1}" -f $commandName, $tool.Source)
    } else { Write-Host ("{0}  unavailable" -f $commandName) }
}
$flowSource = 'D:\AI-Tools\gflow-cli'
if (Test-Path -LiteralPath $flowSource) {
    Get-ChildItem -LiteralPath $flowSource -Name | Sort-Object
}
Write-Host 'Open Settings in the running app for sanitized Flow version, authentication, balance, and capabilities.'
