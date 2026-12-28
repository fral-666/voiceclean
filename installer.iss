[Setup]
AppName=VoiceClean
AppVersion=1.0
DefaultDirName={autopf}\VoiceClean
DefaultGroupName=VoiceClean
OutputBaseFilename=VoiceClean-Setup
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Files]
Source: "dist\VoiceClean\*"; DestDir: "{app}"; Flags: recursesubdirs

[Icons]
Name: "{group}\VoiceClean"; Filename: "{app}\VoiceClean.exe"
Name: "{autodesktop}\VoiceClean"; Filename: "{app}\VoiceClean.exe"
Name: "{autostartup}\VoiceClean"; Filename: "{app}\VoiceClean.exe"; Parameters: "--background"
