#define MyAppName "AppTracker"
#define MyAppVersion "1.2.0"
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
PrivilegesRequired=lowest
ShowLanguageDialog=yes
LanguageDetectionMethod=uilanguage

; Inno Setup 6.6+ follows the Windows light/dark setting; older 6.x uses plain modern
#if Ver >= EncodeVer(6,6,0)
WizardStyle=modern dynamic
#else
WizardStyle=modern
#endif

; Branding: put the BMP files next to this script and remove the leading ";"
; Large side image: 430x824 px. Small top-right image: 124x124 px (6.6+, 200% scaling)
;WizardImageFile=wizard_large.bmp
;WizardSmallImageFile=wizard_small.bmp
; Optional dark-mode versions (6.6+ only)
;WizardImageFileDynamicDark=wizard_large_dark.bmp
;WizardSmallImageFileDynamicDark=wizard_small_dark.bmp

[Languages]
; English comes first: it is the fallback when the Windows language matches none of these
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "uk"; MessagesFile: "compiler:Languages\Ukrainian.isl"
Name: "pl"; MessagesFile: "compiler:Languages\Polish.isl"
Name: "de"; MessagesFile: "compiler:Languages\German.isl"
Name: "it"; MessagesFile: "compiler:Languages\Italian.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
; European Portuguese; for Brazilian use compiler:Languages\BrazilianPortuguese.isl
Name: "pt"; MessagesFile: "compiler:Languages\Portuguese.isl"

[CustomMessages]
en.DesktopIcon=Create a desktop shortcut
en.ShortcutsGroup=Additional shortcuts:
en.Autostart=Start the tracker with Windows
en.AutostartGroup=Startup:
en.LaunchApp=Launch %1
en.DeleteData=Also delete all collected statistics and settings (time_log.json, hidden apps, theme)?%n%nClick “No” to keep your time history for a future installation.

uk.DesktopIcon=Створити ярлик на робочому столі
uk.ShortcutsGroup=Додаткові ярлики:
uk.Autostart=Запускати трекер разом із Windows
uk.AutostartGroup=Автозапуск:
uk.LaunchApp=Запустити %1
uk.DeleteData=Видалити також усю зібрану статистику та налаштування (time_log.json, винятки, тему)?%n%nНатисніть «Ні», щоб зберегти історію часу для майбутнього встановлення.

pl.DesktopIcon=Utwórz skrót na pulpicie
pl.ShortcutsGroup=Dodatkowe skróty:
pl.Autostart=Uruchamiaj rejestrator razem z Windows
pl.AutostartGroup=Autostart:
pl.LaunchApp=Uruchom %1
pl.DeleteData=Usunąć także wszystkie zebrane statystyki i ustawienia (time_log.json, ukryte programy, motyw)?%n%nKliknij „Nie”, aby zachować historię czasu na potrzeby przyszłej instalacji.

de.DesktopIcon=Desktop-Verknüpfung erstellen
de.ShortcutsGroup=Zusätzliche Verknüpfungen:
de.Autostart=Tracker mit Windows starten
de.AutostartGroup=Autostart:
de.LaunchApp=%1 starten
de.DeleteData=Auch alle erfassten Statistiken und Einstellungen löschen (time_log.json, versteckte Apps, Design)?%n%nMit „Nein“ bleibt der Zeitverlauf für eine spätere Installation erhalten.

it.DesktopIcon=Crea un collegamento sul desktop
it.ShortcutsGroup=Collegamenti aggiuntivi:
it.Autostart=Avvia il monitoraggio con Windows
it.AutostartGroup=Avvio automatico:
it.LaunchApp=Avvia %1
it.DeleteData=Eliminare anche tutte le statistiche e le impostazioni (time_log.json, app nascoste, tema)?%n%nScegli “No” per conservare la cronologia per una futura installazione.

fr.DesktopIcon=Créer un raccourci sur le Bureau
fr.ShortcutsGroup=Raccourcis supplémentaires :
fr.Autostart=Lancer le suivi au démarrage de Windows
fr.AutostartGroup=Démarrage automatique :
fr.LaunchApp=Lancer %1
fr.DeleteData=Supprimer aussi toutes les statistiques et tous les paramètres (time_log.json, applis masquées, thème) ?%n%nCliquez sur « Non » pour conserver l’historique pour une prochaine installation.

es.DesktopIcon=Crear un acceso directo en el escritorio
es.ShortcutsGroup=Accesos directos adicionales:
es.Autostart=Iniciar el registro con Windows
es.AutostartGroup=Inicio automático:
es.LaunchApp=Iniciar %1
es.DeleteData=¿Eliminar también todas las estadísticas y los ajustes (time_log.json, apps ocultas, tema)?%n%nPulsa «No» para conservar el historial para una futura instalación.

pt.DesktopIcon=Criar um atalho no ambiente de trabalho
pt.ShortcutsGroup=Atalhos adicionais:
pt.Autostart=Iniciar o monitor com o Windows
pt.AutostartGroup=Arranque automático:
pt.LaunchApp=Iniciar %1
pt.DeleteData=Eliminar também todas as estatísticas e definições (time_log.json, aplicações ocultas, tema)?%n%nClique em «Não» para manter o histórico para uma futura instalação.

[Files]
Source: "tracker.dist\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "ui.dist\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyExeUI}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyExeUI}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopIcon}"; GroupDescription: "{cm:ShortcutsGroup}"; Flags: unchecked
Name: "autostart"; Description: "{cm:Autostart}"; GroupDescription: "{cm:AutostartGroup}"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "AppTracker"; ValueData: """{app}\{#MyExeUI}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#MyExeTracker}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\{#MyExeUI}"; Description: "{cm:LaunchApp,{#MyAppName}}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "schtasks.exe"; Parameters: "/Delete /TN ""AppTracker"" /F"; Flags: runhidden; RunOnceId: "DeleteAppTrackerTask"

[Code]
// [patch:installer-lang]
// Hands the chosen language to the app; the app merges it into settings.json.
procedure CurStepChanged(CurStep: TSetupStep);
var
  DataDir: String;
begin
  if CurStep = ssPostInstall then
  begin
    DataDir := ExpandConstant('{localappdata}\AppTracker');
    if ForceDirectories(DataDir) then
      if not SaveStringToFile(DataDir + '\install_lang.txt', ActiveLanguage, False) then
        Log('Could not save the selected language');
  end;
end;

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
      if MsgBox(CustomMessage('DeleteData'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      begin
        DelTree(DataDir, True, True, True);
      end;
    end;
  end;
end;
