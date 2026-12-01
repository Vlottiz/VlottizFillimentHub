; Orbit-Setup.exe: installs Orbit for you (no admin needed) in %LOCALAPPDATA%\Programs\Orbit,
; with Start menu and desktop shortcuts and an uninstaller in Windows Settings -> Apps.
; Built by GitHub Actions:  iscc packaging\orbit.iss   (needs dist\Orbit.exe and ORBIT_VERSION set)
;
; Your filaments, profiles, spools and settings are NOT in the program folder: they live in
; %LOCALAPPDATA%\Orbit, so installing, updating or uninstalling never touches them.

#define AppVersion GetEnv("ORBIT_VERSION")
#if AppVersion == ""
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6F0B7A52-3C1E-4C8A-9D3B-0B5E2A1C9F41}
AppName=Orbit
AppVersion={#AppVersion}
AppVerName=Orbit {#AppVersion}
AppPublisher=VlottizFF
AppPublisherURL=https://github.com/Vlottiz/VlottizFillimentHub
AppSupportURL=https://github.com/Vlottiz/VlottizFillimentHub/issues
DefaultDirName={localappdata}\Programs\Orbit
DisableDirPage=auto
DefaultGroupName=Orbit
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Orbit-Setup
SetupIconFile=orbit.ico
UninstallDisplayIcon={app}\Orbit.exe
UninstallDisplayName=Orbit
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Put an Orbit shortcut on the desktop"
Name: "startup"; Description: "Start Orbit quietly when I sign in (so Orca's print counting always works)"; Flags: unchecked

[InstallDelete]
; leftovers of an in-app update
Type: files; Name: "{app}\Orbit.old.exe"
Type: files; Name: "{app}\Orbit.new.exe"

[Files]
Source: "..\dist\Orbit.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Orbit"; Filename: "{app}\Orbit.exe"; Comment: "Filaments, profiles and spools for OrcaSlicer"
Name: "{autodesktop}\Orbit"; Filename: "{app}\Orbit.exe"; Tasks: desktopicon

[Registry]
; the same entry as Orbit's own "Start with Windows" switch in its tray menu
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Orbit"; \
  ValueData: """{app}\Orbit.exe"" --background"; Tasks: startup; Flags: uninsdeletevalue

[Run]
Filename: "{app}\Orbit.exe"; Description: "Open Orbit now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM Orbit.exe"; Flags: runhidden; RunOnceId: "StopOrbit"

[Code]
// Close a running Orbit (it may be in the tray with no window) so its exe can be replaced.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM Orbit.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(800);
  Result := '';
end;
