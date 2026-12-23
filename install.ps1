# Installs dictate for you alone, in %LOCALAPPDATA%\dictate. Needs no administrator rights.
#   powershell -ExecutionPolicy Bypass -File install.ps1          (add -Cpu to skip the NVIDIA version)
# Run it again to update, or to restart after a change in config.ini. Files that are already there are not downloaded
# again, and your config.ini, vocab.txt and fixes.txt are kept.
param([switch]$Cpu)
$ErrorActionPreference = "Stop"
$dir = Join-Path $env:LOCALAPPDATA "dictate"
$bin = Join-Path $dir "bin"
$release = "https://github.com/ggml-org/whisper.cpp/releases/download/b5907"
$models = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main"

function Get-File($url, $sha256, $out) {
    function Test-Sum($path) { (Test-Path $path) -and (Get-FileHash $path -Algorithm SHA256).Hash -eq $sha256 }
    if (Test-Sum $out) { return }
    $part = "$out.part"
    if (-not (Test-Sum $part)) {
        Write-Host "Downloading $(Split-Path $out -Leaf)"
        curl.exe -L --fail --retry 3 --progress-bar -C - -o $part $url      # -C -: carries on where it stopped
        if ($LASTEXITCODE) { throw "The download failed ($url). Run install.ps1 again to continue it." }
        if (-not (Test-Sum $part)) {
            Remove-Item $part
            throw "$url is not the file I expected (wrong checksum), so it was deleted."
        }
    }
    Move-Item $part $out -Force
}

function Find-Python {
    # The Microsoft Store version is no use here: Windows redirects what it writes to AppData.
    $check = "import sys, tkinter; print(sys.executable if sys.version_info >= (3, 10) and 'WindowsApps' not in sys.base_prefix else '')"
    foreach ($command in "py", "python") {
        if (Get-Command $command -ErrorAction SilentlyContinue) {
            try { $found = & $command -c $check } catch { $found = "" }
            if ($found) { return $found }
        }
    }
    throw "Python 3.10 or newer is needed. Get it from python.org, or with: winget install Python.Python.3.13 (then open a new terminal)."
}

function Stop-Dictate {
    if ($task) { Stop-ScheduledTask -TaskName Dictate -ErrorAction SilentlyContinue }
    Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe' OR Name = 'python.exe'" |
        Where-Object { $_.CommandLine -like "*$dir\dictate.pyw*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Get-Process whisper-server -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$bin\*" } |
        Stop-Process -Force -ErrorAction SilentlyContinue
}

$python = if (Test-Path "$dir\venv\Scripts\python.exe") { $null } else { Find-Python }
New-Item -ItemType Directory -Force $dir | Out-Null

# Whisper. The NVIDIA version is a big download because CUDA is in it.
$nvidia = -not $Cpu -and [bool](Get-CimInstance Win32_VideoController | Where-Object Name -match "NVIDIA")
if (-not (Test-Path "$bin\whisper-server.exe")) {
    if ($nvidia) {
        $zip = "whisper-bin-win-cuda-12.4.0-x64.zip"
        $sum = "34f872ce724ca1ff0a4afca481853e5ee74250f8cb22153e499f953562846039"
    } else {
        $zip = "whisper-bin-x64.zip"
        $sum = "ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b"
    }
    Get-File "$release/$zip" $sum "$dir\$zip"
    $unpacked = Join-Path $dir "unpacked"
    if (Test-Path $unpacked) { Remove-Item $unpacked -Recurse -Force }
    New-Item -ItemType Directory $unpacked | Out-Null
    & "$env:SystemRoot\System32\tar.exe" -xf "$dir\$zip" -C $unpacked      # much faster than Expand-Archive
    $server = Get-ChildItem $unpacked -Recurse -Filter whisper-server.exe | Select-Object -First 1
    if ($LASTEXITCODE -or -not $server) { throw "$zip could not be unpacked." }
    if (Test-Path $bin) { Remove-Item $bin -Recurse -Force }
    Move-Item $server.DirectoryName $bin
    Remove-Item "$dir\$zip"
    if (Test-Path $unpacked) { Remove-Item $unpacked -Recurse -Force }
}
if ($nvidia) {
    Get-File "$models/ggml-large-v3-turbo.bin" "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69" "$dir\ggml-large-v3-turbo.bin"
} else {
    Get-File "$models/ggml-small.en-q5_1.bin" "bfdff4894dcb76bbf647d56263ea2a96645423f1669176f4844a1bf8e478ad30" "$dir\ggml-small.en-q5_1.bin"
}
Get-File "https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v5.1.2.bin" "29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf" "$dir\ggml-silero-v5.1.2.bin"

$task = Get-ScheduledTask -TaskName Dictate -ErrorAction SilentlyContinue |
    Where-Object { $_.Actions.Arguments -like "*$dir\dictate.pyw*" }        # how the first version was started
Stop-Dictate

# Python packages, in their own environment
if ($python) {
    & $python -m venv "$dir\venv"
    if ($LASTEXITCODE) { throw "Python could not make the environment in $dir\venv." }
}
& "$dir\venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r "$PSScriptRoot\requirements.txt"
if ($LASTEXITCODE) { throw "pip could not install the packages." }

# The program itself
Copy-Item "$PSScriptRoot\dictate.pyw", "$PSScriptRoot\words.py", "$PSScriptRoot\config.example.ini" $dir -Force
foreach ($list in "vocab.txt", "fixes.txt") {
    if (-not (Test-Path "$dir\$list")) { Copy-Item "$PSScriptRoot\$list" $dir }
}
$pythonw = "$dir\venv\Scripts\pythonw.exe"
if (-not $task) {
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut((Join-Path $shell.SpecialFolders("Startup") "dictate.lnk"))
    $link.TargetPath = $pythonw
    $link.Arguments = "`"$dir\dictate.pyw`""
    $link.WorkingDirectory = $dir
    $link.Save()
}
Start-Process $pythonw "`"$dir\dictate.pyw`"" -WorkingDirectory $dir
Write-Host "Done. Hold Right Shift, wait for the card at the bottom of the screen, talk, and let go."
Write-Host "Your settings and word lists are in $dir"
