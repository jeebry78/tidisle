[Setup]
AppId={{DFF0CB12-F38A-4860-9A3C-EF6F86F05EA0}
AppName=Tidisle
AppVersion={#AppVersion}
AppPublisher=Tidisle
DefaultDirName={localappdata}\Programs\Tidisle
DefaultGroupName=Tidisle
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
AllowNoIcons=yes
DisableProgramGroupPage=no
Compression=lzma2/fast
SolidCompression=yes
RestartApplications=no
OutputDir={#OutputDir}
OutputBaseFilename=tidisle-{#AppVersion}-windows-x64-setup
UninstallDisplayName=Tidisle
WizardStyle=modern

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Tidisle"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B ""{app}\run.pyw"""; WorkingDir: "{app}"
Name: "{group}\Uninstall Tidisle"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B ""{app}\run.pyw"""; WorkingDir: "{app}"; Description: "Start Tidisle"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
#include CleanupRules

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  RunKey, Command, Expected: String;
begin
  if CurUninstallStep = usUninstall then begin
    RunKey := 'Software\Microsoft\Windows\CurrentVersion\Run';
    Expected := ExpandConstant('"{app}\runtime\pythonw.exe" -B "{app}\run.pyw"');
    if RegQueryStringValue(HKCU, RunKey, 'tidisle', Command) then
      if CompareText(Command, Expected) = 0 then
        RegDeleteValue(HKCU, RunKey, 'tidisle');
  end;
end;
