; SPDX-License-Identifier: GPL-2.0-or-later
; The Setup of Nexus Studio: C:\Program Files\Nexus Studio, Start menu, .nexus files and an uninstaller.
; make-portable.ps1 runs this with the finished program. Needs Inno Setup 6.3 or newer.

#ifndef Package
  #error Run make-portable.ps1 instead of this file
#endif

[Setup]
AppId={{7E0E4C0B-5B0A-4E53-9C0D-6F6B7E1F2A91}
AppName=Nexus Studio
AppVersion={#Version}
AppVerName=Nexus Studio {#Version}
AppPublisher=Aurora Systems
AppPublisherURL=https://github.com/badwolf5213/Nexus-Studio
AppSupportURL=https://github.com/badwolf5213/Nexus-Studio/wiki
VersionInfoVersion={#Numbers}
VersionInfoProductName=Nexus Studio
VersionInfoDescription=Nexus Studio Setup
DefaultDirName={autopf}\Nexus Studio
DefaultGroupName=Nexus Studio
DisableProgramGroupPage=yes
DisableDirPage=no
DisableWelcomePage=no
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#OutputFolder}
OutputBaseFilename={#OutputName}
SetupIconFile={#Art}\NS_Emblem_Clean.ico
UninstallDisplayIcon={app}\NexusStudio.exe
UninstallDisplayName=Nexus Studio
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Put an icon on the desktop"
Name: "openfiles"; Description: "Open .nexus projects with a double-click"

[InstallDelete]
; Files that only an older version had must not stay beside the new ones.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\licenses"

[Files]
Source: "{#Package}\*"; DestDir: "{app}"; Excludes: "Install Nexus Studio.cmd,START HERE.txt"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Nexus Studio"; Filename: "{app}\NexusStudio.exe"; WorkingDir: "{app}"; AppUserModelID: "NexusSystems.NexusStudio"
Name: "{group}\Uninstall Nexus Studio"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Nexus Studio"; Filename: "{app}\NexusStudio.exe"; WorkingDir: "{app}"; Tasks: desktopicon; AppUserModelID: "NexusSystems.NexusStudio"

[Registry]
Root: HKA; Subkey: "Software\Classes\.nexus\OpenWithProgids"; ValueType: string; ValueName: "NexusStudio.Project"; ValueData: ""; Flags: uninsdeletevalue; Tasks: openfiles
Root: HKA; Subkey: "Software\Classes\.nexus"; ValueType: string; ValueName: ""; ValueData: "NexusStudio.Project"; Flags: uninsdeletevalue; Tasks: openfiles
Root: HKA; Subkey: "Software\Classes\NexusStudio.Project"; ValueType: string; ValueName: ""; ValueData: "Nexus Studio Project"; Flags: uninsdeletekey; Tasks: openfiles
Root: HKA; Subkey: "Software\Classes\NexusStudio.Project\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\NexusStudio.exe,0"; Tasks: openfiles
Root: HKA; Subkey: "Software\Classes\NexusStudio.Project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\NexusStudio.exe"" ""%1"""; Tasks: openfiles

[Run]
; Nexus itself must not run as administrator.
Filename: "{app}\NexusStudio.exe"; Description: "Open Nexus Studio"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent runasoriginaluser
Filename: "{app}\NexusStudio.exe"; WorkingDir: "{app}"; Flags: nowait runasoriginaluser; Check: IsUpdate

[Code]
function UpdateFolder: String;
begin
  Result := ExpandConstant('{param:NEXUSUPDATE|}');
end;

function IsUpdate: Boolean;
begin
  Result := UpdateFolder <> '';
end;

{ An update: tell the open Nexus that Windows gave permission, then wait until it has closed. }
function InitializeSetup: Boolean;
var
  Work: String;
  Waited: Integer;
begin
  Result := True;
  if not IsUpdate then
    Exit;
  Work := AddBackslash(UpdateFolder);
  if not FileExists(Work + 'nexus-update.json') or not SaveStringToFile(Work + 'ready', '', False) then
  begin
    Result := False;
    Exit;
  end;
  { The question about unsaved work may stay open for a while. }
  Waited := 0;
  while not FileExists(Work + 'go') do
  begin
    if FileExists(Work + 'stop') or (Waited > 3600 * 5) then
    begin
      Result := False;
      Exit;
    end;
    Sleep(200);
    Waited := Waited + 1;
  end;
  Sleep(1500);  { its last files are being closed; CloseApplications takes care of the rest }
end;

{ An earlier copy that was installed for one person would be a second Nexus in the Start menu. }
procedure CurStepChanged(CurStep: TSetupStep);
var
  Earlier: String;
  Code: Integer;
begin
  Earlier := ExpandConstant('{localappdata}\Programs\Nexus Studio\NexusStudio.exe');
  if (CurStep = ssPostInstall) and not WizardSilent and FileExists(Earlier) then
    if MsgBox('There is an earlier copy of Nexus Studio that was installed only for you. Remove it, so that there is one Nexus in the Start menu?'
        + #13#10#13#10 + 'Your projects and settings stay.', mbConfirmation, MB_YESNO) = IDYES then
      ExecAsOriginalUser(Earlier, '--uninstall', '', SW_SHOW, ewWaitUntilTerminated, Code);
end;
