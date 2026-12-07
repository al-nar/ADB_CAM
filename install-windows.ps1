$ErrorActionPreference = 'Stop'

if (-not $IsWindows -and $env:OS -ne 'Windows_NT') {
    throw 'This installer is for native Windows. Use install.sh on Linux.'
}

$PythonLauncher = Get-Command py -ErrorAction SilentlyContinue
if (-not $PythonLauncher) {
    throw 'Python 3 was not found. Install Python 3 with the py launcher, then rerun this installer.'
}
try {
    & py -3 -c 'import sys' 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'python launcher failed' }
} catch {
    throw 'Python 3 was not found. Install Python 3 with the py launcher, then rerun this installer.'
}

$Ffmpeg = Get-Command ffmpeg -ErrorAction SilentlyContinue
if (-not $Ffmpeg) {
    throw 'FFmpeg was not found. Install a Windows FFmpeg build with gdigrab and libx264, add it to PATH, then rerun this installer.'
}
$Devices = (& ffmpeg -hide_banner -devices 2>&1 | Out-String)
$Encoders = (& ffmpeg -hide_banner -encoders 2>&1 | Out-String)
if ($Devices -notmatch '\bgdigrab\b' -or $Encoders -notmatch '\blibx264\b') {
    throw 'This FFmpeg build must include gdigrab and libx264 support.'
}

$InstallDir = Join-Path $env:LOCALAPPDATA 'CAM_REC'
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Copy-Item -Force (Join-Path $PSScriptRoot 'record-toggle-win.py') $InstallDir
Copy-Item -Force (Join-Path $PSScriptRoot 'record-toggle.cmd') $InstallDir

$UserPath = [Environment]::GetEnvironmentVariable('Path', 'User')
$PathEntries = @($UserPath -split ';' | Where-Object { $_ })
if (-not ($PathEntries | Where-Object { $_.TrimEnd('\') -ieq $InstallDir.TrimEnd('\') })) {
    $NewPath = (@($PathEntries) + $InstallDir) -join ';'
    [Environment]::SetEnvironmentVariable('Path', $NewPath, 'User')
}

Write-Host "Installed to $InstallDir"
Write-Host 'Open a new terminal, then use: record-toggle start'
Write-Host 'Windows capture records screen video only. Use pause to pause/resume and stop to save.'