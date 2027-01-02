[Setup]
AppId=JoshuaViewer
AppName=wimgv
AppVersion=1.0.0
AppPublisher=vuieee
AppPublisherURL=https://github.com/vuieee/wimgv
DefaultDirName={autopf}\wimgv
DisableDirPage=auto
DisableProgramGroupPage=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
OutputDir=release
OutputBaseFilename=wimgvSetup
SetupIconFile=viewer.ico
UninstallDisplayIcon={app}\wimgv.exe
UninstallDisplayName=wimgv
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
Source: "publish\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\wimgv"; Filename: "{app}\wimgv.exe"

[Registry]
Root: HKA; Subkey: "Software\Classes\wimgv.File\shell\open\command"; ValueType: string; ValueData: """{app}\wimgv.exe"" ""%1"""
Root: HKA; Subkey: "Software\Classes\wimgv.File\DefaultIcon"; ValueType: string; ValueData: "{app}\wimgv.exe,0"
Root: HKA; Subkey: "Software\Classes\wimgv.File"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\wimgv\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "wimgv"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\wimgv\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Fast, offline image viewer for Windows 11"
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "wimgv"; ValueData: "Software\wimgv\Capabilities"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".jpg"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.jpg\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".jpeg"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.jpeg\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".jfif"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.jfif\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".png"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.png\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".gif"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.gif\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".bmp"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.bmp\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".webp"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.webp\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".avif"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.avif\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".heic"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.heic\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".heif"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.heif\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".tif"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.tif\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".tiff"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.tiff\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".svg"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.svg\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".ico"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.ico\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".psd"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.psd\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".cr2"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.cr2\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".cr3"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.cr3\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".nef"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.nef\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".arw"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.arw\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".dng"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.dng\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".orf"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.orf\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".rw2"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.rw2\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\wimgv\Capabilities\FileAssociations"; ValueType: string; ValueName: ".raf"; ValueData: "wimgv.File"
Root: HKA; Subkey: "Software\Classes\.raf\OpenWithProgids"; ValueType: string; ValueName: "wimgv.File"; ValueData: ""; Flags: uninsdeletevalue

[Run]
Filename: "{app}\wimgv.exe"; Description: "Open wimgv"; Flags: postinstall nowait skipifsilent
Filename: "{app}"; Description: "Show the installation folder"; Flags: postinstall shellexec skipifsilent unchecked

[Code]
// Stop any running copy (including legacy Viewer.exe during upgrades)
procedure StopViewer;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /t /im wimgv.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /t /im Viewer.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(1500);
end;

function NextVersionPart(var S: String): Integer;
var
  P: Integer;
begin
  P := Pos('.', S);
  if P > 0 then
  begin
    Result := StrToIntDef(Copy(S, 1, P - 1), 0);
    Delete(S, 1, P);
  end
  else
  begin
    Result := StrToIntDef(S, 0);
    S := '';
  end;
end;

function CompareVersions(const A, B: String): Integer;
var
  SA, SB: String;
  NA, NB: Integer;
begin
  SA := A;
  SB := B;
  while (SA <> '') or (SB <> '') do
  begin
    NA := NextVersionPart(SA);
    NB := NextVersionPart(SB);
    if NA < NB then begin Result := -1; Exit; end;
    if NA > NB then begin Result := 1; Exit; end;
  end;
  Result := 0;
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
      if MsgBox('wimgv ' + InstalledVer + ' is currently installed.' + #13#10 +
                'Update to wimgv ' + NewVer + '?',
                mbConfirmation, MB_YESNO) <> IDYES then
      begin
        Result := 'Update cancelled by user.';
        Exit;
      end;
    end
    else if Cmp < 0 then
    begin
      if MsgBox('A newer version of wimgv (' + InstalledVer + ') is already installed.' + #13#10 +
                'This installer is older (' + NewVer + ').' + #13#10#13#10 +
                'Click Yes to downgrade, or No to cancel and open the latest Releases page.',
                mbConfirmation, MB_YESNO) <> IDYES then
      begin
        ShellExecAsOriginalUser('open', 'https://github.com/vuieee/wimgv/releases/latest',
                                '', '', SW_SHOWNORMAL, ewNoWait, Code);
        Result := 'Downgrade cancelled by user.';
        Exit;
      end;
    end
    else
    begin
      if MsgBox('wimgv ' + InstalledVer + ' is already installed.' + #13#10 +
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
    if MsgBox('Make wimgv your default image viewer?' + #13#10#13#10 +
              'Windows will open wimgv''s settings page. Click "Set default" there.',
              mbConfirmation, MB_YESNO) = IDYES then
      ShellExecAsOriginalUser('open', 'ms-settings:defaultapps?registeredAppMachine=wimgv',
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
    RegDeleteValue(HKCU, Key + '\OpenWithProgids', 'wimgv.File');
    RegDeleteValue(HKCU, Key + '\OpenWithProgids', 'Viewer.File');
    if RegGetValueNames(HKCU, Key + '\OpenWithList', Names) then
      for I := 0 to GetArrayLength(Names) - 1 do
        if RegQueryStringValue(HKCU, Key + '\OpenWithList', Names[I], Data) then
          if (CompareText(Data, 'wimgv.exe') = 0) or (CompareText(Data, 'Viewer.exe') = 0) then
            RegDeleteValue(HKCU, Key + '\OpenWithList', Names[I]);
  end;
  RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\Applications\wimgv.exe');
  RegDeleteKeyIncludingSubkeys(HKCU, 'Software\Classes\Applications\Viewer.exe');
  RegDeleteKeyIncludingSubkeys(HKCU, 'Software\JoshViewer');
end;
