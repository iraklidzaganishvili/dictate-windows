# Installs dictate for you alone, in %LOCALAPPDATA%\dictate. Needs no administrator rights.
#   powershell -ExecutionPolicy Bypass -File install.ps1
# With an NVIDIA card (4 GB or more) it uses Whisper, otherwise Parakeet (English only, but fast on a processor, also on
# a laptop). To choose yourself:
#   -Engine parakeet     e.g. when Whisper is slow on your card
#   -Engine whisper      other languages without an NVIDIA card; slow, 10 s or more for a sentence
# Run it again to update, or to restart after a change in config.ini. Files that are already there are not downloaded
# again, and your config.ini, vocab.txt and fixes.txt are kept.
param([ValidateSet("", "whisper", "parakeet")][string]$Engine = "")
$ErrorActionPreference = "Stop"
$dir = Join-Path $env:LOCALAPPDATA "dictate"
$bin = Join-Path $dir "bin"
$release = "https://github.com/ggml-org/whisper.cpp/releases/download/b5907"
$models = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main"
$parakeet = "https://huggingface.co/csukuangfj2/sherpa-onnx-nemo-parakeet-unified-en-0.6b-int8-non-streaming/resolve/8c3a10fb13408c7a7054f6898958bf1c64a8d6c7"

function Get-File($url, $sha256, $out) {
    function Test-Sum($path) { (Test-Path $path) -and (Get-FileHash $path -Algorithm SHA256).Hash -eq $sha256 }
    if (Test-Sum $out) { return }
    $part = "$out.part"
    if (-not (Test-Sum $part)) {
        Write-Host "Downloading $(Split-Path $out -Leaf)"
        # In the folder and with a bare name: curl can't write to a path with letters that aren't in the code page.
        Push-Location (Split-Path $part)
        curl.exe -L --fail --retry 3 --progress-bar -C - -o (Split-Path $part -Leaf) $url    # -C -: carries on
        Pop-Location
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
    $check = "import sys, tkinter; print('ok' if sys.version_info >= (3, 10) and 'WindowsApps' not in sys.base_prefix else '')"
    foreach ($command in "py", "python") {
        if (Get-Command $command -ErrorAction SilentlyContinue) {
            try { $found = & $command -c $check } catch { $found = "" }
            if ($found) { return $command }
        }
    }
    throw "Python 3.10 or newer is needed. Get it from python.org, or with: winget install Python.Python.3.13 (then open a new terminal)."
}

function Test-Nvidia {
    # Whisper takes about 2 GB of the card while you talk, and this version of it needs a driver from 2023 or newer.
    # Without both it would run on the processor, which is very slow.
    try {
        foreach ($card in @(nvidia-smi --query-gpu=memory.total,driver_version --format=csv,noheader,nounits)) {
            $memory, $driver = $card -split ",\s*"
            if ([int]$memory -ge 3500 -and [int]($driver -split "\.")[0] -ge 528) { return $true }
        }
    } catch { }        # no NVIDIA driver at all
    return $false
}

function Test-Venv {
    try { & "$dir\venv\Scripts\python.exe" -m pip --version | Out-Null; return $LASTEXITCODE -eq 0 } catch { return $false }
}

function Stop-Dictate {
    if ($task) { Stop-ScheduledTask -TaskName Dictate -ErrorAction SilentlyContinue }
    Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe' OR Name = 'python.exe'" |
        Where-Object { $_.CommandLine -like "*$dir\dictate.pyw*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Get-Process whisper-server -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$bin\*" } |
        Stop-Process -Force -ErrorAction SilentlyContinue
}

$python = if (Test-Venv) { $null } else { Find-Python }
New-Item -ItemType Directory -Force $dir | Out-Null

$nvidia = Test-Nvidia
if (-not $Engine -and (Test-Path "$dir\model.txt")) {        # what it was last time
    $last = Get-Content "$dir\model.txt" -Raw
    $Engine = if ($last -match "^parakeet") { "parakeet" } else { "whisper" }
    $nvidia = $last -match "turbo"
}
if (-not $Engine) { $Engine = if ($nvidia) { "whisper" } else { "parakeet" } }

if ($Engine -eq "whisper" -and -not (Test-Path "$env:SystemRoot\System32\vcomp140.dll")) {
    throw "Whisper needs the Microsoft Visual C++ runtime. Install it with: winget install Microsoft.VCRedist.2015+.x64  and run install.ps1 again."
}

# whisper.cpp. The NVIDIA version is a big download because CUDA is in it.
if ($Engine -eq "whisper" -and -not (Test-Path "$bin\whisper-server.exe")) {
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
    Push-Location $dir
    & "$env:SystemRoot\System32\tar.exe" -xf $zip -C unpacked      # much faster than Expand-Archive
    Pop-Location
    $server = Get-ChildItem $unpacked -Recurse -Filter whisper-server.exe | Select-Object -First 1
    if ($LASTEXITCODE -or -not $server) { throw "$zip could not be unpacked." }
    if (Test-Path $bin) { Remove-Item $bin -Recurse -Force }
    Move-Item $server.DirectoryName $bin
    Remove-Item "$dir\$zip"
    if (Test-Path $unpacked) { Remove-Item $unpacked -Recurse -Force }
}

# The model
if ($Engine -eq "parakeet") {
    $model = "parakeet-unified-en-0.6b"
    New-Item -ItemType Directory -Force "$dir\$model" | Out-Null
    Get-File "$parakeet/encoder.int8.onnx" "6716910b7a0833997fec7a410494c995d70124001a0e9b66d6370d6aced577e0" "$dir\$model\encoder.int8.onnx"
    Get-File "$parakeet/decoder.int8.onnx" "a5e223392c90e75f8144cdb5eb95af7625db389e39edef2bd1a9c872b3298fe6" "$dir\$model\decoder.int8.onnx"
    Get-File "$parakeet/joiner.int8.onnx" "869f43f7d24595c55581ad3bf249a935fb8a71389fbdaa7504b9f46f93140f8a" "$dir\$model\joiner.int8.onnx"
    Get-File "$parakeet/tokens.txt" "dc0b4584ab2e4ddbf888425c076c61b736e7356a015250db7d307e6f1a8188ff" "$dir\$model\tokens.txt"
} elseif ($nvidia) {
    $model = "ggml-large-v3-turbo.bin"
    Get-File "$models/ggml-large-v3-turbo.bin" "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69" "$dir\ggml-large-v3-turbo.bin"
} else {
    $model = "ggml-small-q5_1.bin"
    Get-File "$models/ggml-small-q5_1.bin" "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb" "$dir\ggml-small-q5_1.bin"
}
if ($Engine -eq "whisper") {
    Get-File "https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v5.1.2.bin" "29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf" "$dir\ggml-silero-v5.1.2.bin"
}

$task = Get-ScheduledTask -TaskName Dictate -ErrorAction SilentlyContinue |
    Where-Object { $_.Actions.Arguments -like "*$dir\dictate.pyw*" }        # how the first version was started
Stop-Dictate

# Python packages, in their own environment
if ($python) {
    & $python -m venv --clear "$dir\venv"
    if ($LASTEXITCODE) { throw "Python could not make the environment in $dir\venv." }
}
& "$dir\venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r "$PSScriptRoot\requirements.txt"
if ($LASTEXITCODE) { throw "pip could not install the packages." }
if ($Engine -eq "parakeet") {
    & "$dir\venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check sherpa-onnx==2.0.4
    if ($LASTEXITCODE) { throw "pip could not install sherpa-onnx." }
}

# The program itself
Copy-Item "$PSScriptRoot\dictate.pyw", "$PSScriptRoot\words.py", "$PSScriptRoot\parakeet.py", "$PSScriptRoot\config.example.ini" $dir -Force
Set-Content "$dir\model.txt" $model -Encoding ASCII
foreach ($list in "vocab.txt", "fixes.txt") {
    if (-not (Test-Path "$dir\$list")) { Copy-Item "$PSScriptRoot\$list" $dir }
}
$pythonw = "$dir\venv\Scripts\pythonw.exe"
if (-not $task) {
    $run = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
    if (-not (Test-Path $run)) { New-Item $run | Out-Null }       # a new Windows account has none yet
    Set-ItemProperty $run -Name dictate -Value "`"$pythonw`" `"$dir\dictate.pyw`""
}
Start-Process $pythonw "`"$dir\dictate.pyw`"" -WorkingDirectory $dir
Write-Host "Done. Hold Right Shift, wait for the card at the bottom of the screen, talk, and let go."
Write-Host "Your settings and word lists are in $dir"
