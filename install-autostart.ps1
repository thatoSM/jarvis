# Makes Jarvis start by itself 30 seconds after you log in to Windows, with a tray icon (Quit / Restart / Open log).
#   powershell -ExecutionPolicy Bypass -File .\install-autostart.ps1            install (or update) it
#   powershell -ExecutionPolicy Bypass -File .\install-autostart.ps1 -StartNow  install and start it right now
# Undo it any time with .\uninstall-autostart.ps1. Nothing is installed outside this folder except one
# Task Scheduler entry called "Jarvis autostart" (your user only, no admin rights).
param([switch]$StartNow)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$TaskName = "Jarvis autostart"
$root = (Get-Location).Path
$pythonw = Join-Path $root "venv\Scripts\pythonw.exe"  # pythonw = python without a console window

if (-not (Test-Path $pythonw)) {
    Write-Host "No venv yet ($pythonw is missing). Run setup first:  powershell -ExecutionPolicy Bypass -File .\setup.ps1" -ForegroundColor Yellow
    exit 1
}
# The tray icon needs two packages; installing them again is harmless if they are there already
& (Join-Path $root "venv\Scripts\python.exe") -m pip install --quiet pystray pillow psutil
if ($LASTEXITCODE -ne 0) {
    Write-Host "Could not install pystray/pillow/psutil. Connect to the internet and run this again." -ForegroundColor Red
    exit 1
}

$action = New-ScheduledTaskAction -Execute $pythonw -Argument "-m jarvis.autostart" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$trigger.Delay = "PT30S"  # wait 30 s after logon so Wi-Fi, audio and Ollama are up before Jarvis loads
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -MultipleInstances IgnoreNew -StartWhenAvailable `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)  # the tray program itself may crash too
# Interactive + Limited: runs as you, only while you are logged in (it needs your microphone and speakers)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

try {
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
        -Principal $principal -Description "Starts the Jarvis voice assistant at logon (jarvis.autostart)" -Force | Out-Null
} catch {
    Write-Host "Windows refused to create the task: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Fix: right-click PowerShell > Run as administrator, go to this folder and run the same command again." -ForegroundColor Yellow
    exit 1
}

Write-Host "Installed. Jarvis will start 30 seconds after you log in." -ForegroundColor Green
Write-Host "  Tray icon: bottom-right of the taskbar (click the ^ arrow if you do not see it)."
Write-Host "  Log file:  $root\logs\autostart.log"
Write-Host "  Remove:    powershell -ExecutionPolicy Bypass -File .\uninstall-autostart.ps1"
if ($StartNow) {
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "Started now: watch for the tray icon in a few seconds." -ForegroundColor Green
}
