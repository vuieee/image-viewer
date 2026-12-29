[Setup]
AppId=JoshuaViewer
AppName=Viewer
AppVersion=1.0.0
AppPublisher=Joshua Reed O. Elopre
DefaultDirName={autopf}\Viewer
DisableDirPage=no
DisableProgramGroupPage=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
OutputDir=release
OutputBaseFilename=ViewerSetup
SetupIconFile=viewer.ico
UninstallDisplayIcon={app}\Viewer.exe
ChangesAssociations=yes
CloseApplications=yes
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\Viewer\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Viewer"; Filename: "{app}\Viewer.exe"

[Registry]
Root: HKA; Subkey: "Software\Classes\Viewer.File\shell\open\command"; ValueType: string; ValueData: """{app}\Viewer.exe"" ""%1"""
Root: HKA; Subkey: "Software\Classes\Viewer.File\DefaultIcon"; ValueType: string; ValueData: "{app}\Viewer.exe,0"
Root: HKA; Subkey: "Software\Classes\Viewer.File"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Viewer\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "Viewer"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Viewer\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Photo and video viewer"
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "Viewer"; ValueData: "Software\Viewer\Capabilities"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".jpg"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.jpg\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".jpeg"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.jpeg\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".jfif"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.jfif\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".png"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.png\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".gif"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.gif\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".bmp"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.bmp\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".webp"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.webp\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".avif"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.avif\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".heic"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.heic\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".heif"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.heif\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".tif"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.tif\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".tiff"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.tiff\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".svg"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.svg\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".ico"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.ico\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".psd"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.psd\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".cr2"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.cr2\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".cr3"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.cr3\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".nef"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.nef\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".arw"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.arw\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".dng"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.dng\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".orf"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.orf\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".rw2"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.rw2\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".raf"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.raf\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".mp4"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.mp4\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".mkv"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.mkv\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".webm"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.webm\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".mov"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.mov\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".avi"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.avi\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".wmv"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.wmv\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".m4v"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.m4v\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Viewer\Capabilities\FileAssociations"; ValueType: string; ValueName: ".ts"; ValueData: "Viewer.File"
Root: HKA; Subkey: "Software\Classes\.ts\OpenWithProgids"; ValueType: string; ValueName: "Viewer.File"; ValueData: ""; Flags: uninsdeletevalue

[Run]
Filename: "{app}\Viewer.exe"; Description: "Open Viewer"; Flags: postinstall nowait skipifsilent
Filename: "{app}"; Description: "Show the installation folder"; Flags: postinstall shellexec skipifsilent unchecked
Filename: "ms-settings:defaultapps?registeredAppMachine=Viewer"; Description: "Choose default file types"; Flags: postinstall shellexec skipifsilent
