param(
    [switch]$SkipInstall,
    [switch]$NoBrowser,
    [switch]$RebuildVenv,
    [switch]$BuildFrontend,
    [ValidateRange(1, 65535)]
    [int]$Port = 8000
)

$ErrorActionPreference = 'Stop'
$baseUrl = "http://127.0.0.1:$Port"
Set-StrictMode -Version 2.0
. (Join-Path $PSScriptRoot 'scripts\studio-process.ps1')

function Get-ProjectPythonMinor {
    param([string]$Executable)
    if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) { return }
    try {
        $minor = & $Executable -X utf8 -c 'import sys; print(*sys.version_info[:2], sep=chr(46)) if sys.prefix != sys.base_prefix else sys.exit(1)' 2>$null
        if ($LASTEXITCODE -eq 0) { return [string]$minor }
    } catch {
        return
    }
}

function Invoke-StudioTool {
    param([string]$Executable, [string[]]$Arguments, [string]$Failure)
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Failure (exit $LASTEXITCODE)" }
}

if ($SkipInstall -and ($RebuildVenv -or $BuildFrontend)) {
    throw '-SkipInstall cannot be combined with -RebuildVenv or -BuildFrontend.'
}

$root = (Get-Item -LiteralPath $PSScriptRoot).FullName
$launchLock = Enter-StudioLaunchLock -Root $root
$pidFile = Join-Path $root 'studio.pid'
$stderrFile = Join-Path $root 'studio.err.log'
$stdoutFile = Join-Path $root 'studio.out.log'
$launcher = $null
$launcherIdentity = $null
$serverIdentity = $null
$failure = $null
$locationPushed = $false

try {
    Push-Location -LiteralPath $root
    $locationPushed = $true
    $previous = Read-StudioPidFile -Path $pidFile
    if ($previous -and $previous.PSObject.Properties['legacyPid'] -and (Test-LegacyStudioActive $previous.legacyPid)) {
        throw 'Active legacy Studio PID. Run .\status.ps1 and .\migrate-legacy-studio.ps1 before restarting.'
    }
    if ($previous -and ((Find-StudioOwnedProcess $previous.launcher) -or (Find-StudioOwnedProcess $previous.server))) {
        throw 'Studio is already running. Use .\stop.ps1 before restarting.'
    }
    if (Test-Path -LiteralPath $pidFile) { Remove-Item -LiteralPath $pidFile }

    $listeners = [System.Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    if ($listeners | Where-Object { $_.Port -eq $Port -and $_.Address.ToString() -in @('0.0.0.0', '127.0.0.1', '::') }) {
        throw "Port $Port is already in use. Choose an available port with -Port."
    }

    $pythonMinor = (Get-Content -LiteralPath '.python-version' -Encoding UTF8 -Raw).Trim()
    if ($pythonMinor -ne '3.12') { throw 'This release requires .python-version to contain 3.12.' }
    $venv = Join-Path $root '.venv'
    $python = Join-Path $venv 'Scripts\python.exe'
    $currentMinor = Get-ProjectPythonMinor -Executable $python
    $needsVenv = $RebuildVenv -or $currentMinor -ne $pythonMinor

    if ($SkipInstall -and $needsVenv) {
        $detected = if ($currentMinor) { $currentMinor } else { 'unavailable' }
        throw "Project Python is $detected, expected $pythonMinor. Run .\start.ps1 without -SkipInstall to repair it."
    }
    if (-not $SkipInstall) {
        $uv = Get-Command uv -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $uv) { throw 'uv is required. Add the installed uv.exe to PATH and start Studio again.' }
        if ($needsVenv) {
            Invoke-StudioTool $uv.Source @('python', 'install', $pythonMinor) 'uv could not install Python 3.12'
            $managedPython = & $uv.Source python find --managed-python --no-project $pythonMinor
            if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath ([string]$managedPython) -PathType Leaf)) {
                throw 'uv did not return a usable managed Python 3.12 executable.'
            }
            if (Test-Path -LiteralPath $venv) {
                $old = Get-Item -LiteralPath $venv -Force
                $expected = [System.IO.Path]::GetFullPath((Join-Path $root '.venv'))
                if ($old.FullName -ne $expected -or -not $old.PSIsContainer -or ($old.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                    throw 'The project .venv is not a regular local directory. No directory was moved.'
                }
                $backupName = '.venv.backup-' + [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfff') + '-' + [guid]::NewGuid().ToString('N').Substring(0,8)
                Rename-Item -LiteralPath $old.FullName -NewName $backupName
                Write-Host "Previous project environment preserved at $backupName"
            }
            Invoke-StudioTool $uv.Source @('venv', '--python', [string]$managedPython, $venv) 'uv could not create the project virtual environment'
        }
        if ((Get-ProjectPythonMinor -Executable $python) -ne $pythonMinor) {
            throw 'The project virtual environment did not validate as Python 3.12.'
        }
        Invoke-StudioTool $uv.Source @('pip', 'sync', '--python', $python, 'requirements.lock') 'Could not install Studio dependencies'
    }
    Invoke-StudioTool $python @('-X', 'utf8', '-m', 'studio.preflight') 'Studio backend import failed. Read the Python traceback above'

    $index = Join-Path $root 'dist\index.html'
    if ($BuildFrontend -or -not (Test-Path -LiteralPath $index -PathType Leaf)) {
        if ($SkipInstall) { throw 'dist\index.html is missing. Run .\start.ps1 without -SkipInstall to build the frontend.' }
        $npm = Get-Command npm.cmd -CommandType Application -ErrorAction Stop | Select-Object -First 1
        Invoke-StudioTool $npm.Source @('ci', '--no-audit', '--no-fund') 'Frontend dependency installation failed'
        Invoke-StudioTool $npm.Source @('run', 'build') 'Frontend build failed'
    } else {
        Write-Host 'Reusing existing dist\index.html.'
    }
    if (-not (Test-Path -LiteralPath $index -PathType Leaf)) { throw 'The frontend build did not produce dist\index.html.' }

    $instance = [guid]::NewGuid().ToString('N')
    $oldInstance = [Environment]::GetEnvironmentVariable('STUDIO_INSTANCE_ID', 'Process')
    $oldPort = [Environment]::GetEnvironmentVariable('STUDIO_PORT', 'Process')
    try {
        [Environment]::SetEnvironmentVariable('STUDIO_INSTANCE_ID', $instance, 'Process')
        [Environment]::SetEnvironmentVariable('STUDIO_PORT', [string]$Port, 'Process')
        $launcher = Start-Process -FilePath $python -ArgumentList '-u', '-X', 'utf8', '-m', 'uvicorn', 'studio.api:app', '--host', '127.0.0.1', '--port', ([string]$Port) -WorkingDirectory $root -PassThru -WindowStyle Hidden -RedirectStandardOutput $stdoutFile -RedirectStandardError $stderrFile
    } finally {
        [Environment]::SetEnvironmentVariable('STUDIO_INSTANCE_ID', $oldInstance, 'Process')
        [Environment]::SetEnvironmentVariable('STUDIO_PORT', $oldPort, 'Process')
    }
    $launcherIdentity = Get-StudioProcessIdentity -Process $launcher
    $record = [ordered]@{ launcher = $launcherIdentity; server = $null; port = $Port; instance = $instance }
    $record | ConvertTo-Json -Compress -Depth 3 | Set-Content -LiteralPath $pidFile -Encoding Ascii

    $ready = $false
    $clock = [System.Diagnostics.Stopwatch]::StartNew()
    while (-not $launcher.HasExited -and $clock.Elapsed.TotalSeconds -lt 45) {
        try { $health = Invoke-RestMethod -Uri "$baseUrl/api/system" -TimeoutSec 2 -ErrorAction Stop } catch { $health = $null }
        if ($health -and $health.PSObject.Properties['instance'] -and $health.instance -eq $instance -and $health.worker) {
            $server = Get-Process -Id ([int]$health.pid) -ErrorAction Stop
            $serverIdentity = Get-StudioProcessIdentity -Process $server
            $record.server = $serverIdentity
            $record | ConvertTo-Json -Compress -Depth 3 | Set-Content -LiteralPath $pidFile -Encoding Ascii
            $ready = $true
            break
        }
        Start-Sleep -Milliseconds 350
    }
    if (-not $ready) {
        if ($launcher.HasExited) { throw "Studio backend exited with code $($launcher.ExitCode)." }
        throw 'Studio backend did not become ready within 45 seconds.'
    }
} catch {
    $failure = $_
    if ($launcher) {
        try {
            Stop-StudioProcessTree -Identity $launcherIdentity
            Stop-StudioProcessTree -Identity $serverIdentity
            if (Test-Path -LiteralPath $pidFile) { Remove-Item -LiteralPath $pidFile }
        } catch {
            Write-Warning $_.Exception.Message
        }
        Write-Host "Backend stderr: $stderrFile"
        if (Test-Path -LiteralPath $stderrFile) {
            Get-Content -LiteralPath $stderrFile -Encoding UTF8 -Tail 60
        }
        Write-Host "Backend stdout: $stdoutFile"
    }
} finally {
    if ($locationPushed) { Pop-Location }
    $launchLock.Dispose()
}
if ($failure) { throw $failure }

Write-Host "Studio running at $baseUrl"
if (-not $NoBrowser) { Start-Process $baseUrl }
