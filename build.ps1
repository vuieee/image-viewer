# Builds ViewerSetup.exe, then removes the copy made by the old install script
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$iscc = Get-ChildItem "$env:ProgramFiles\Inno Setup*\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup*\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup*\ISCC.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup not found. Run: winget install --id JRSoftware.InnoSetup.7 -e" }

Get-Process Viewer -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Milliseconds 500
Remove-Item build, dist, release, Viewer.spec -Recurse -Force -ErrorAction SilentlyContinue

pyinstaller --noconfirm --clean --noconsole --onedir --name Viewer --icon viewer.ico --version-file version.txt --add-data "viewer.ico;." --collect-all winrt viewer.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
& $iscc.FullName viewer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed." }

# old per-user install and its registry entries
Remove-Item "$env:LOCALAPPDATA\Programs\Viewer", "HKCU:\Software\Classes\Viewer.File", "HKCU:\Software\Viewer\Capabilities" -Recurse -Force -ErrorAction SilentlyContinue
Remove-ItemProperty "HKCU:\Software\RegisteredApplications" Viewer -ErrorAction SilentlyContinue

explorer "$PSScriptRoot\release"
