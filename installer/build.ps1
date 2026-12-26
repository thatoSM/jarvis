# Builds installer\out\JarvisSetup.exe from the committed code. Needs git and Inno Setup 6 (free: winget install JRSoftware.InnoSetup).
#   powershell -ExecutionPolicy Bypass -File .\installer\build.ps1
param([string]$Version = "1.0")
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot)

$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
foreach ($folder in "${env:ProgramFiles(x86)}", "$env:ProgramFiles", "$env:LOCALAPPDATA\Programs") {
    if (-not $iscc -and (Test-Path "$folder\Inno Setup 6\ISCC.exe")) { $iscc = "$folder\Inno Setup 6\ISCC.exe" }
}
if (-not $iscc) { throw "Inno Setup 6 is not installed. Run:  winget install JRSoftware.InnoSetup" }

# git archive takes committed files only, so your .env, data and voices can never end up in the installer
Remove-Item installer\build -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory installer\build\app -Force | Out-Null
git archive --format=zip -o installer\build\code.zip HEAD
if ($LASTEXITCODE -ne 0) { throw "git archive failed" }
Expand-Archive installer\build\code.zip installer\build\app
Remove-Item installer\build\app\.github -Recurse -Force -ErrorAction SilentlyContinue
& $iscc /Qp "/DAppVersion=$Version" installer\Jarvis.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
Write-Host "Built $PWD\installer\out\JarvisSetup.exe"
