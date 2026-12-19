# Removes the "Jarvis autostart" task and stops the tray icon and Jarvis if they are running.
#   powershell -ExecutionPolicy Bypass -File .\uninstall-autostart.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$TaskName = "Jarvis autostart"

$py = ".\venv\Scripts\python.exe"
if (Test-Path $py) {
    & $py -m jarvis.autostart --stop   # stops the supervisor and the Jarvis it started
}
$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($task) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "Removed the '$TaskName' task. Jarvis will no longer start at logon." -ForegroundColor Green
} else {
    Write-Host "There was no '$TaskName' task (nothing to remove)." -ForegroundColor Yellow
}
Write-Host "Your files, notes and memory are untouched. logs\autostart.log stays for you to read or delete."
