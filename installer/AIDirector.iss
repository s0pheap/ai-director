; AI Director Setup: one file for a teammate's PC.
;
;   powershell -ExecutionPolicy Bypass -File installer\build.ps1       -> installer\Output\AI Director Setup.exe
;
; The Setup is small: it carries install.ps1 and the icon, then runs install.ps1 in a window, which
; installs what is missing (Git, Python, Node.js, ffmpeg), downloads the code from GitHub into
; <install folder>\app, and prepares everything. Shortcuts go on the desktop and in the Start menu.
; No administrator rights: everything is installed for this Windows user.

#ifndef Branch
  #define Branch "feat/desktop-runner"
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
#ifdef VoiceClip
; the team's narration voice (not in the public repo): voxcpm_tts clones it by default
Source: "{#VoiceClip}"; DestDir: "{localappdata}\OpenMontageDesktop\voice"; DestName: "reference.wav"; Flags: ignoreversion
#endif

[Run]
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\install.ps1"" -Dir ""{app}\app"" -Repo ""{#Repo}"" -Branch ""{#Branch}"" -NoShortcut"; \
  StatusMsg: "Installing AI Director and what it needs (a window shows the progress; this takes several minutes)..."; \
  Flags: waituntilterminated
Filename: "{app}\app\.venv\Scripts\pythonw.exe"; Parameters: "-m desktop --window"; WorkingDir: "{app}\app"; \
  Description: "Open AI Director"; Flags: postinstall nowait skipifsilent skipifdoesntexist

[Icons]
Name: "{autodesktop}\{#Name}"; Filename: "{app}\app\.venv\Scripts\pythonw.exe"; Parameters: "-m desktop --window"; \
  WorkingDir: "{app}\app"; IconFilename: "{app}\icon.ico"; Comment: "{#Name}"
Name: "{autoprograms}\{#Name}"; Filename: "{app}\app\.venv\Scripts\pythonw.exe"; Parameters: "-m desktop --window"; \
  WorkingDir: "{app}\app"; IconFilename: "{app}\icon.ico"; Comment: "{#Name}"

[Code]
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
