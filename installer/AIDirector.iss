; AI Director Setup: one file for a teammate's PC.
;
;   powershell -ExecutionPolicy Bypass -File installer\build.ps1       -> installer\Output\AI Director Setup.exe
;
; The Setup carries (unless built with -NoRuntime) the programs the app needs in <install folder>\runtime
; (Python with the app's packages, Node.js, ffmpeg, Git) and the app itself in <install folder>\app: the
; code with its git history, the built page and the Remotion packages (prepare-app.ps1). Installing copies
; them and creates the app's Python environment, with no window and no internet. Lemo-Opuscar installs from
; inside the app on its first start.
;
; Without the bundled app (or if creating the environment fails), it runs install.ps1 in a window as before:
; it downloads the code from GitHub and prepares everything, installing what is missing.
; An existing install keeps its code (the app updates itself: Settings > Updates).
; Shortcuts go on the desktop and in the Start menu. No administrator rights: everything is for this Windows user.

#ifndef Branch
  #define Branch "main"
#endif
#ifndef Repo
  #define Repo "https://github.com/s0pheap/ai-director.git"
#endif
#define Name "AI Director"
#define Version GetDateTimeString('yyyy.mm.dd', '', '')

[Setup]
AppId={{375D8D7C-53C3-4CE1-AD2C-9554AE11EA81}
AppName={#Name}
AppVersion={#Version}
AppPublisher=AI Director team
DefaultDirName={localappdata}\Programs\{#Name}
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=Output
OutputBaseFilename={#Name} Setup
SetupIconFile=..\desktop\assets\icon.ico
UninstallDisplayIcon={app}\icon.ico
UninstallDisplayName={#Name}
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
CloseApplications=no

[Files]
Source: "..\install.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\desktop\assets\icon.ico"; DestDir: "{app}"; Flags: ignoreversion
#ifdef Runtime
; Python (with the app's packages), Node.js, ffmpeg and Git: install.ps1 and the app put them first on PATH
Source: "{#Runtime}\*"; DestDir: "{app}\runtime"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif
#ifdef App
; the app, ready to run; skipped when this PC already has it (its own, possibly newer, copy stays)
Source: "{#App}\*"; DestDir: "{app}\app"; Check: not HadApp; \
  Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
#endif
#ifdef VoiceClip
; the team's narration voice (not in the public repo): voxcpm_tts clones it by default
Source: "{#VoiceClip}"; DestDir: "{localappdata}\OpenMontageDesktop\voice"; DestName: "reference.wav"; Flags: ignoreversion
#endif

[Run]
; install.ps1 runs from [Code] (CurStepChanged), so a failed install can take the shortcuts back
Filename: "{app}\app\.venv\Scripts\pythonw.exe"; Parameters: "-m desktop --window"; WorkingDir: "{app}\app"; \
  Description: "Open AI Director"; Flags: postinstall nowait skipifsilent skipifdoesntexist

[Icons]
Name: "{autodesktop}\{#Name}"; Filename: "{app}\app\.venv\Scripts\pythonw.exe"; Parameters: "-m desktop --window"; \
  WorkingDir: "{app}\app"; IconFilename: "{app}\icon.ico"; Comment: "{#Name}"
Name: "{autoprograms}\{#Name}"; Filename: "{app}\app\.venv\Scripts\pythonw.exe"; Parameters: "-m desktop --window"; \
  WorkingDir: "{app}\app"; IconFilename: "{app}\icon.ico"; Comment: "{#Name}"

[Code]
var
  AppWasThere: Boolean;

function HadApp(): Boolean;
begin
  Result := AppWasThere;
end;

// The bundled app is in place: create its Python environment from the bundled Python, with no window.
function FinishBundledApp(): Boolean;
var
  ResultCode: Integer;
  Python, AppDir: String;
begin
  Result := False;
  AppDir := ExpandConstant('{app}\app');
  Python := ExpandConstant('{app}\runtime\python\python.exe');
  if not (FileExists(AppDir + '\desktop\ui\dist\index.html') and FileExists(Python)) then
    Exit;
  if not FileExists(AppDir + '\.venv\Scripts\pythonw.exe') then
  begin
    WizardForm.StatusLabel.Caption := 'Setting up AI Director''s Python environment...';
    if not Exec(Python, '-m venv --system-site-packages .venv', AppDir, SW_HIDE, ewWaitUntilTerminated, ResultCode) then
      Exit;
  end;
  // quick proof that the app's packages load
  Result := Exec(AppDir + '\.venv\Scripts\python.exe', '-c "import desktop.server"', AppDir, SW_HIDE,
                 ewWaitUntilTerminated, ResultCode) and (ResultCode = 0);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  Params: String;
begin
  if CurStep = ssInstall then
    AppWasThere := DirExists(ExpandConstant('{app}\app\.git'));
  if CurStep = ssPostInstall then
  begin
    if FinishBundledApp() then
      Exit;
    WizardForm.StatusLabel.Caption :=
      'Installing AI Director and what it needs (a window shows the progress; this takes several minutes)...';
    Params := '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\install.ps1') + '"' +
              ' -Dir "' + ExpandConstant('{app}\app') + '" -Repo "{#Repo}" -Branch "{#Branch}" -NoShortcut';
    if not WizardSilent() then
      Params := Params + ' -PauseOnError';  // silent (/VERYSILENT, the GitHub test): nobody to press a key
    if not Exec('powershell.exe', Params, '', SW_SHOW, ewWaitUntilTerminated, ResultCode) then
      ResultCode := -1;
    if (ResultCode <> 0) or not FileExists(ExpandConstant('{app}\app\.venv\Scripts\pythonw.exe')) then
    begin
      // no app to open: don't leave shortcuts that do nothing
      DeleteFile(ExpandConstant('{autodesktop}\{#Name}.lnk'));
      DeleteFile(ExpandConstant('{autoprograms}\{#Name}.lnk'));
      // Suppressible: a silent install (/SUPPRESSMSGBOXES) must not wait on a box nobody sees
      SuppressibleMsgBox('AI Director did not finish installing, so no shortcut was made.' #13#10#13#10 +
             'Check your internet connection and run AI Director Setup again: it picks up where it stopped.' #13#10#13#10 +
             'If it fails again, send this file to the team:' #13#10 +
             ExpandConstant('{localappdata}\OpenMontageDesktop\install.log'), mbError, MB_OK, IDOK);
    end;
  end;
end;

function InitializeUninstall(): Boolean;
begin
  Result := True;
  if SuppressibleMsgBox('Close AI Director before uninstalling (right-click its tray icon, Quit).' #13#10#13#10 +
            'Continue?', mbConfirmation, MB_YESNO, IDYES) = IDNO then
    Result := False;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    // silent uninstall: keep everything (the safe answer)
    if SuppressibleMsgBox('Also delete your AI Director projects, the downloaded code, your saved keys and settings?' #13#10#13#10 +
              'Choose No to keep them (installing again later picks them up).',
              mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
    begin
      DelTree(ExpandConstant('{app}\app'), True, True, True);
      DelTree(ExpandConstant('{localappdata}\OpenMontageDesktop'), True, True, True);
      DelTree(ExpandConstant('{app}'), True, True, True);
    end;
  end;
end;
