; Inno Setup 6 Installer Script for 听析 (HearParse)
; Compiled automatically by scripts/build_windows.ps1:
;   ISCC.exe /DAppVersion=1.0.0 /DSourceDir=..\dist\HearParse /DOutputDir=..\release /DVariantSuffix= installer\hearparse.iss

#ifndef AppVersion
  #define AppVersion "1.4.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\HearParse"
#endif
#ifndef OutputDir
  #define OutputDir "..\release"
#endif
#ifndef VariantSuffix
  #define VariantSuffix ""
#endif

#define AppName "听析 HearParse"
#define AppExeName "HearParse.exe"
#define AppPublisher "听析 HearParse（作者：马克杯温水）"
#define AppURL "https://github.com/zzhqqa478850-lang/hearparse"

[Setup]
AppId={{7D4A9C1E-52B8-4E6A-9F13-8C2D6B4E1A90}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
AppUpdatesURL={#AppURL}
DefaultDirName={autopf}\HearParse
DefaultGroupName={#AppName}
AllowNoIcons=yes
; Non-admin per-user install by default (fast, zero UAC hurdle; user can also elevate with /ALLUSERS)
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=HearParse-{#AppVersion}-win-x64{#VariantSuffix}-Setup
SetupIconFile=..\assets\icons\hearparse.ico
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
; High compression shrinks ONNX & runtime footprint while keeping install quick
Compression=lzma2/normal
SolidCompression=no
LZMAUseSeparateProcess=yes
DiskSpanning=no
WizardStyle=modern
DisableProgramGroupPage=yes
CloseApplications=yes
RestartApplications=no
VersionInfoVersion={#AppVersion}.0
VersionInfoProductName={#AppName}
VersionInfoDescription=听析 (HearParse) 离线实时会议需求助手安装程序

[Languages]
; Prefer Simplified Chinese if installed in Inno Setup, always fall back to English cleanly
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式 (Create Desktop shortcut)"; GroupDescription: "附加任务 (Additional options):"
Name: "autostart"; Description: "开机自动启动 (Launch at Windows startup)"; GroupDescription: "附加任务 (Additional options):"; Flags: unchecked

[Files]
; Explicitly verify core & console companion executables exist at installer compile time
Source: "{#SourceDir}\HearParse.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\hearparse-wait.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\hearparse-mcp.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{group}\卸载 {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "HearParse"; ValueData: """{app}\{#AppExeName}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#AppExeName}"; Description: "立即启动 {#AppName} (Launch now)"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal\__pycache__"

[Code]
function IsWebView2Installed(): Boolean;
var
  ver: String;
begin
  Result :=
    RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', ver) or
    RegQueryStringValue(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', ver) or
    RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', ver);
  if Result and (ver = '') then
    Result := False;
end;

function InitializeSetup(): Boolean;
begin
  Result := True;
  if not IsWebView2Installed() then
  begin
    if MsgBox(
      '未检测到 Microsoft Edge WebView2 运行时（Windows 11 已自带）。' + #13#10 +
      '没有它时，听析仍可回退使用默认浏览器打开，但推荐安装 WebView2 以获得原生独立窗口体验。' + #13#10 + #13#10 +
      '是否继续安装？',
      mbConfirmation, MB_YESNO
    ) = IDNO then
      Result := False;
  end;
end;
