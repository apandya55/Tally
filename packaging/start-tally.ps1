# Starts Tally on Windows. The first run sets up a private Python inside this
# folder; later runs start straight away. Closing the window stops Tally.
# Set TALLY_NO_BROWSER=1 to start without opening a browser.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$UvVersion = '0.14.0'
# From https://github.com/astral-sh/uv/releases/tag/0.14.0
# The x86_64 build also runs on ARM PCs, and Tally's packages need it there.
$UvSha256 = '4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f'
$UvName = 'uv-x86_64-pc-windows-msvc'

$Root = $PSScriptRoot
$Runtime = Join-Path $Root '.runtime'
$Venv = Join-Path $Root '.venv'
$Python = Join-Path $Venv 'Scripts\python.exe'
$UvDir = Join-Path $Runtime "uv-$UvVersion"
$Uv = Join-Path $UvDir 'uv.exe'
$Marker = Join-Path $Venv '.tally-installed'
$Requirements = Join-Path $Root 'requirements.txt'
# No double quotes in this code: Windows PowerShell drops them.
$Check = 'import platform, sys, venv, ensurepip; sys.exit(0 if (3, 12) <= sys.version_info[:2] <= (3, 14) and platform.machine() == ''AMD64'' else 1)'

function Stop-WithMessage([string]$Message) {
    Write-Host ''
    Write-Host $Message
    exit 1
}

# Runs a program and returns $true if it succeeded. Error output from a program
# must not end this script, so the error preference is relaxed here.
function Invoke-Tool([string]$Exe, [string[]]$Arguments, [switch]$Quiet) {
    $ErrorActionPreference = 'Continue'
    try {
        if ($Quiet) { & $Exe @Arguments *> $null } else { & $Exe @Arguments | Out-Host }
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

function Test-TallyPython([string]$Exe) {
    return (Invoke-Tool $Exe @('-c', $Check) -Quiet)
}

function Find-SystemPython {
    $ErrorActionPreference = 'Continue'
    $candidates = @()
    if (Get-Command py.exe -ErrorAction SilentlyContinue) {
        foreach ($version in '3.12', '3.13', '3.14') {
            try {
                $path = & py.exe "-$version" -c 'import sys; print(sys.executable)' 2>$null
                if ($LASTEXITCODE -eq 0 -and $path) { $candidates += "$path" }
            } catch { }
        }
    }
    foreach ($command in @(Get-Command python.exe -All -ErrorAction SilentlyContinue)) {
        # The WindowsApps entry opens the Microsoft Store instead of running.
        if ($command.Source -notlike '*\WindowsApps\*') { $candidates += $command.Source }
    }
    foreach ($candidate in $candidates) {
        if (Test-TallyPython $candidate) { return $candidate }
    }
    return $null
}

function Get-Uv {
    if (Test-Path -LiteralPath $Uv) { return }
    $archive = Join-Path $Runtime "$UvName.zip"
    Write-Host 'Downloading the setup tool...'
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/astral-sh/uv/releases/download/$UvVersion/$UvName.zip" -OutFile $archive
    } catch {
        Stop-WithMessage 'Tally could not download what it needs. Connect this computer to the internet, then double-click Start Tally again.'
    }
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $UvSha256) {
        Remove-Item -LiteralPath $archive -Force
        Stop-WithMessage 'A downloaded file was damaged or changed, so Tally did not use it. Try again, on another network if you can.'
    }
    try {
        Expand-Archive -LiteralPath $archive -DestinationPath $UvDir -Force
    } catch {
        Stop-WithMessage 'Tally could not unpack the setup tool. Free some disk space, then double-click Start Tally again.'
    }
    Remove-Item -LiteralPath $archive -Force
}

function Install-WithSystemPython {
    $found = Find-SystemPython
    if (-not $found) { return $false }
    Write-Host "Using the Python already on this computer: $found"
    if (-not (Invoke-Tool $found @('-m', 'venv', '--clear', $Venv))) { return $false }
    return (Invoke-Tool $Python @('-m', 'pip', 'install', '--disable-pip-version-check', '--only-binary=:all:', '-r', $Requirements))
}

function Install-WithUv {
    Get-Uv
    Write-Host 'Setting up a private copy of Python inside the Tally folder...'
    if (-not (Invoke-Tool $Uv @('venv', '--clear', '--managed-python', '--python', 'cpython-3.12-windows-x86_64-none', $Venv))) { return $false }
    return (Invoke-Tool $Uv @('pip', 'install', '--python', $Python, '--only-binary', ':all:', '-r', $Requirements))
}

# A private Python is linked by full path, so moving the folder breaks the link.
# Relink it without downloading anything.
function Repair-MovedFolder {
    if (-not ((Test-Path -LiteralPath $Uv) -and (Test-Path -LiteralPath $Marker) -and (Test-Path -LiteralPath (Join-Path $Runtime 'python')))) { return }
    $null = Invoke-Tool $Uv @('venv', '--allow-existing', '--offline', '--managed-python', '--python', 'cpython-3.12-windows-x86_64-none', $Venv) -Quiet
}

function Test-Installed {
    if (-not (Test-Path -LiteralPath $Marker)) { return $false }
    if ((Get-Content -LiteralPath $Marker -Raw).Trim() -ne $Wanted) { return $false }
    return (Test-TallyPython $Python)
}

function Find-FreePort {
    $listening = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners() | ForEach-Object { $_.Port }
    foreach ($port in 8000..8099) {
        if ($listening -contains $port) { continue }
        try {
            $listener = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Loopback, $port)
            $listener.Start()
            $listener.Stop()
            return $port
        } catch { }
    }
    Stop-WithMessage 'Tally could not find a free connection on this computer. Restart the computer and try again.'
}

function Open-Tally([string]$Url) {
    if (-not $env:TALLY_NO_BROWSER) { Start-Process $Url }
}

Write-Host 'Starting Tally. Keep this window open while you use it.'
Set-Location -LiteralPath $Root
[Environment]::CurrentDirectory = $Root

foreach ($needed in 'requirements.txt', 'backend\app.py', 'frontend\out\app.html') {
    if (-not (Test-Path -LiteralPath (Join-Path $Root $needed))) {
        Stop-WithMessage 'Some Tally files are missing. Extract the whole ZIP again, then open Start Tally from the new folder.'
    }
}
if (-not [Environment]::Is64BitOperatingSystem) {
    Stop-WithMessage 'Tally needs a 64-bit version of Windows. Use a newer computer.'
}
try {
    $null = New-Item -ItemType Directory -Path $Runtime -Force
} catch {
    Stop-WithMessage 'Tally cannot write to this folder. Move the whole Tally folder to your Documents folder and try again.'
}

# Only one window per Tally folder. A second one opens the copy already running.
$PortFile = Join-Path $Runtime 'port'
$sha = [Security.Cryptography.SHA256]::Create()
$id = [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($Root.ToLowerInvariant()))).Replace('-', '')
$mutex = New-Object Threading.Mutex($false, "Local\Tally-$id")
try { $first = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $first = $true }
if (-not $first) {
    if (Test-Path -LiteralPath $PortFile) { Open-Tally "http://127.0.0.1:$((Get-Content -LiteralPath $PortFile -Raw).Trim())/app" }
    Write-Host 'Tally is already open in another window. You can close this one.'
    exit 0
}

$server = $null
try {
    Remove-Item -LiteralPath $PortFile -Force -ErrorAction SilentlyContinue
    Remove-Item Env:PYTHONPATH, Env:PYTHONHOME, Env:VIRTUAL_ENV -ErrorAction SilentlyContinue
    $env:PYTHONNOUSERSITE = '1'
    $env:PYTHONUTF8 = '1'
    # Keep everything uv downloads inside this folder, and out of the registry.
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $Runtime 'python'
    $env:UV_CACHE_DIR = Join-Path $Runtime 'cache'
    $env:UV_PYTHON_INSTALL_REGISTRY = '0'
    $env:UV_NO_CONFIG = '1'

    $Wanted = (Get-FileHash -LiteralPath $Requirements -Algorithm SHA256).Hash
    $ready = Test-Installed
    if (-not $ready) {
        Repair-MovedFolder
        $ready = Test-Installed
    }
    if (-not $ready) {
        Write-Host 'First start: Tally is setting itself up. This needs the internet and takes a few minutes.'
        Remove-Item -LiteralPath $Marker -Force -ErrorAction SilentlyContinue
        if (-not (Install-WithSystemPython)) {
            if (-not (Install-WithUv)) {
                Stop-WithMessage 'Setup did not finish. Check the internet connection and free disk space, then double-click Start Tally again.'
            }
        }
        Set-Content -LiteralPath $Marker -Value $Wanted -Encoding ASCII
    }

    $port = Find-FreePort
    $url = "http://127.0.0.1:$port"
    $arguments = "-m uvicorn backend.app:app --app-dir `"$Root`" --host 127.0.0.1 --port $port --log-level warning"
    $server = Start-Process -FilePath $Python -ArgumentList $arguments -NoNewWindow -PassThru

    $clock = [Diagnostics.Stopwatch]::StartNew()
    while ($true) {
        if ($server.HasExited) {
            Stop-WithMessage 'Tally stopped while starting. Restart the computer and try again. If it still fails, send a photo of this window to whoever gave you Tally.'
        }
        try {
            $null = Invoke-WebRequest -UseBasicParsing -Uri "$url/api/health" -TimeoutSec 2
            break
        } catch { }
        if ($clock.Elapsed.TotalSeconds -gt 180) {
            Stop-WithMessage 'Tally took too long to start. Close this window and double-click Start Tally again.'
        }
        Start-Sleep -Milliseconds 300
    }
    Set-Content -LiteralPath $PortFile -Value $port -Encoding ASCII

    Write-Host ''
    Write-Host "Tally is running at $url/app"
    Write-Host 'To stop Tally, close this window.'
    Open-Tally "$url/app"
    $server.WaitForExit()
    Stop-WithMessage 'Tally stopped. Double-click Start Tally to start it again.'
} catch {
    Stop-WithMessage "Tally could not start. Restart the computer and try again. Details: $($_.Exception.Message)"
} finally {
    if ($server -and -not $server.HasExited) { Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue }
    Remove-Item -LiteralPath $PortFile -Force -ErrorAction SilentlyContinue
}
