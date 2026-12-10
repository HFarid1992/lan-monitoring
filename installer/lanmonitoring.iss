; Lan Monitoring - per-user installer (Inno Setup 6).
;
; Installs into %LOCALAPPDATA%\Programs\LanMonitoring with no administrator
; prompt, adds a Start Menu shortcut, an optional desktop shortcut and an
; optional start-with-Windows shortcut, and registers a normal uninstaller.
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
Name: "startup"; Description: "Start {#AppName} when Windows starts (this user)"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\README.en.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.ar.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
; --enable-startup writes the shortcut in the user's Startup folder, the same
; switch the dashboard uses, so both paths agree.
Filename: "{app}\{#AppExe}"; Parameters: "--enable-startup"; Flags: runhidden waituntilterminated; Tasks: startup
Filename: "{app}\{#AppExe}"; Description: "Open {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\{#AppExe}"; Parameters: "--disable-startup"; Flags: runhidden waituntilterminated; RunOnceId: "DisableStartup"

[UninstallDelete]
; Only the files the app writes next to itself inside the install folder.
Type: filesandordirs; Name: "{app}\_internal\__pycache__"

[Code]
function InitializeSetup(): Boolean;
begin
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
  begin
    // Nothing is deleted from {userappdata}\LanMonitoring on purpose: the data
    // folder is the user's, and an uninstall or a reinstall must not lose it.
  end;
end;
