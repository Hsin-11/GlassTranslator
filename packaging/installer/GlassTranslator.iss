#ifndef AppVersion
  #define AppVersion "0.4.30"
#endif

#define AppName "Glass Translator"
#define AppPublisher "Glass Translator Project"
#define ProjectRoot AddBackslash(SourcePath) + "..\.."
#define VCRedistPath ProjectRoot + "\installer\prerequisites\vc_redist.x64.exe"

[Setup]
AppId={{B6F8F812-94EE-43C8-AC0E-0F322E2F279A}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\GlassTranslator
DefaultGroupName=Glass Translator
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
OutputDir={#ProjectRoot}\release\installer
OutputBaseFilename=GlassTranslator_Setup_x64_v{#AppVersion}
SetupIconFile={#ProjectRoot}\assets\glass_translator.ico
UninstallDisplayIcon={app}\GlassTranslator.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
Uninstallable=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
; List the temporary prerequisite first because SolidCompression is enabled.
; This allows ExtractTemporaryFile to reach it without decompressing the full app payload first.
; Place the official Microsoft x64 redistributable at installer\prerequisites\vc_redist.x64.exe.
Source: "{#VCRedistPath}"; Flags: dontcopy

; The application payload comes from the already-tested portable staging folder.
Source: "{#ProjectRoot}\release\staging\GlassTranslator\*"; DestDir: "{app}"; Excludes: "Run_Portable.bat"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Glass Translator"; Filename: "{app}\GlassTranslator.exe"
Name: "{autodesktop}\Glass Translator"; Filename: "{app}\GlassTranslator.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\GlassTranslator.exe"; Description: "Launch Glass Translator"; Flags: postinstall nowait skipifsilent

[Code]
const
  VCRuntimeRegKey = 'SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64';

function IsVCRedistCurrent: Boolean;
var
  InstalledFlag: Cardinal;
  RegMajor, RegMinor, RegBuild, RegRevision: Cardinal;
  FileMajor, FileMinor, FileRevision, FileBuild: Word;
  InstalledVersion, RequiredVersion: Int64;
begin
  Result := False;

  if not RegQueryDWordValue(HKLM64, VCRuntimeRegKey, 'Installed', InstalledFlag) then
    Exit;
  if InstalledFlag <> 1 then
    Exit;

  if not RegQueryDWordValue(HKLM64, VCRuntimeRegKey, 'Major', RegMajor) then Exit;
  if not RegQueryDWordValue(HKLM64, VCRuntimeRegKey, 'Minor', RegMinor) then Exit;
  if not RegQueryDWordValue(HKLM64, VCRuntimeRegKey, 'Bld', RegBuild) then Exit;
  if not RegQueryDWordValue(HKLM64, VCRuntimeRegKey, 'Rbld', RegRevision) then Exit;

  { Compare the installed runtime against the version of the redistributable
    embedded in this Setup. If its file version cannot be read, trust the
    Installed registry flag rather than attempting a potentially unnecessary
    downgrade/repair. }
  if not GetVersionComponents(
    ExpandConstant('{tmp}\vc_redist.x64.exe'),
    FileMajor, FileMinor, FileRevision, FileBuild) then
  begin
    Result := True;
    Exit;
  end;

  InstalledVersion := PackVersionComponents(
    Word(RegMajor), Word(RegMinor), Word(RegBuild), Word(RegRevision));
  RequiredVersion := PackVersionComponents(
    FileMajor, FileMinor, FileRevision, FileBuild);

  Result := ComparePackedVersion(InstalledVersion, RequiredVersion) >= 0;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ErrorCode: Integer;
  RedistPath: String;
begin
  Result := '';

  // Extract the bundled redistributable into Inno Setup's temporary directory.
  // It is not copied into the GlassTranslator installation directory.
  ExtractTemporaryFile('vc_redist.x64.exe');

  if IsVCRedistCurrent then
    Exit;

  RedistPath := ExpandConstant('{tmp}\vc_redist.x64.exe');

  { Keep the main application install per-user (PrivilegesRequired=lowest),
    but request elevation only for Microsoft's machine-wide runtime installer. }
  if not ShellExec(
    'runas', RedistPath, '/install /quiet /norestart', '',
    SW_HIDE, ewWaitUntilTerminated, ErrorCode) then
  begin
    Result := 'Could not start Microsoft Visual C++ Redistributable (x64). ' +
      SysErrorMessage(ErrorCode) +
      '. Approve the Windows elevation prompt and run Setup again.';
    Exit;
  end;

  if ErrorCode = 3010 then
  begin
    NeedsRestart := True;
    Result := 'Microsoft Visual C++ Runtime was installed, but Windows requires a restart. ' +
      'Restart Windows, then run GlassTranslator Setup again.';
    Exit;
  end;

  if ErrorCode <> 0 then
  begin
    Result := 'Microsoft Visual C++ Runtime installation failed. Exit code: ' +
      IntToStr(ErrorCode) + '.';
    Exit;
  end;

  if not IsVCRedistCurrent then
  begin
    Result := 'The Microsoft Visual C++ Runtime installer finished, but the required x64 runtime version was not detected.';
    Exit;
  end;
end;
