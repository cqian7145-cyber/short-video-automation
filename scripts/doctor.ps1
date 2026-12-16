$ErrorActionPreference = 'Stop'
$PSVersionTable | Select-Object PSVersion, PSEdition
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
