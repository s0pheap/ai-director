; AI Director Setup: one file for a teammate's PC.
;
;   powershell -ExecutionPolicy Bypass -File installer\build.ps1       -> installer\Output\AI Director Setup.exe
;
; The Setup carries install.ps1, the icon and (unless built with -NoRuntime) the programs the app needs
; in <install folder>\runtime: Python with the app's packages, Node.js, ffmpeg and Git. It then runs
; install.ps1 in a window, which downloads the code from GitHub into <install folder>\app and prepares
; everything (anything still missing is installed with winget or downloaded). Shortcuts go on the desktop and in the Start menu.
; No administrator rights: everything is installed for this Windows user.

#ifndef Branch
  #define Branch "main"
#endif
#ifndef Repo
  #define Repo "https://github.com/s0pheap/OpenMontage.git"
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
procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  Params: String;
begin
  if CurStep = ssPostInstall then
  begin
    WizardForm.StatusLabel.Caption :=
      'Installing AI Director and what it needs (a window shows the progress; this takes several minutes)...';
    Params := '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\install.ps1') + '"' +
              ' -Dir "' + ExpandConstant('{app}\app') + '" -Repo "{#Repo}" -Branch "{#Branch}" -NoShortcut -PauseOnError';
    if not Exec('powershell.exe', Params, '', SW_SHOW, ewWaitUntilTerminated, ResultCode) then
      ResultCode := -1;
    if (ResultCode <> 0) or not FileExists(ExpandConstant('{app}\app\.venv\Scripts\pythonw.exe')) then
    begin
      // no app to open: don't leave shortcuts that do nothing
      DeleteFile(ExpandConstant('{autodesktop}\{#Name}.lnk'));
      DeleteFile(ExpandConstant('{autoprograms}\{#Name}.lnk'));
      MsgBox('AI Director did not finish installing, so no shortcut was made.' #13#10#13#10 +
             'Check your internet connection and run AI Director Setup again: it picks up where it stopped.' #13#10#13#10 +
             'If it fails again, send this file to the team:' #13#10 +
             ExpandConstant('{localappdata}\OpenMontageDesktop\install.log'), mbError, MB_OK);
    end;
  end;
end;

function InitializeUninstall(): Boolean;
begin
  Result := True;
  if MsgBox('Close AI Director before uninstalling (right-click its tray icon, Quit).' #13#10#13#10 +
            'Continue?', mbConfirmation, MB_YESNO) = IDNO then
    Result := False;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    if MsgBox('Also delete your AI Director projects, the downloaded code, your saved keys and settings?' #13#10#13#10 +
              'Choose No to keep them (installing again later picks them up).',
              mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    begin
      DelTree(ExpandConstant('{app}\app'), True, True, True);
      DelTree(ExpandConstant('{localappdata}\OpenMontageDesktop'), True, True, True);
      DelTree(ExpandConstant('{app}'), True, True, True);
    end;
  end;
end;
