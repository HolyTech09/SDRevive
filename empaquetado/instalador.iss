; Instalador de SDRevive (antes «QuickRevive» y, antes aún, «Recuperador») (Inno Setup 6).
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" empaquetado\instalador.iss
; Necesita antes build\dist\SDRevive (PyInstaller). Deja build\SDRevive-1.0.0-instalador.exe

#define Nombre "SDRevive"
#define Version "1.0.0"

[Setup]
AppId={{6F0C2A71-3B7E-4C55-9E0B-52D1A8C4F1E3}
AppName={#Nombre}
AppVersion={#Version}
AppPublisher={#Nombre}
VersionInfoDescription=Instalador de {#Nombre}
VersionInfoCompany={#Nombre}
AppVerName={#Nombre} {#Version}
DefaultDirName={autopf}\{#Nombre}
; antes se llamaba «QuickRevive» y «Recuperador»: la carpeta nueva es la de SDRevive, no las anteriores
UsePreviousAppDir=no
UsePreviousGroup=no
DefaultGroupName={#Nombre}
DisableProgramGroupPage=yes
; Siempre en «Archivos de programa», con permisos de administrador. El programa corre como
; administrador (lee la tarjeta en crudo): instalado en una carpeta del usuario, cualquier programa
; sin permisos podría cambiar sus archivos y ejecutarse como administrador la siguiente vez.
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\build
OutputBaseFilename=SDRevive-{#Version}-instalador
SetupIconFile=sdrevive.ico
UninstallDisplayIcon={app}\{#Nombre}.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "escritorio"; Description: "Crear un acceso directo en el escritorio"; GroupDescription: "Accesos directos:"

[Files]
Source: "..\build\dist\SDRevive\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; lo que dejó la versión anterior con el nombre «Recuperador» (solo programa y accesos; los
; ajustes viven en %APPDATA%\Recuperador y se conservan)
Type: filesandordirs; Name: "{autopf}\Recuperador"
Type: filesandordirs; Name: "{autoprograms}\Recuperador"
Type: files; Name: "{autodesktop}\Recuperador.lnk"
; y lo de «QuickRevive» (mismo AppId, así que se actualiza en lugar de instalarse dos veces)
Type: filesandordirs; Name: "{autopf}\QuickRevive"
Type: filesandordirs; Name: "{autoprograms}\QuickRevive"
Type: files; Name: "{autodesktop}\QuickRevive.lnk"
; y la copia «solo para este usuario» de versiones anteriores (en una carpeta que el usuario
; puede cambiar: ver PrivilegesRequired). Los ajustes, en %APPDATA%, se conservan.
Type: filesandordirs; Name: "{localappdata}\Programs\{#Nombre}"
Type: filesandordirs; Name: "{userprograms}\{#Nombre}"
Type: files; Name: "{userdesktop}\{#Nombre}.lnk"

[Registry]
; su entrada de «Desinstalar» por usuario, que ya no apunta a nada
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Uninstall\{{6F0C2A71-3B7E-4C55-9E0B-52D1A8C4F1E3}_is1"; ValueType: none; Flags: deletekey dontcreatekey

[Icons]
Name: "{group}\{#Nombre}"; Filename: "{app}\{#Nombre}.exe"
Name: "{autodesktop}\{#Nombre}"; Filename: "{app}\{#Nombre}.exe"; Tasks: escritorio

[Run]
Filename: "{app}\{#Nombre}.exe"; Description: "Abrir {#Nombre}"; Flags: nowait postinstall skipifsilent shellexec
