# Stops dictate and removes everything install.ps1 put on this PC, your word lists included.
#   powershell -ExecutionPolicy Bypass -File uninstall.ps1          (add -Yes to skip the question)
param([switch]$Yes)
$ErrorActionPreference = "Stop"
$dir = Join-Path $env:LOCALAPPDATA "dictate"
if (-not $Yes -and (Read-Host "Delete $dir with your settings and word lists? (y/n)") -ne "y") { exit }

$task = Get-ScheduledTask -TaskName Dictate -ErrorAction SilentlyContinue |
    Where-Object { $_.Actions.Arguments -like "*$dir\dictate.pyw*" }
if ($task) {
    try { $task | Unregister-ScheduledTask -Confirm:$false }
    catch { Write-Host "The scheduled task Dictate is left: delete it from a terminal that runs as administrator." }
}
Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe' OR Name = 'python.exe'" |
    Where-Object { $_.CommandLine -like "*$dir\dictate.pyw*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Get-Process whisper-server -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$dir\bin\*" } |
    Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep 1
Remove-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name dictate -ErrorAction SilentlyContinue
if (Test-Path $dir) { Remove-Item $dir -Recurse -Force }
Write-Host "Removed."
