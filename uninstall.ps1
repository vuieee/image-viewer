# Removes every installed version of Viewer. Source files stay.
$ErrorActionPreference = "SilentlyContinue"
Set-Location $PSScriptRoot
Get-Process Viewer | Stop-Process -Force
Start-Sleep -Seconds 1

# 1. installed by ViewerSetup.exe (asks for admin)
foreach ($root in "HKLM:", "HKCU:") {
    $u = (Get-ItemProperty "$root\Software\Microsoft\Windows\CurrentVersion\Uninstall\JoshuaViewer_is1").UninstallString
    if ($u) { Start-Process $u.Trim('"') -ArgumentList "/VERYSILENT", "/NORESTART" -Wait }
}

# 2. older installs, settings and shortcuts
Remove-Item "$env:LOCALAPPDATA\Programs\Viewer", "$env:LOCALAPPDATA\Viewer" -Recurse -Force
Remove-Item "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Viewer.lnk" -Force
Remove-Item "HKCU:\Software\Classes\Viewer.File", "HKCU:\Software\Classes\Applications\Viewer.exe",
    "HKCU:\Software\Viewer", "HKCU:\Software\JoshViewer" -Recurse -Force
Remove-ItemProperty "HKCU:\Software\RegisteredApplications" -Name Viewer
Remove-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name Viewer

# 3. "Open with" entries for each file type
$types = "jpg jpeg jfif png gif bmp webp avif heic heif tif tiff svg ico psd cr2 cr3 nef arw dng orf rw2 raf mp4 mkv webm mov avi wmv m4v ts"
foreach ($t in $types.Split(" ")) {
    Remove-ItemProperty "HKCU:\Software\Classes\.$t\OpenWithProgids" -Name "Viewer.File"
    $ext = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.$t"
    Remove-ItemProperty "$ext\OpenWithProgids" -Name "Viewer.File"
    $list = Get-Item "$ext\OpenWithList"
    foreach ($name in $list.Property) {
        if ($list.GetValue($name) -eq "Viewer.exe") { Remove-ItemProperty "$ext\OpenWithList" -Name $name }
    }
}

# 4. build output in this folder
Remove-Item build, dist, release, __pycache__, Viewer.spec -Recurse -Force

$left = Get-ChildItem "$HOME\Downloads", "$env:ProgramFiles\Viewer" -Recurse -Filter Viewer*.exe
if ($left) { Write-Host "Check these leftover copies:"; $left.FullName }
else { Write-Host "Viewer removed." -ForegroundColor Green }
