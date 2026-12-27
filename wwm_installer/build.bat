@echo off
rem ============================================================================
rem  Build aplikacji: Nuitka "standalone" (folder, BEZ onefile) + Inno Setup 6.
rem  Wymagania: Windows, Python 3.11+ (python.org), Inno Setup 6.3+, internet przy pierwszym uruchomieniu
rem  (Nuitka sama pobierze kompilator, jesli nie masz Visual Studio Build Tools).
rem  Wynik w build\wydanie\: Setup.exe, ZIP (wersja przenosna), pliki-X.json, aplikacja.json, SHA256.txt
rem ============================================================================
setlocal
cd /d "%~dp0"

python -m venv .venv-build || goto :error
call .venv-build\Scripts\activate.bat || goto :error
python -m pip install --upgrade pip || goto :error
python -m pip install -r requirements.txt nuitka || goto :error

if exist build rmdir /s /q build
python tools\build_release.py || goto :error

echo.
echo Gotowe: build\wydanie\
echo Nie uzywaj UPX. Publikacja: te same pliki do GitHub Releases i na hosting (nie zmieniaj ich po zbudowaniu).
exit /b 0

:error
echo.
echo BLAD budowania. Sprawdz komunikaty powyzej.
exit /b 1
