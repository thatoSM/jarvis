# Installs Jarvis on any Windows 10 or 11 PC. Paste this one line into PowerShell:
#   irm https://raw.githubusercontent.com/thatoSM/jarvis/main/install.ps1 | iex
# It puts Jarvis in the folder "Jarvis" in your user folder, then runs setup.ps1, which installs what is missing and asks a few questions.
# Run it again any time to update: your key, settings, voice and data are kept.
# Optional, set before running: $env:JARVIS_HOME = another folder; $env:JARVIS_ZIP = a zip on this PC instead of the download.

# WHY a function with return and no exit: "exit" inside iex would close your PowerShell window
function Install-Jarvis {
    $ErrorActionPreference = "Stop"
    $ProgressPreference = "SilentlyContinue"  # the progress bar makes downloads many times slower in Windows PowerShell
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $home_ = if ($env:JARVIS_HOME) { $env:JARVIS_HOME } else { Join-Path $env:USERPROFILE "Jarvis" }
    $repo = "https://github.com/thatoSM/jarvis"

    if ((Test-Path $home_) -and (Get-ChildItem $home_ -Force | Select-Object -First 1) -and -not (Test-Path (Join-Path $home_ "jarvis\firstrun.py")) -and -not (Test-Path (Join-Path $home_ ".jarvis-folder"))) {
        Write-Host "$home_ already exists and is not Jarvis, so nothing was changed. Choose another folder first:  `$env:JARVIS_HOME = 'C:\Jarvis'" -ForegroundColor Red
        return
    }
    Write-Host "Putting Jarvis in $home_" -ForegroundColor Cyan
    try {
        if (Test-Path (Join-Path $home_ ".git")) {
            # a developer's copy: git decides, and it never overwrites changed files
            $ErrorActionPreference = "Continue"  # git writes normal messages to the error stream
            git -C $home_ pull --ff-only
            if ($LASTEXITCODE -ne 0) { Write-Host "Not updated (git's reason is above). Going on with the version you have." -ForegroundColor Yellow }
            $ErrorActionPreference = "Stop"
        } else {
            $temp = Join-Path ([IO.Path]::GetTempPath()) ("jarvis-" + [Guid]::NewGuid())
            New-Item -ItemType Directory $temp | Out-Null
            try {
                $zip = $env:JARVIS_ZIP
                if (-not $zip) {
                    $zip = Join-Path $temp "jarvis.zip"
                    Invoke-WebRequest "$repo/archive/refs/heads/main.zip" -OutFile $zip -UseBasicParsing
                }
                Expand-Archive $zip (Join-Path $temp "code")
                $code = (Get-ChildItem (Join-Path $temp "code") -Directory | Select-Object -First 1).FullName
                New-Item -ItemType Directory $home_ -Force | Out-Null
                # the zip holds code only: .env, data, voices and venv are not in it, so they stay
                Copy-Item (Join-Path $code "*") $home_ -Recurse -Force
                Get-ChildItem $code -Force -File -Filter ".env.example" | Copy-Item -Destination $home_ -Force
            } finally {
                Remove-Item $temp -Recurse -Force -ErrorAction SilentlyContinue
            }
        }
    } catch {
        Write-Host "Could not download Jarvis: $($_.Exception.Message)" -ForegroundColor Red
        Write-Host "Check your internet connection and run the same line again." -ForegroundColor Yellow
        return
    }
    # its own process, so your PC's rule about running scripts is not changed
    powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $home_ "setup.ps1")
}
Install-Jarvis
