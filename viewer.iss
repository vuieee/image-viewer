[Setup]
AppId=JoshuaViewer
AppName=Viewer
AppVersion=1.0.0
AppPublisher=vuieee
AppPublisherURL=https://github.com/vuieee/image-viewer
DefaultDirName={autopf}\Viewer
DisableDirPage=auto
DisableProgramGroupPage=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
OutputDir=release
OutputBaseFilename=ViewerSetup
SetupIconFile=viewer.ico
UninstallDisplayIcon={app}\Viewer.exe
UninstallDisplayName=Viewer
ChangesAssociations=yes
CloseApplications=force
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: dirifempty; Name: "{app}"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "viewer.dist\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Viewer"; Filename: "{app}\Viewer.exe"

[Registry]
Root: HKA; Subkey: "Software\Classes\Viewer.File\shell\open\command"; ValueType: string; ValueData: """{app}\Viewer.exe"" ""%1"""
Root: HKA; Subkey: "Software\Classes\Viewer.File\DefaultIcon"; ValueType: string; ValueData: "{app}\Viewer.exe,0"
Root: HKA; Subkey: "Software\Classes\Viewer.File"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Viewer\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "Viewer"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Viewer\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Photo viewer"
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

[Run]
Filename: "{app}\Viewer.exe"; Description: "Open Viewer"; Flags: postinstall nowait skipifsilent
Filename: "{app}"; Description: "Show the installation folder"; Flags: postinstall shellexec skipifsilent unchecked

[Code]
// the background copy locks its files, so stop it and wait
procedure StopViewer;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /t /im Viewer.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(1500);
end;

function CompareVersions(const A, B: String): Integer;
var
  PA, PB: TStringList;
  I, MaxLen, NA, NB: Integer;
begin
  PA := TStringList.Create;
  PB := TStringList.Create;
  try
    ExtractStrings(['.'], [], PChar(A), PA);
    ExtractStrings(['.'], [], PChar(B), PB);
    MaxLen := PA.Count;
    if PB.Count > MaxLen then MaxLen := PB.Count;
    for I := 0 to MaxLen - 1 do
    begin
      NA := 0; NB := 0;
      if I < PA.Count then NA := StrToIntDef(PA[I], 0);
      if I < PB.Count then NB := StrToIntDef(PB[I], 0);
      if NA < NB then begin Result := -1; Exit; end;
      if NA > NB then begin Result := 1; Exit; end;
    end;
    Result := 0;
  finally
    PA.Free;
    PB.Free;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  InstalledVer, NewVer: String;
  Cmp, Code: Integer;
  UninstKey: String;
begin
  UninstKey := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\JoshuaViewer_is1';
  InstalledVer := '';
  if not RegQueryStringValue(HKLM, UninstKey, 'DisplayVersion', InstalledVer) then
    RegQueryStringValue(HKCU, UninstKey, 'DisplayVersion', InstalledVer);

  NewVer := '{#SetupSetting("AppVersion")}';
  if InstalledVer <> '' then
  begin
    Cmp := CompareVersions(NewVer, InstalledVer);
    if Cmp > 0 then
    begin
      if MsgBox('Viewer ' + InstalledVer + ' is currently installed.' + #13#10 +
                'Update to Viewer ' + NewVer + '?',
                mbConfirmation, MB_YESNO) <> IDYES then
      begin
        Result := 'Update cancelled by user.';
        Exit;
      end;
    end
    else if Cmp < 0 then
    begin
      if MsgBox('A newer version of Viewer (' + InstalledVer + ') is already installed.' + #13#10 +
                'This installer is older (' + NewVer + ').' + #13#10#13#10 +
                'Click Yes to downgrade, or No to cancel and open the latest Releases page.',
                mbConfirmation, MB_YESNO) <> IDYES then
      begin
        ShellExecAsOriginalUser('open', 'https://github.com/vuieee/image-viewer/releases/latest',
                                '', '', SW_SHOWNORMAL, ewNoWait, Code);
        Result := 'Downgrade cancelled by user.';
        Exit;
      end;
    end
    else
    begin
      if MsgBox('Viewer ' + InstalledVer + ' is already installed.' + #13#10 +
                'Do you want to reinstall it?',
                mbConfirmation, MB_YESNO) <> IDYES then
      begin
        Result := 'Reinstall cancelled by user.';
        Exit;
      end;
    end;
  end;

  StopViewer;
  // remove the old start-with-Windows entry
  RegDeleteValue(HKLM, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Viewer');
  Result := '';
end;

function InitializeUninstall: Boolean;
begin
  StopViewer;
  Result := True;
end;

procedure CurStepChanged(Step: TSetupStep);
var
  Code: Integer;
begin
  if (Step = ssDone) and not WizardSilent then
    if MsgBox('Make Viewer your default image viewer?' + #13#10#13#10 +
              'Windows will open Viewer''s settings page. Click "Set default" there.',
              mbConfirmation, MB_YESNO) = IDYES then
      ShellExecAsOriginalUser('open', 'ms-settings:defaultapps?registeredAppMachine=Viewer',
                              '', '', SW_SHOWNORMAL, ewNoWait, Code);
end;

// also remove the "Open with" history Windows keeps for this user
procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Types, Ext, Key, Data: String;
  Names: TArrayOfString;
  I, P: Integer;
begin
  if Step <> usPostUninstall then Exit;
  Types := 'jpg jpeg jfif png gif bmp webp avif heic heif tif tiff svg ico psd cr2 cr3 nef arw dng orf rw2 raf ';
  while Length(Types) > 0 do
  begin
    P := Pos(' ', Types);
    Ext := Copy(Types, 1, P - 1);
    Delete(Types, 1, P);
    Key := 'Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.' + Ext;
    RegDeleteValue(HKCU, Key + '\OpenWithProgids', 'Viewer.File');
    if RegGetValueNames(HKCU, Key + '\OpenWithList', Names) then
      for I := 0 to GetArrayLength(Names) - 1 do
        if RegQueryStringValue(HKCU, Key + '\OpenWithList', Names[I], Data) then
          if CompareText(Data, 'Viewer.exe') = 0 then
            RegDeleteValue(HKCU, Key + '\OpenWithList', Names[I]);
  end;
  RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\Applications\Viewer.exe');
  RegDeleteKeyIncludingSubkeys(HKCU, 'Software\JoshViewer');
end;
