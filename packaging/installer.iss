; Installateur Windows de IntemporelAudioScrib (Inno Setup 6). Installation pour l'utilisateur, sans droits administrateur.
#define AppName "IntemporelAudioScrib"
#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{6C2B7E61-3F7A-4C1B-9E6E-6B7A9B1D2A10}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppName}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist-installer
OutputBaseFilename=IntemporelAudioScrib-Installation-{#AppVersion}
SetupIconFile=verbatim.ico
UninstallDisplayIcon={app}\IntemporelAudioScrib.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ChangesAssociations=yes

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "Créer une icône sur le Bureau"; GroupDescription: "Raccourcis :"

[Files]
Source: "..\dist\IntemporelAudioScrib\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\IntemporelAudioScrib.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\IntemporelAudioScrib.exe"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.scrib"; ValueType: string; ValueName: ""; ValueData: "IntemporelAudioScrib.Transcription"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\IntemporelAudioScrib.Transcription"; ValueType: string; ValueName: ""; ValueData: "Transcription IntemporelAudioScrib"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\IntemporelAudioScrib.Transcription\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\IntemporelAudioScrib.exe,0"
Root: HKA; Subkey: "Software\Classes\IntemporelAudioScrib.Transcription\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\IntemporelAudioScrib.exe"" ""%1"""

[Run]
Filename: "{app}\IntemporelAudioScrib.exe"; Description: "Lancer {#AppName}"; Flags: nowait postinstall skipifsilent
