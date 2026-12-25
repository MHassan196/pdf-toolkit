; Inno Setup script: makes dist\PDF-Toolkit-Setup.exe from dist\PDF Toolkit\
#define AppName "PDF Toolkit"
#define AppVersion "1.1.0"

[Setup]
AppId={{6C1F3E2A-5B8D-4E7A-9C61-2F4D8A1B7E30}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=PDF Toolkit
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
; installs for the current user only: no admin rights needed, and users can pick any drive
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=PDF-Toolkit-Setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\PDF Toolkit.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\LICENSE
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\PDF Toolkit\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\PDF Toolkit.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\PDF Toolkit.exe"; Tasks: desktopicon

[Registry]
; adds "PDF Toolkit" to the "Open with" menu for PDF files
Root: HKCU; Subkey: "Software\Classes\Applications\PDF Toolkit.exe"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\Applications\PDF Toolkit.exe\shell\open\command"; ValueType: string; ValueData: """{app}\PDF Toolkit.exe"" ""%1"""
Root: HKCU; Subkey: "Software\Classes\.pdf\OpenWithList\PDF Toolkit.exe"; Flags: uninsdeletekey

[UninstallDelete]
; downloaded OCR languages and the log, created next to the app while it runs
Type: filesandordirs; Name: "{app}\data"

[Run]
Filename: "{app}\PDF Toolkit.exe"; Description: "Start PDF Toolkit"; Flags: nowait postinstall skipifsilent
