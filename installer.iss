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
AppMutex=AppTrackerUIMutex,AppTrackerBackgroundMutex
CloseApplications=force
OutputDir=installer_out
OutputBaseFilename=AppTracker Setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest

[Files]
Source: "dist_nuitka\tracker.dist\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "dist\{#MyExeUI}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyExeUI}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyExeUI}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Створити ярлик на робочому столі"; GroupDescription: "Додаткові ярлики:"; Flags: unchecked
Name: "autostart"; Description: "Запускати трекер разом із Windows"; GroupDescription: "Автозапуск:"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#MyAppName}Tracker"; ValueData: """{app}\{#MyExeTracker}"""; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#MyExeTracker}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\{#MyExeUI}"; Description: "Запустити {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\AppTracker');
    if DirExists(DataDir) then
    begin
      if MsgBox('Видалити також усю зібрану статистику та налаштування (time_log.json, винятки)?' + #13#10 + #13#10 +
                'Натисніть «Ні», щоб зберегти історію часу для майбутнього встановлення.',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      begin
        DelTree(DataDir, True, True, True);
      end;
    end;
  end;
end;