; Lan Monitoring - per-user installer (Inno Setup 6).
;
; Installs into %LOCALAPPDATA%\Programs\LanMonitoring without an administrator
; prompt for the files themselves, adds a Start Menu shortcut, an optional
; desktop shortcut and an optional start-with-Windows shortcut, and registers a
; normal uninstaller.
;
; v1.7.0: the setup ALWAYS registers the Windows service LanMonitoring
; (LocalSystem, Automatic, starts at boot with nobody logged in) and starts it,
; with no choice offered, silent installs included. Registering a service needs
; administrator, so that one step raises a single UAC prompt at the end; the
; files themselves are still installed per-user. The service is removed again on
; uninstall, and any scheduled task left from an older version is removed by the
; app itself when the service is registered.
;
; It never touches %APPDATA%\LanMonitoring: that is the user's data (devices,
; settings, incidents, history) and it must survive an uninstall and a
; reinstall. The uninstaller deletes only what it installed.
;
; The exe is not code-signed, so Windows shows the SmartScreen warning on
; first run; that is expected and documented in the READMEs.
;
; Build (the CI does exactly this):
;   ISCC.exe /DAppVersion=1.7.0 /DSourceDir=..\dist-dir\LanMonitoring installer\lanmonitoring.iss

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist-dir\LanMonitoring"
#endif

#define AppName "Lan Monitoring"
#define AppExe "LanMonitoring.exe"

[Setup]
AppId={{8E1F3C24-7A6B-4E52-9E0B-2D6A5C1B7F31}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=EVAS
DefaultDirName={localappdata}\Programs\LanMonitoring
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\out
OutputBaseFilename=LanMonitoring-{#AppVersion}-setup
SetupIconFile=..\lanmonitoring.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName} {#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
; A running copy would keep the exe locked; let Windows close it for us.
CloseApplications=yes
RestartApplications=no
AllowNoIcons=yes
DisableDirPage=no
; The dashboard listens on 8080 for the LAN; no firewall rule is added here
; because the app itself is the only listener and the user may run it as SYSTEM.

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\README.en.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.ar.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
; v1.7.2: no start-with-Windows tick. The setup always registers the service,
; and the service already starts at boot with nobody logged in, so a Startup
; shortcut would only start a second copy that the single-instance guard kills.
Filename: "{app}\{#AppExe}"; Description: "Open {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallRun]

[UninstallDelete]
; Only the files the app writes next to itself inside the install folder.
Type: filesandordirs; Name: "{app}\_internal\__pycache__"

[Code]
const
  ServiceKey = 'SYSTEM\CurrentControlSet\Services\LanMonitoring';

function ServiceRegistered(): Boolean;
begin
  Result := RegKeyExists(HKEY_LOCAL_MACHINE, ServiceKey);
end;

// The app does the work: it registers or removes its own service, so the setup
// and the command line run exactly the same code. Only the elevation is the
// installer's job, and it is asked for here.
function RunElevated(Params: String; var ResultCode: Integer): Boolean;
begin
  Result := ShellExec('runas', ExpandConstant('{app}\{#AppExe}'), Params, '',
                      SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

procedure RegisterService();
var
  ResultCode: Integer;
  Params: String;
begin
  // {userappdata} is the folder of the person running the setup, not of
  // whoever answered the UAC prompt, so the service always opens the user's
  // own data folder.
  Params := '--install-service --data-dir "' + ExpandConstant('{userappdata}\LanMonitoring') + '"';
  if (not RunElevated(Params, ResultCode)) or (ResultCode <> 0) then
    SuppressibleMsgBox('Windows did not let the setup register the service (administrator approval is needed).'
      + #13#10 + #13#10 + 'The program is installed and works as before, but it will not start with Windows'
      + #13#10 + 'until the service is registered. Do it once from an administrator command line:'
      + #13#10 + #13#10 + ExpandConstant('{app}\{#AppExe}') + ' --install-service',
      mbInformation, MB_OK, IDOK);
end;

// v1.9.7: مهمة كل 5 دقايق بتراقب الخدمة وتقومها لو وقعت. البرنامج نفسه هو اللي
// بينشئها (نفس منطق الخدمة)، والمُثبِّت بيدّي التصريح بس.
procedure RegisterWatchdog();
var
  ResultCode: Integer;
begin
  if (not RunElevated('--install-watchdog --data-dir "' + ExpandConstant('{userappdata}\LanMonitoring') + '"', ResultCode)) or (ResultCode <> 0) then
    SuppressibleMsgBox('The service watchdog could not be installed.'
      + #13#10 + #13#10 + 'The program and the service work as before, but nothing restarts the service if it stops.'
      + #13#10 + 'Install it later from an administrator command line:'
      + #13#10 + #13#10 + ExpandConstant('{app}\{#AppExe}') + ' --install-watchdog',
      mbInformation, MB_OK, IDOK);
end;

// المراقب بيتشال قبل أي وقفة للخدمة، وإلا هيقومها في نص التثبيت أو الترقية.
procedure RemoveWatchdog();
var
  ResultCode: Integer;
begin
  RunElevated('--remove-watchdog', ResultCode);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  // Runs before the file copy, so a service left running by an older install is
  // stopped and removed before Windows looks for files in use.
  Result := '';
  // v1.9.7: the watchdog would restart the service while we are upgrading it
  RemoveWatchdog();
  if ServiceRegistered() then
    if not RunElevated('--remove-service', ResultCode) then
      Result := 'Lan Monitoring runs as a Windows service and could not be stopped.'
        + #13#10 + 'Stop it from services.msc (or run this setup as an administrator) and try again.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  if CurStep = ssInstall then
  begin
    // An older install may already run as the service, and a running exe cannot
    // be replaced. Stop and remove it here; it is registered again below.
    RemoveWatchdog();
    if ServiceRegistered() then
      if not RunElevated('--remove-service', ResultCode) then
        SuppressibleMsgBox('The running Lan Monitoring service could not be stopped, so the files may not be'
          + #13#10 + 'replaceable. Close it from services.msc and run the setup again.',
          mbInformation, MB_OK, IDOK);
  end
  else if CurStep = ssPostInstall then
  begin
    // Both run on a fresh install and on an upgrade: the task is recreated with
    // the new exe path every time, so an upgrade never leaves a stale one.
    RegisterService();
    RegisterWatchdog();
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ResultCode: Integer;
begin
  if CurUninstallStep = usUninstall then
  begin
    // The watchdog goes first, or it would start the service we are removing.
    RemoveWatchdog();
    // The service must go before its exe does, or Windows keeps a service that
    // points at a missing file.
    if ServiceRegistered() then
      RunElevated('--remove-service', ResultCode);
    // Nothing is deleted from {userappdata}\LanMonitoring on purpose: the data
    // folder is the user's, and an uninstall or a reinstall must not lose it.
  end;
end;
