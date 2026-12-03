; Inno Setup script (needs Inno Setup 6.3 or newer). Build with build_windows.bat, or by hand:
;   iscc /DArch=x64 packaging\HomsScanner.iss   -> dist\HomsScanner-Setup-x64.exe  (64-bit Windows only)
;   iscc /DArch=x86 packaging\HomsScanner.iss   -> dist\HomsScanner-Setup-x86.exe  (32-bit AND 64-bit Windows)
; The x86 installer installs the 32-bit program on 64-bit Windows too (WIA/TWAIN keep working).
; Per-user install (no administrator rights needed). Registers:
;   * start with Windows (HKCU Run)
;   * homsscan://start  -> lets the web page start the service when it is not running
#ifndef Arch
  #define Arch "x64"
#endif
#define AppName "HomsScanner"
#define AppVersion "1.0.0"

[Setup]
AppId={{6F1D2B5C-8E4A-4C57-9A0B-3C7D5E1A9F42}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Homs Governorate
DefaultDirName={localappdata}\Programs\{#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=HomsScanner-Setup-{#Arch}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#AppName}.exe
#if Arch == "x86"
; 32-bit program: allowed on every x86-compatible Windows (32-bit and 64-bit); installed in 32-bit mode.
ArchitecturesAllowed=x86compatible
#else
; 64-bit program: refuses to install on 32-bit Windows with a clear message.
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
#endif

[Languages]
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"

[Files]
Source: "..\dist\{#Arch}\HomsScanner\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\{#AppName} (الإعدادات)"; Filename: "{app}\{#AppName}.exe"; Parameters: "--settings"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "HomsScanner"; ValueData: """{app}\{#AppName}.exe"" --background"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\homsscan"; ValueType: string; ValueData: "URL:HomsScanner"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\homsscan"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""
Root: HKCU; Subkey: "Software\Classes\homsscan\shell\open\command"; ValueType: string; ValueData: """{app}\{#AppName}.exe"" --background ""%1"""

[Run]
Filename: "{app}\{#AppName}.exe"; Parameters: "--settings"; Description: "تشغيل الخدمة وفتح الإعدادات"; Flags: nowait postinstall skipifsilent

[Code]
procedure StopRunningService();
var
  code: Integer;
begin
  Exec('taskkill.exe', '/F /IM HomsScanner.exe', '', SW_HIDE, ewWaitUntilTerminated, code);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then StopRunningService();
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then StopRunningService();
end;
