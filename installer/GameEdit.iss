; GameEdit Windows Installer Script (Inno Setup 6)
; Compiles dist\GameEdit\* into a single LZMA2-compressed Setup executable.

#define MyAppName "GameEdit"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "GameEdit Esports Suite"
#define MyAppExeName "GameEdit.exe"
#define MyAppId "{{8C5E9F1A-4D2B-4F81-9E3A-7B2C5D8A1F40}"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; Per-user install by default (no UAC required, installs to %LOCALAPPDATA%\Programs\GameEdit)
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist\installer
OutputBaseFilename=GameEdit_Setup_v{#MyAppVersion}
SetupIconFile=..\ui\assets\app_icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName} — Esports Suite
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no
MinVersion=10.0

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; Strictly ship ONLY the clean PyInstaller customer release (never owner_tools / private keys!)
Source: "..\dist\GameEdit\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\GameEdit\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Clean up PyWebView cache if any remains in install folder; user saves in %APPDATA%\GameEdit remain intact unless removed manually
Type: filesandordirs; Name: "{app}\_internal\__pycache__"
