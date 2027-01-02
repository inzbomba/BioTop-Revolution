; Inno Setup 6 script for BioTop Studio (Windows per-user installer & automatic upgrader)
; Build with: iscc /DMyAppVersion=1.8.1 packaging\windows\BioTopStudio.iss

#ifndef MyAppVersion
  #define MyAppVersion "1.8.1"
#endif

#define MyAppName "BioTop Studio"
#define MyAppPublisher "BioTop Studio"
#define MyAppURL "https://github.com/inzbomba/BioTop-Revolution"
#define MyAppRoot "..\.."
; BioTopStudio.exe (packaging\windows\BioTopStudio.cs) is built by the release workflow; without it the script launcher is used
#if FileExists(AddBackslash(SourcePath) + "..\..\BioTopStudio.exe")
  #define LaunchFile "{app}\BioTopStudio.exe"
  #define LaunchParams ""
#else
  #define LaunchFile "wscript.exe"
  #define LaunchParams """""{app}\start_windows_silent.vbs"""""
#endif

[Setup]
AppId={{B1070P57-UD10-4B10-9F3A-7E2D8C4A1001}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={localappdata}\BioTopStudio\app
DisableDirPage=yes
DefaultGroupName=BioTop Studio
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputDir={#MyAppRoot}\dist
OutputBaseFilename=BioTopStudio-Setup-{#MyAppVersion}
SetupIconFile={#MyAppRoot}\assets\icons\biotop.ico
UninstallDisplayIcon={app}\assets\icons\biotop.ico
UninstallDisplayName={#MyAppName}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "polish"; MessagesFile: "compiler:Languages\Polish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#MyAppRoot}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: ".git,.git\*,.venv,.venv\*,venv,venv\*,workspace,workspace\*,dist,dist\*,__pycache__,__pycache__\*,.pytest_cache,.pytest_cache\*,.env,.env.*,*.pyc,*.pyo"

[Icons]
Name: "{group}\BioTop Studio"; Filename: "{#LaunchFile}"; Parameters: "{#LaunchParams}"; WorkingDir: "{app}"; IconFilename: "{app}\assets\icons\biotop.ico"
Name: "{group}\Projekty BioTop Studio"; Filename: "explorer.exe"; Parameters: """{userdocs}\BioTopStudio"""; IconFilename: "{sys}\imageres.dll"; IconIndex: 3
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\BioTop Studio"; Filename: "{#LaunchFile}"; Parameters: "{#LaunchParams}"; WorkingDir: "{app}"; IconFilename: "{app}\assets\icons\biotop.ico"; Tasks: desktopicon

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\install_windows.ps1"" -Mode install -InstallDir ""{localappdata}\BioTopStudio"" -WorkspaceDir ""{userdocs}\BioTopStudio"" -Yes -Cli -NoLaunch -NoShortcut"; WorkingDir: "{app}"; StatusMsg: "Preparing Python environment and dependencies (.venv)..."
Filename: "{#LaunchFile}"; Parameters: "{#LaunchParams}"; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM BioTopStudio.exe /F"; Flags: runhidden; RunOnceId: "StopBioTop"

[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\BioTopStudio\.venv"
Type: files; Name: "{localappdata}\BioTopStudio\install_manifest.json"
Type: files; Name: "{localappdata}\BioTopStudio\biotop.pid"
Type: dirifempty; Name: "{localappdata}\BioTopStudio"
; Note: User projects in {userdocs}\BioTopStudio and .env are intentionally preserved.

[Code]
// a running BioTopStudio.exe cannot be overwritten; ending it also stops the server (start.py watches it)
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM BioTopStudio.exe /F', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(1500);
  Result := '';
end;
