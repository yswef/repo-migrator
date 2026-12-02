rem Developer: Yusuf Al-Hamzi (email not supplied)
@echo off
setlocal EnableExtensions
cd /d "%~dp0"
if not defined APP_VERSION set "APP_VERSION=2.4.0"
echo ============================================
echo Repo Migrator %APP_VERSION% - Windows Setup Builder
echo ============================================

python --version >nul 2>nul
if errorlevel 1 (
  echo ERROR: Python is not installed or not in PATH.
  exit /b 1
)

python -m pip install --upgrade pip
if errorlevel 1 exit /b 1
python -m pip install -r requirements.txt pyinstaller
if errorlevel 1 exit /b 1

if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
pyinstaller --noconfirm --clean --onefile --windowed --name RepoMigrator --icon "assets\repo-migrator.ico" --add-data "ui;ui" --collect-all keyring --hidden-import keyring.backends.Windows app.py
if errorlevel 1 exit /b 1

where ISCC.exe >nul 2>nul
if errorlevel 1 (
  echo.
  echo ERROR: Inno Setup compiler (ISCC.exe) was not found.
  echo Install Inno Setup 6 from https://jrsoftware.org/isinfo.php
  echo Then reopen this terminal and run build.bat again.
  exit /b 2
)

if not exist installer mkdir installer
ISCC.exe /DMyAppVersion=%APP_VERSION% installer.iss
if errorlevel 1 exit /b 1

echo.
echo SUCCESS: Setup installer created at:
echo %CD%\installer\RepoMigrator-Setup-%APP_VERSION%.exe
endlocal
rem End developer signature: Yusuf Al-Hamzi (email not supplied)
