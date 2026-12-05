# Builds MangaGlance.exe (portable folder without console window)
$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

$py = ".\.venv\Scripts\python.exe"

# Preserve existing settings.json in dist\MangaGlance if a shortcut was already saved
$savedSettings = $null
if (Test-Path "dist\MangaGlance\settings.json") {
    $savedSettings = Get-Content "dist\MangaGlance\settings.json" -Raw -Encoding UTF8
}

Write-Host "Building MangaGlance.exe..." -ForegroundColor Cyan

& $py -m PyInstaller `
    --noconfirm `
    --clean `
    --windowed `
    --onedir `
    --name MangaGlance `
    --icon assets\mangaglance.ico `
    --paths src `
    --collect-data rapidocr `
    --collect-submodules rapidocr `
    --collect-binaries onnxruntime `
    --hidden-import pynput.keyboard._win32 `
    --hidden-import pynput.mouse._win32 `
    --exclude-module PySide6.QtWebEngineCore `
    --exclude-module PySide6.QtWebEngineWidgets `
    --exclude-module PySide6.QtWebEngineQuick `
    --exclude-module PySide6.QtWebChannel `
    --exclude-module PySide6.QtPdf `
    --exclude-module PySide6.QtPdfWidgets `
    --exclude-module PySide6.QtQuick `
    --exclude-module PySide6.QtQml `
    --exclude-module PySide6.QtQuickWidgets `
    --exclude-module PySide6.QtMultimedia `
    --exclude-module PySide6.QtMultimediaWidgets `
    --exclude-module PySide6.Qt3DCore `
    --exclude-module PySide6.Qt3DRender `
    --exclude-module PySide6.QtCharts `
    --exclude-module PySide6.QtGraphs `
    --exclude-module PySide6.QtSql `
    --exclude-module PySide6.QtNetwork `
    --exclude-module PySide6.QtTest `
    --exclude-module PySide6.QtXml `
    --exclude-module PySide6.QtDesigner `
    --exclude-module PySide6.QtHelp `
    --exclude-module tkinter `
    src\main.py

# Copiar .env.example (y .env / settings.json locales si existen) junto al .exe
Copy-Item ".env.example" "dist\MangaGlance\.env.example" -Force
if (Test-Path ".env") {
    Copy-Item ".env" "dist\MangaGlance\.env" -Force
}
if ($null -ne $savedSettings) {
    Set-Content -Path "dist\MangaGlance\settings.json" -Value $savedSettings -Encoding UTF8 -NoNewline
} elseif (Test-Path "settings.json") {
    Copy-Item "settings.json" "dist\MangaGlance\settings.json" -Force
}

Write-Host "`nListo: dist\MangaGlance\MangaGlance.exe" -ForegroundColor Green
