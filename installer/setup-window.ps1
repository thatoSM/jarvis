# What the installer (and the "finish or repair setup" shortcut) runs: setup.ps1 in a window that stays open, so you can read it.
param([switch]$Offline, [switch]$Online, [switch]$InstallOllama, [string]$Model = "")
Set-Location (Split-Path $PSScriptRoot)

$more = @()
if ($Offline) { $more += "-Offline" }
if ($Online) { $more += "-Online" }
if ($InstallOllama) { $more += "-InstallOllama" }
if ($Model) { $more += @("-Model", $Model) }

# its own process: setup.ps1 ends with "exit", which would close this window
if ($env:JARVIS_SETUP_LOG) {  # for a test with nobody watching
    & powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1 @more 2>&1 | Tee-Object -FilePath $env:JARVIS_SETUP_LOG
} else {
    & powershell -NoProfile -ExecutionPolicy Bypass -File .\setup.ps1 @more
}
$code = $LASTEXITCODE
New-Item -ItemType Directory data -Force | Out-Null
Set-Content data\install-result.txt $code
if ($code -ne 0) { Write-Host "`nTo try again: Start menu > Jarvis > Jarvis - finish or repair setup." -ForegroundColor Yellow }
if (-not $env:CI -and -not $env:JARVIS_SETUP_ANSWERS -and -not [Console]::IsInputRedirected) { Read-Host "`nPress Enter to close this window" | Out-Null }
exit $code
