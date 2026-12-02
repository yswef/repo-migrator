; Developer: Yusuf Al-Hamzi (email not supplied)
#define MyAppName "Repo Migrator"
#ifndef MyAppVersion
  #define MyAppVersion "2.4.0"
#endif
#define MyAppPublisher "Repo Migrator"
#define MyAppExeName "RepoMigrator.exe"

[Setup]
AppId={{A5C4D4B8-6B9C-4F5D-8B5B-2C0B8B2F2D11}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL=https://github.com/
SetupIconFile=assets\repo-migrator.ico
DefaultDirName={localappdata}\Programs\Repo Migrator
DefaultGroupName=Repo Migrator
UninstallDisplayIcon={app}\{#MyAppExeName}
OutputDir=installer
OutputBaseFilename=RepoMigrator-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
PrivilegesRequired=lowest
DisableProgramGroupPage=no
WizardResizable=yes
CloseApplications=force
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"

[Messages]
english.WelcomeLabel1=Welcome to [name] Setup
english.WelcomeLabel2=This wizard will install Repo Migrator on your computer. It includes repository migration, cleanup and GitHub repository management.
arabic.WelcomeLabel1=مرحباً بك في معالج تثبيت [name]
arabic.WelcomeLabel2=سيساعدك هذا المعالج على تثبيت Repo Migrator. يتضمن التطبيق نقل المستودعات وتنظيفها وإدارة GitHub.

[CustomMessages]
english.LaunchProgram=Launch Repo Migrator after installation
arabic.LaunchProgram=تشغيل Repo Migrator بعد انتهاء التثبيت
english.DesktopShortcut=Create a desktop shortcut
arabic.DesktopShortcut=إنشاء اختصار على سطح المكتب
english.WelcomeText=This wizard will install Repo Migrator on your computer. The application includes repository migration, cleanup, GitHub repository management and commit history tools.
arabic.WelcomeText=سيساعدك هذا المعالج على تثبيت Repo Migrator على جهازك. يتضمن التطبيق نقل المستودعات وتنظيفها وإدارة مستودعات GitHub وسجل الكومتات.

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopShortcut}"; GroupDescription: "Additional shortcuts:"; Flags: checkedonce

[Files]
Source: "dist\RepoMigrator.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Repo Migrator"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\Repo Migrator"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram}"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; User settings and GitHub credentials are deliberately preserved on uninstall.
; End developer signature: Yusuf Al-Hamzi (email not supplied)
