[Setup]
AppId={{8F3B4A12-9C7E-4D5A-B210-6E9F1C2A3B4D}
AppName=Dusk
AppVersion=0.4.1
DefaultDirName={autopf}\Dusk
DefaultGroupName=Dusk
OutputDir=release
OutputBaseFilename=Dusk_Setup
Compression=lzma
SolidCompression=yes
PrivilegesRequired=lowest
CloseApplications=yes
RestartApplications=yes
SetupIconFile=dusk.ico
UninstallDisplayIcon={app}\Dusk.exe

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; GroupDescription: "Дополнительно:"

[Files]
Source: "dist\Dusk\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Dusk"; Filename: "{app}\Dusk.exe"
Name: "{autodesktop}\Dusk"; Filename: "{app}\Dusk.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Dusk.exe"; Description: "Запустить Dusk"; Flags: nowait postinstall skipifsilent

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Exec('taskkill.exe', '/F /IM Dusk.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(400);
  Result := '';
end;