#define MyAppName "TD Radar"
#define MyAppVersion "0.1.0"
#define MyAppPublisher "TD Radar contributors"
#define MyAppURL "https://github.com/PlasmaPerfuma/speit-td-radar"

[Setup]
AppId={{7C0F3D1E-2A9B-4B7A-9E2D-3E6B5C8F1A42}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={localappdata}\Programs\TD Radar
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=TD-Radar-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\tdradar.exe
SetupLogging=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "..\dist\tdradar\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\run_panel.vbs"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\run_hidden.vbs"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\run_tp_hidden.vbs"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\data\llm_config.example.json"; DestDir: "{userappdata}\TD Radar"; DestName: "llm_config.json"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\data\canvas_token.example.txt"; DestDir: "{userappdata}\TD Radar"; DestName: "canvas_token.txt"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\data\schedule.example.json"; DestDir: "{userappdata}\TD Radar"; DestName: "schedule.json"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\data\notify.example.json"; DestDir: "{userappdata}\TD Radar"; DestName: "notify.json"; Flags: onlyifdoesntexist uninsneveruninstall

[Tasks]
Name: "scheduledtask"; Description: "Create the Windows scheduled task (polling)"; GroupDescription: "Background:"; Flags: checkedonce
Name: "runsetup"; Description: "Run first-time setup now"; GroupDescription: "First run:"; Flags: checkedonce

[Icons]
Name: "{group}\TD Radar"; Filename: "{app}\tdradar.exe"; Parameters: "doctor"; WorkingDir: "{app}"
Name: "{group}\TD Radar 控制台"; Filename: "{sys}\wscript.exe"; Parameters: """{app}\run_panel.vbs"""; WorkingDir: "{app}"
Name: "{userdesktop}\TD Radar"; Filename: "{app}\tdradar.exe"; Parameters: "doctor"; WorkingDir: "{app}"

[Run]
Filename: "{app}\tdradar.exe"; Parameters: "setup"; Description: "Run first-time setup"; Flags: postinstall; Tasks: runsetup
Filename: "{app}\tdradar.exe"; Parameters: "schedule install"; Description: "Register the scheduled task"; Flags: runhidden; Tasks: scheduledtask

[UninstallRun]
Filename: "{app}\tdradar.exe"; Parameters: "schedule uninstall"; Flags: runhidden

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
