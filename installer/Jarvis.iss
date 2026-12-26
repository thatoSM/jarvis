; The one setup file, JarvisSetup.exe. Built by installer\build.ps1 with Inno Setup 6 (free).
; It copies the code into "Jarvis" in your user folder, then runs setup.ps1 there (installer\setup-window.ps1).
; For a test with nobody at the keyboard:  JarvisSetup.exe /VERYSILENT /SUPPRESSMSGBOXES /MODEL=none|qwen|llama [/DIR=...]

#ifndef AppVersion
  #define AppVersion "1.0"
#endif

[Setup]
AppId={{6E3B7A52-1C4D-4B8E-9A2F-4A525649530A}
AppName=Jarvis
AppVersion={#AppVersion}
AppPublisher=thatoSM
AppPublisherURL=https://github.com/thatoSM/jarvis
DefaultDirName={%USERPROFILE}\Jarvis
; for your user only, so Windows never asks for an administrator
PrivilegesRequired=lowest
UsePreviousAppDir=yes
DisableDirPage=no
DirExistsWarning=no
DisableProgramGroupPage=yes
DefaultGroupName=Jarvis
ArchitecturesAllowed=x64compatible
MinVersion=10.0
OutputDir=out
OutputBaseFilename=JarvisSetup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: desktopicon; Description: "Put a Jarvis icon on the desktop"

[Files]
; .env, data, voices and venv are never in here, so installing again keeps them
Source: "build\app\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
; stays after an uninstall, so that installing again recognises the folder that still holds your data
Source: "jarvis-folder.txt"; DestDir: "{app}"; DestName: ".jarvis-folder"; Flags: ignoreversion uninsneveruninstall

[Icons]
Name: "{group}\Jarvis"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoExit -ExecutionPolicy Bypass -File ""{app}\run.ps1"""; WorkingDir: "{app}"
Name: "{group}\Jarvis - change my answers"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoExit -ExecutionPolicy Bypass -File ""{app}\run.ps1"" -Mode setup"; WorkingDir: "{app}"
Name: "{group}\Jarvis - finish or repair setup"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-ExecutionPolicy Bypass -File ""{app}\installer\setup-window.ps1"""; WorkingDir: "{app}"
Name: "{group}\Uninstall Jarvis"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Jarvis"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoExit -ExecutionPolicy Bypass -File ""{app}\run.ps1"""; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
; a person: its own window that stays open. Silent: the installer waits for it.
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\installer\setup-window.ps1"" {code:SetupArgs}"; WorkingDir: "{app}"; Description: "Finish installing and answer a few questions (needs internet)"; Flags: postinstall nowait; Check: not WizardSilent
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\installer\setup-window.ps1"" {code:SetupArgs}"; WorkingDir: "{app}"; Check: WizardSilent

[UninstallRun]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\uninstall-autostart.ps1"""; Flags: runhidden; RunOnceId: "autostart"

; Python's own cache files, so the code folder can go. Not the whole folder: your own avatar pictures may be in it.
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -Command ""Get-ChildItem jarvis -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force"""; WorkingDir: "{app}"; Flags: runhidden; RunOnceId: "pycache"

[UninstallDelete]
; only what setup.ps1 can make again. Your key (.env), data and voices stay.
Type: filesandordirs; Name: "{app}\venv"

[Code]
var
  ModelPage: TInputOptionWizardPage;

procedure InitializeWizard;
var
  Wanted: String;
begin
  ModelPage := CreateInputOptionPage(wpSelectDir, 'Answering without internet',
    'Jarvis uses Google''s free Gemini when you are online.',
    'Should he also answer when the internet is down? That needs the free Ollama app and a model on this PC. You can add it later.',
    True, False);
  ModelPage.Add('No, online only (about 2 GB to download)');
  ModelPage.Add('Yes, with qwen3.5:4b, the better model (about 13 GB with a NVIDIA card, 8 GB without)');
  ModelPage.Add('Yes, with llama3.2:3b, smaller and older (about 1.4 GB less than qwen)');
  Wanted := Lowercase(ExpandConstant('{param:MODEL|none}'));
  if Wanted = 'qwen' then
    ModelPage.SelectedValueIndex := 1
  else if Wanted = 'llama' then
    ModelPage.SelectedValueIndex := 2
  else
    ModelPage.SelectedValueIndex := 0;
end;

function SetupArgs(Param: String): String;
begin
  case ModelPage.SelectedValueIndex of
    1: Result := '-Offline -InstallOllama -Model qwen3.5:4b';
    2: Result := '-Offline -InstallOllama -Model llama3.2:3b';
  else
    { a PC that already has the offline files keeps them }
    Result := '-Online';
  end;
end;

{ never write into a folder that holds something else, or over a developer's git copy }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Dir: String;
  Found: TFindRec;
  Used: Boolean;
begin
  Result := '';
  Dir := ExpandConstant('{app}');
  if DirExists(Dir + '\.git') then
    Result := Dir + ' is a git copy of Jarvis. Update that one with git, or go Back and choose another folder.'
  else if not FileExists(Dir + '\jarvis\firstrun.py') and not FileExists(Dir + '\.jarvis-folder') then
  begin
    Used := False;
    if FindFirst(Dir + '\*', Found) then
    try
      repeat
        if (Found.Name <> '.') and (Found.Name <> '..') then Used := True;
      until not FindNext(Found);
    finally
      FindClose(Found);
    end;
    if Used then
      Result := Dir + ' already has other files in it. Go Back and choose another folder.';
  end;
end;
