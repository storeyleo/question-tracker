$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

$Python = Get-Command python -ErrorAction SilentlyContinue
if (-not $Python) {
    throw "Python 3.11 or newer is required to build Question Tracker. Install Python, then run this script again."
}

python -m pip install -e ".[build]"
if ($LASTEXITCODE -ne 0) {
    throw "Could not install the application and packaging dependencies."
}

python -m PyInstaller --noconfirm --clean --windowed --onedir `
    --name "Question Tracker" `
    --paths src `
    --add-data "src/question_tracker/persistence/sql_migrations;question_tracker/persistence/sql_migrations" `
    src/question_tracker/__main__.py
if ($LASTEXITCODE -ne 0) {
    throw "The standalone application build failed."
}

Write-Host "Build complete. Open 'Open Question Tracker.vbs' or run 'dist\Question Tracker\Question Tracker.exe'."
