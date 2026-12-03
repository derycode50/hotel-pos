; Inno Setup installer for Derycode Hotel
#define MyAppName "Derycode Hotel"
#define MyAppVersion "1.5.0-beta.1"
#define MyAppExeName "DerycodeHotel.exe"

[Setup]
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={autopf}\DerycodeHotel
DefaultGroupName={#MyAppName}
OutputDir=installer
OutputBaseFilename=DerycodeHotelSetup
Compression=lzma
SolidCompression=yes

[Files]
Source: "dist\DerycodeHotel.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
