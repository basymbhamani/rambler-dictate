# One-step Windows setup for Rambler Dictate
$ErrorActionPreference = "Stop"
$AppDir = $PSScriptRoot

Write-Host "Creating Python virtual environment..." -ForegroundColor Cyan
python -m venv (Join-Path $AppDir ".venv")

$Pip = Join-Path $AppDir ".venv\Scripts\pip.exe"
Write-Host "Installing dependencies..." -ForegroundColor Cyan
& $Pip install --upgrade pip
& $Pip install -r (Join-Path $AppDir "requirements.txt")

# Create Start Menu shortcut pointing to silent VBS launcher
$StartMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$ShortcutPath = Join-Path $StartMenu "Rambler Dictate.lnk"
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($ShortcutPath)
$sc.TargetPath = Join-Path $AppDir "RamblerDictate.vbs"
$sc.WorkingDirectory = $AppDir
$sc.IconLocation = (Join-Path $AppDir "rambler.ico") + ",0"
$sc.Description = "Rambler Dictate - Voice Dictation & Quick Write"
$sc.Save()

Write-Host ""
Write-Host "Installed! Launch 'Rambler Dictate' from your Start Menu or double-click RamblerDictate.vbs." -ForegroundColor Green
Write-Host "Double-click the system tray icon to open Settings and paste your free Gemini API key." -ForegroundColor Yellow
