#define AppName "CAM_REC Desktop Suite"
#define AppVersion "1.2.5"
#define AppPublisher "CAM_REC"

[Setup]
AppId={{6EF0AC9C-70C6-44EF-9492-E54DD8437AF4}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\CAM_REC
DefaultGroupName=CAM_REC
PrivilegesRequired=lowest
OutputDir=..\build
OutputBaseFilename=CAM_REC-Windows-Setup-x64
SetupIconFile=cam-rec-mirror.ico
UninstallDisplayIcon={app}\CAM_REC.exe
ArchitecturesInstallIn64BitMode=x64compatible
ChangesEnvironment=yes
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Files]
Source: "..\dist\CAM_REC.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\record-toggle.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\camrec.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\CAM_REC-Mirror.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\CAM_REC-Phone-Controls.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\build\platform-tools\*"; DestDir: "{app}\platform-tools"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\build\scrcpy\*"; DestDir: "{app}\scrcpy"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\build\CAM_REC-Windows-README.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\CAM_REC Screen Recorder"; Filename: "{app}\CAM_REC.exe"
Name: "{group}\CAM_REC Phone Mirror"; Filename: "{app}\CAM_REC-Mirror.exe"
Name: "{group}\CAM_REC Phone Controls"; Filename: "{app}\CAM_REC-Phone-Controls.exe"
Name: "{autodesktop}\CAM_REC Screen Recorder"; Filename: "{app}\CAM_REC.exe"; Tasks: desktopicon
Name: "{autodesktop}\CAM_REC Phone Mirror"; Filename: "{app}\CAM_REC-Mirror.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Run]
Filename: "{app}\CAM_REC.exe"; Description: "Launch CAM_REC"; Flags: postinstall nowait skipifsilent

[Code]
procedure AddCamRecPath();
var
  ExistingPath, AppPath: string;
begin
  AppPath := ExpandConstant('{app}');
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', ExistingPath) then
    ExistingPath := '';
  if Pos(';' + Lowercase(AppPath) + ';', ';' + Lowercase(ExistingPath) + ';') = 0 then
  begin
    if ExistingPath <> '' then
      ExistingPath := ExistingPath + ';';
    RegWriteExpandStringValue(HKCU, 'Environment', 'Path', ExistingPath + AppPath);
  end;
end;

procedure RemoveCamRecPath();
var
  ExistingPath, AppPath, Entry, UpdatedPath: string;
  Separator: Integer;
begin
  AppPath := ExpandConstant('{app}');
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', ExistingPath) then
    exit;
  UpdatedPath := '';
  while ExistingPath <> '' do
  begin
    Separator := Pos(';', ExistingPath);
    if Separator = 0 then
    begin
      Entry := ExistingPath;
      ExistingPath := '';
    end
    else
    begin
      Entry := Copy(ExistingPath, 1, Separator - 1);
      Delete(ExistingPath, 1, Separator);
    end;
    if CompareText(Trim(Entry), AppPath) <> 0 then
    begin
      if UpdatedPath <> '' then
        UpdatedPath := UpdatedPath + ';';
      UpdatedPath := UpdatedPath + Entry;
    end;
  end;
  RegWriteExpandStringValue(HKCU, 'Environment', 'Path', UpdatedPath);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    AddCamRecPath();
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    RemoveCamRecPath();
end;
