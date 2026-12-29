; Installateur Windows (Inno Setup 6). Sans droits administrateur.
#define Version Trim(FileRead(FileOpen("..\VERSION")))
[Setup]
AppId={{8E0B7B0E-6B0C-4C2B-9D55-2B5B1F2A7C11}
AppName=FDV Studio
AppVersion={#Version}
DefaultDirName={localappdata}\Programs\FDVStudio
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputDir=..\sortie
OutputBaseFilename=FDV-Studio-Installation
SetupIconFile=fdv.ico
UninstallDisplayIcon={app}\installer\fdv.ico
Compression=lzma2
WizardStyle=modern
[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
[Files]
Source: "..\VERSION"; DestDir: "{app}"
Source: "..\backend\*"; DestDir: "{app}\backend"; Flags: recursesubdirs; Excludes: "__pycache__"
Source: "*"; DestDir: "{app}\installer"
[UninstallDelete]
Type: filesandordirs; Name: "{app}\env"
Type: filesandordirs; Name: "{app}\backend"
Type: filesandordirs; Name: "{app}\installer"
Type: files; Name: "{userdesktop}\FDV Studio.lnk"
Type: files; Name: "{userprograms}\FDV Studio.lnk"
[Run]
Filename: "{app}\env\Scripts\pythonw.exe"; Parameters: "-m fdv"; WorkingDir: "{app}\backend"; Description: "Ouvrir FDV Studio"; Flags: postinstall nowait skipifsilent; Check: Reussi
[Code]
var Ok: Boolean;
function Reussi: Boolean;
begin
  Result := Ok;
end;
procedure CurStepChanged(CurStep: TSetupStep);
var Code: Integer;
begin
  if CurStep = ssPostInstall then begin
    WizardForm.StatusLabel.Caption := 'Installation de Python, des bibliothèques et de FFmpeg (quelques minutes)...';
    Ok := Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\installer\install.ps1') + '"', '', SW_SHOW, ewWaitUntilTerminated, Code) and (Code = 0);
    if not Ok then
      SuppressibleMsgBox('L''installation des composants a échoué. Vérifie ta connexion puis relance cet installateur. Le détail est dans ' + 'journaux\installation.log, dans le dossier de données indiqué par ' + ExpandConstant('{app}\donnees.txt'), mbError, MB_OK, IDOK);
  end;
end;
procedure CurUninstallStepChanged(S: TUninstallStep);
begin
  if S = usPostUninstall then
    SuppressibleMsgBox('Tes projets, tes voix et les modèles IA sont conservés. Leur emplacement est écrit dans ' + ExpandConstant('{app}\donnees.txt') + '. Supprime ce dossier si tu n''en as plus besoin.', mbInformation, MB_OK, IDOK);
end;
