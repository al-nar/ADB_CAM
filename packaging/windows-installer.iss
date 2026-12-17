#define AppName "AL-LINK Desktop Suite"
#define AppVersion "1.2.9"
#define AppPublisher "AL-LINK"

[Setup]
AppId={{6EF0AC9C-70C6-44EF-9492-E54DD8437AF4}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\CAM_REC
DefaultGroupName=AL-LINK
PrivilegesRequired=lowest
OutputDir=..\build
OutputBaseFilename=AL-LINK-Windows-Setup-x64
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
Source: "..\build\ffmpeg\*"; DestDir: "{app}\ffmpeg"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\build\platform-tools\*"; DestDir: "{app}\platform-tools"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\build\scrcpy\*"; DestDir: "{app}\scrcpy"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\build\AL-LINK-Windows-README.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\AL-LINK Screen Recorder"; Filename: "{app}\CAM_REC.exe"
Name: "{group}\AL-LINK Phone Mirror"; Filename: "{app}\CAM_REC-Mirror.exe"
Name: "{group}\AL-LINK Phone Controls"; Filename: "{app}\CAM_REC-Phone-Controls.exe"
Name: "{autodesktop}\AL-LINK Screen Recorder"; Filename: "{app}\CAM_REC.exe"; Tasks: desktopicon
Name: "{autodesktop}\AL-LINK Phone Mirror"; Filename: "{app}\CAM_REC-Mirror.exe"; Tasks: desktopicon
Name: "{userstartup}\AL-LINK Phone Mirror"; Filename: "{app}\CAM_REC-Mirror.exe"; Parameters: "--start-minimized"; Tasks: startatlogin

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "startatlogin"; Description: "Start Phone Mirror when I sign in to Windows (minimized)"; GroupDescription: "Startup:"; Flags: checkedonce
Name: "firewall"; Description: "Allow AL-LINK phone connections through Windows Firewall (TCP 28743, 28745, 28747, 28748)"; GroupDescription: "Network access:"; Flags: checkedonce

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""if (-not (Get-NetFirewallRule -DisplayName 'AL-LINK Desktop Suite Phone Ports' -ErrorAction SilentlyContinue)) {{ New-NetFirewallRule -DisplayName 'AL-LINK Desktop Suite Phone Ports' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 28743,28745,28747,28748 -RemoteAddress LocalSubnet,100.64.0.0/10 -Profile Any -ErrorAction Stop }}; Get-NetFirewallRule -DisplayName 'CAM_REC Desktop Suite Phone Ports' -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction SilentlyContinue"""; Verb: runas; Flags: shellexec runhidden waituntilterminated; Tasks: firewall
Filename: "{app}\CAM_REC.exe"; Description: "Launch AL-LINK"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""Get-NetFirewallRule -DisplayName 'AL-LINK Desktop Suite Phone Ports' -ErrorAction SilentlyContinue | Remove-NetFirewallRule -ErrorAction Stop"""; Verb: runas; Flags: shellexec runhidden waituntilterminated; RunOnceId: "RemoveAlLinkFirewallRule"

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
