; Instalator wersji instalowanej (Inno Setup 6.3 lub nowszy). Buduje go tools\build_release.py, który podaje:
; AppVersion, SourceDir (folder z aplikacją), OutputDir i MarkerFile.
#ifndef AppVersion
  #error Zbuduj przez: python tools\build_release.py
#endif
; Testy podają inne AppGuid i FolderName, żeby nie ruszać prawdziwej instalacji.
#ifndef AppGuid
  #define AppGuid "7C1A3E52-9D4B-4F6E-8A2C-5B8E1D9F4A37"
#endif
#ifndef FolderName
  #define FolderName "WWM-Spolszczenie"
#endif
#ifndef ShortName
  #define ShortName "WWM Spolszczenie"
#endif

[Setup]
AppId={{{#AppGuid}}
AppName=WWM Spolszczenie
AppVersion={#AppVersion}
AppVerName=WWM Spolszczenie {#AppVersion}
AppPublisher=Arima
AppPublisherURL=https://github.com/arimacold/wwm-spolszczenie
VersionInfoVersion={#AppVersion}.0
; dla bieżącego użytkownika, bez uprawnień administratora
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#FolderName}
; wybór folderu przy nowej instalacji; aktualizacja i naprawa zostają tam, gdzie program już jest
DisableDirPage=auto
DisableProgramGroupPage=yes
OutputDir={#OutputDir}
OutputBaseFilename=WWM-Spolszczenie-Setup-{#AppVersion}
SetupIconFile=assets\ikona.ico
UninstallDisplayIcon={app}\WWM-Spolszczenie.exe
UninstallDisplayName=Where Winds Meet - instalator spolszczenia
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
RestartApplications=no

[Languages]
Name: "pl"; MessagesFile: "compiler:Languages\Polish.isl"

[Messages]
ConfirmUninstall=Usunąć %1?%n%nSpolszczenie w grze zostanie. Jeśli chcesz je usunąć, najpierw użyj w aplikacji przycisku „Przywróć”.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
; aktualizacja nie zostawia starych bibliotek; czyścimy tylko folder zarejestrowanej instalacji
Type: filesandordirs; Name: "{app}\PySide6"; Check: IsOurFolder
Type: filesandordirs; Name: "{app}\shiboken6"; Check: IsOurFolder
Type: filesandordirs; Name: "{app}\certifi"; Check: IsOurFolder
Type: filesandordirs; Name: "{app}\charset_normalizer"; Check: IsOurFolder
Type: files; Name: "{app}\*.dll"; Check: IsOurFolder
Type: files; Name: "{app}\*.pyd"; Check: IsOurFolder

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "{#MarkerFile}"; DestDir: "{app}"; DestName: "zainstalowana.txt"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#ShortName}"; Filename: "{app}\WWM-Spolszczenie.exe"
Name: "{autodesktop}\{#ShortName}"; Filename: "{app}\WWM-Spolszczenie.exe"; Tasks: desktopicon

[Registry]
; autostart włącza użytkownik w ustawieniach aplikacji; deinstalacja go usuwa
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "WWM-Spolszczenie"; Flags: dontcreatekey uninsdeletevalue

[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\WWM-Spolszczenie\aktualizacje"

[Run]
Filename: "{app}\WWM-Spolszczenie.exe"; Description: "{cm:LaunchProgram,WWM Spolszczenie}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\WWM-Spolszczenie.exe"; Flags: nowait; Check: RelaunchRequested

[Code]
const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{' + '{#AppGuid}' + '}_is1';

var
  MaintenancePage: TInputOptionWizardPage;   // tylko gdy program jest już zainstalowany
  LeavingForUninstall: Boolean;

function InstalledValue(const Name: String): String;
begin
  if not RegQueryStringValue(HKCU, UninstallKey, Name, Result) then
    Result := '';
end;

procedure InitializeWizard;
var
  Installed, Action: String;
  Current, Ours: Int64;
  Difference: Integer;
begin
  Installed := InstalledValue('DisplayVersion');
  if (Installed = '') or (InstalledValue('UninstallString') = '') then
    Exit;
  Difference := -1;
  if StrToVersion(Installed, Current) and StrToVersion('{#AppVersion}', Ours) then
    Difference := ComparePackedVersion(Current, Ours);
  if Difference < 0 then
    Action := 'Zaktualizuj do wersji {#AppVersion}'
  else if Difference = 0 then
    Action := 'Napraw – zainstaluj pliki wersji {#AppVersion} od nowa'
  else
    Action := 'Zainstaluj starszą wersję {#AppVersion} zamiast nowszej';
  MaintenancePage := CreateInputOptionPage(wpWelcome,
    'Program jest już zainstalowany', 'Zainstalowana wersja: ' + Installed,
    'Folder: ' + InstalledValue('InstallLocation') + #13#10#13#10 + 'Co chcesz zrobić?', True, False);
  MaintenancePage.Add(Action);
  MaintenancePage.Add('Odinstaluj');
  MaintenancePage.SelectedValueIndex := 0;    // instalacja cicha (aktualizacja z aplikacji) bierze tę opcję
end;

function HasFiles(const Folder: String): Boolean;
var
  Found: TFindRec;
begin
  Result := False;
  if FindFirst(Folder + '\*', Found) then
  try
    repeat
      if (Found.Name <> '.') and (Found.Name <> '..') then
        Result := True;
    until Result or not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

// Czy to folder zarejestrowanej instalacji (dowód z rejestru, nie z pliku, który każdy może położyć).
function IsRegisteredFolder(const Folder: String): Boolean;
var
  Registered: String;
begin
  Registered := InstalledValue('InstallLocation');
  Result := (Registered <> '') and (CompareText(AddBackslash(Folder), AddBackslash(Registered)) = 0);
end;

// Cudzy folder: niepusty, nie nasza instalacja i nie domyślny (ten wolno nadpisać po nieudanej deinstalacji).
function ForeignFolder(const Folder: String): Boolean;
begin
  Result := (CompareText(Folder, ExpandConstant('{localappdata}\Programs\{#FolderName}')) <> 0)
    and not IsRegisteredFolder(Folder) and HasFiles(Folder);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Code: Integer;
  Folder: String;
begin
  Result := True;
  if (MaintenancePage <> nil) and (CurPageID = MaintenancePage.ID) and (MaintenancePage.SelectedValueIndex = 1) then
  begin
    Result := False;
    if Exec(RemoveQuotes(InstalledValue('UninstallString')), '', '', SW_SHOWNORMAL, ewNoWait, Code) then
    begin
      LeavingForUninstall := True;
      WizardForm.Close;
    end
    else
      SuppressibleMsgBox('Nie udało się uruchomić deinstalatora. Użyj „Zainstalowane aplikacje” w ustawieniach Windows.',
                         mbError, MB_OK, IDOK);
  end
  else if CurPageID = wpSelectDir then
  begin
    Folder := WizardDirValue;
    if (Pos(Lowercase(ExpandConstant('{commonpf}') + '\'), Lowercase(Folder) + '\') = 1)
       or (Pos(Lowercase(ExpandConstant('{commonpf32}') + '\'), Lowercase(Folder) + '\') = 1)
       or (Pos(Lowercase(ExpandConstant('{win}') + '\'), Lowercase(Folder) + '\') = 1) then
    begin
      SuppressibleMsgBox('Ta instalacja działa bez uprawnień administratora, więc nie może pisać w Program Files '
                         + 'ani w Windows. Wybierz inny folder.', mbError, MB_OK, IDOK);
      Result := False;
    end
    else if ForeignFolder(Folder) then
    begin
      SuppressibleMsgBox('Wybrany folder zawiera już inne pliki. Wskaż pusty folder.', mbError, MB_OK, IDOK);
      Result := False;
    end;
  end;
end;

procedure CancelButtonClick(CurPageID: Integer; var Cancel, Confirm: Boolean);
begin
  if LeavingForUninstall then
    Confirm := False;    // to nie rezygnacja – oddajemy sterowanie deinstalatorowi bez pytania
end;

function RelaunchRequested: Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/RELAUNCH') = 0 then
      Result := True;
end;

function IsOurFolder: Boolean;     // warunek czyszczenia starych bibliotek
begin
  Result := IsRegisteredFolder(ExpandConstant('{app}'));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if ForeignFolder(ExpandConstant('{app}')) then     // również /DIR w instalacji cichej
    Result := 'Wybrany folder zawiera już inne pliki. Wskaż pusty folder.';
end;

function InitializeUninstall: Boolean;
begin
  Result := True;
  if UninstallSilent and CheckForMutexes('WWMSpolszczenieInstalator') then
  begin
    Result := False;
    Exit;
  end;
  while CheckForMutexes('WWMSpolszczenieInstalator') do
    if MsgBox('Instalator spolszczenia jest uruchomiony (sprawdź ikonę przy zegarze). Zamknij go i kliknij OK.',
              mbError, MB_OKCANCEL) <> IDOK then
    begin
      Result := False;
      Exit;
    end;
end;
