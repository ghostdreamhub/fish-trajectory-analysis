param([string]$BuildRoot = $PSScriptRoot, [switch]$SkipInstall)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (!$SkipInstall) {
    python -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
}
python -m PyInstaller --noconfirm --onefile --windowed --name FishBehavior141 `
    --distpath (Join-Path $BuildRoot 'dist') --workpath (Join-Path $BuildRoot 'build') --specpath $BuildRoot `
    --add-data "$PSScriptRoot/assets;assets" --add-data "$PSScriptRoot/runtime/Tk-license.terms;." `
    --add-binary "$PSScriptRoot/runtime/tk86t.dll;." `
    --collect-all customtkinter --exclude-module matplotlib --exclude-module scipy --exclude-module openpyxl `
    --exclude-module IPython --exclude-module pytest --exclude-module PyQt5 --exclude-module PySide6 app.py
if ($LASTEXITCODE -ne 0) { throw 'EXE build failed' }
