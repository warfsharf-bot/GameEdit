; GameEdit Windows Installer Script (Inno Setup 6)
; Compiles dist\GameEdit\* into a single LZMA2-compressed Setup executable.
; Supports seamless in-place upgrades over any existing GameEdit installation:
; - Automatically detects the previous installation folder & skips folder prompt
; - Stops any running GameEdit.exe cleanly before replacing binaries
; - Removes stale _internal\ files while preserving all user data in %APPDATA%\GameEdit

#define MyAppName "GameEdit"
#ifndef MyAppVersion
  #define MyAppVersion "1.1.0"
#endif
#define MyAppPublisher "GameEdit Esports Suite"
#define MyAppExeName "GameEdit.exe"
#define MyAppGuid "{8C5E9F1A-4D2B-4F81-9E3A-7B2C5D8A1F40}"
#define MyAppId "{" + MyAppGuid

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; Upgrade-friendly settings: reuse previous folder & tasks, skip duplicate-folder warning
UsePreviousAppDir=yes
UsePreviousTasks=yes
DisableDirPage=auto
DirExistsWarning=no
DisableWelcomePage=no
; Install with Administrator privileges so GameEdit (uac_admin=True) launches seamlessly
PrivilegesRequired=admin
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
CloseApplications=force
CloseApplicationsFilter=*.exe,*.dll
RestartApplications=no
MinVersion=10.0

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Clean previous PyInstaller runtime files on upgrade so stale DLLs/assets never conflict;
; user profiles, crosshairs, OAuth tokens & PRO license live in %APPDATA%\GameEdit and stay untouched.
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\GameEdit.exe.ge_bak"
Type: files; Name: "{app}\GameEdit.exe.config.ge_bak"
Type: filesandordirs; Name: "{app}\_internal.ge_bak"

[Files]
; Strictly ship ONLY the clean PyInstaller customer release (never owner_tools / private keys!)
Source: "..\dist\GameEdit\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\GameEdit\GameEdit.exe.config"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\GameEdit\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent shellexec

[UninstallDelete]
; Clean up PyWebView cache if any remains in install folder; user saves in %APPDATA%\GameEdit remain intact unless removed manually
Type: filesandordirs; Name: "{app}\_internal\__pycache__"

[Code]
const
  UninstallSubKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#MyAppGuid}_is1';

function GetInstalledVersion(): String;
var
  Ver: String;
begin
  Result := '';
  if RegQueryStringValue(HKLM, UninstallSubKey, 'DisplayVersion', Ver) and (Ver <> '') then
  begin
    Result := Ver;
    Exit;
  end;
  if RegQueryStringValue(HKCU, UninstallSubKey, 'DisplayVersion', Ver) and (Ver <> '') then
  begin
    Result := Ver;
    Exit;
  end;
end;

function IsUpgradeInstall(): Boolean;
begin
  Result := GetInstalledVersion() <> '';
end;

procedure InitializeWizard();
var
  OldVer: String;
begin
  OldVer := GetInstalledVersion();
  if OldVer <> '' then
  begin
    if ActiveLanguage() = 'russian' then
    begin
      WizardForm.WelcomeLabel1.Caption := 'Обновление {#MyAppName} до версии {#MyAppVersion}';
      WizardForm.WelcomeLabel2.Caption :=
        'На этом компьютере уже установлена версия {#MyAppName} ' + OldVer + '.' + #13#10 + #13#10 +
        'Установщик автоматически обновит программу в текущей папке. ' +
        'Все ваши профили сенсы, прицелы, аккаунт Google и PRO-лицензия полностью сохранятся.' + #13#10 + #13#10 +
        'Нажмите «Далее», чтобы продолжить обновление.';
    end
    else
    begin
      WizardForm.WelcomeLabel1.Caption := 'Update {#MyAppName} to v{#MyAppVersion}';
      WizardForm.WelcomeLabel2.Caption :=
        '{#MyAppName} v' + OldVer + ' is already installed on this computer.' + #13#10 + #13#10 +
        'Setup will update the existing installation in place. ' +
        'All profiles, saved crosshairs, Google accounts, and PRO licenses will be preserved.' + #13#10 + #13#10 +
        'Click Next to continue.';
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Result := '';
  // Ensure any running GameEdit.exe (including WebView2 helpers) exits cleanly before replacing files
  Exec(
    ExpandConstant('{sys}\taskkill.exe'),
    '/F /T /IM {#MyAppExeName}',
    '',
    SW_HIDE,
    ewWaitUntilTerminated,
    ResultCode
  );
  Sleep(450);
end;
