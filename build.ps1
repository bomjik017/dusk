$ErrorActionPreference = "Stop"

Write-Host "[1/3] Building Dusk..." -ForegroundColor Cyan
python -m PyInstaller --noconfirm Dusk.spec

New-Item -ItemType Directory -Force -Path "release" | Out-Null
$zipPath = "release\Dusk_update.zip"
if (Test-Path $zipPath) { Remove-Item $zipPath -Force }

Write-Host "[2/3] Packing Dusk_update.zip..." -ForegroundColor Cyan
if (Test-Path "dist\Dusk") {
    Compress-Archive -Path "dist\Dusk\*" -DestinationPath $zipPath -Force
} elseif (Test-Path "dist\Dusk.exe") {
    Compress-Archive -Path "dist\Dusk.exe" -DestinationPath $zipPath -Force
} else {
    throw "dist\Dusk or dist\Dusk.exe not found after building Dusk.spec"
}

Write-Host "[3/3] Building Dusk_Setup.exe..." -ForegroundColor Cyan
python -m PyInstaller --noconfirm --onefile --noconsole `
    --name "Dusk_Setup" `
    --icon "dusk.ico" `
    --add-data "$zipPath;." `
    --distpath "release" `
    setup_launcher.py

Write-Host ""
Write-Host "Done! Files in release folder:" -ForegroundColor Green
Write-Host " - release\Dusk_Setup.exe   (installer)"
Write-Host " - release\Dusk_update.zip  (auto-update archive)"