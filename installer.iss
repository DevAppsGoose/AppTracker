#define MyAppName "AppTracker"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "Local"
#define MyExeTracker "AppTracker.exe"
#define MyExeUI "AppTrackerUI.exe"

[Setup]
AppId={{8C7E2E4A-4B1B-4C7A-9F2A-3D6E5B1A9012}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
DirExistsWarning=no
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#MyExeUI}
CloseApplications=force
OutputDir=installer_out
OutputBaseFilename=AppTracker Setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest

[Files]
Source: "dist_nuitka\tracker.dist\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "dist_nuitka_ui\ui.dist\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyExeUI}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyExeUI}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Створити ярлик на робочому столі"; GroupDescription: "Додаткові ярлики:"; Flags: unchecked
Name: "autostart"; Description: "Запускати трекер разом із Windows"; GroupDescription: "Автозапуск:"

[Run]
Filename: "schtasks.exe"; Parameters: "/Create /TN ""AppTracker"" /TR ""\""{app}\{#MyExeTracker}\"""" /SC ONLOGON /DELAY 0000:15 /F"; Flags: runhidden; Tasks: autostart
Filename: "{app}\{#MyExeTracker}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\{#MyExeUI}"; Description: "Запустити {#MyAppName}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "schtasks.exe"; Parameters: "/Delete /TN ""AppTracker"" /F"; Flags: runhidden; RunOnceId: "DeleteAppTrackerTask"

[Code]
procedure CloseProcessByName(const ExeName: String);
var
  WbemLocator, WbemServices, ProcessSet, Process: Variant;
  i: Integer;
begin
  try
    WbemLocator := CreateOleObject('WbemScripting.SWbemLocator');
    WbemServices := WbemLocator.ConnectServer('', 'root\CIMV2');
    ProcessSet := WbemServices.ExecQuery('SELECT * FROM Win32_Process WHERE Name = "' + ExeName + '"');
    for i := 0 to ProcessSet.Count - 1 do
    begin
      Process := ProcessSet.ItemIndex(i);
      Process.Terminate(0);
    end;
  except
  end;
end;

function InitializeSetup(): Boolean;
begin
  CloseProcessByName('{#MyExeTracker}');
  CloseProcessByName('{#MyExeUI}');
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    CloseProcessByName('{#MyExeTracker}');
    CloseProcessByName('{#MyExeUI}');
  end;

  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\AppTracker');
    if DirExists(DataDir) then
    begin
      if MsgBox('Видалити також усю зібрану статистику та налаштування (time_log.json, винятки, тему)?' + #13#10 + #13#10 +
                'Натисніть «Ні», щоб зберегти історію часу для майбутнього встановлення.',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      begin
        DelTree(DataDir, True, True, True);
      end;
    end;
  end;
end;