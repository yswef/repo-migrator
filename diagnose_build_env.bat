rem Developer: Yusuf Al-Hamzi (email not supplied)
@echo off
rem no setlocal on purpose - a PATH fix that reverts when the script exits is useless to the user

set "LOGFILE=%~dp0python_pip_diagnosis.txt"
set "GOOD_PY="
set "FIXED=0"

echo AppsTransfer build environment diagnosis > "%LOGFILE%"
echo Generated: %DATE% %TIME% >> "%LOGFILE%"
echo. >> "%LOGFILE%"

echo [1/4] Checking which python.exe resolves first in PATH...
where python >> "%LOGFILE%" 2>&1

set "FIRST_PY="
for /f "delims=" %%P in ('where python 2^>nul') do if not defined FIRST_PY set "FIRST_PY=%%P"

if not defined FIRST_PY (
    echo No python.exe found anywhere in PATH. >> "%LOGFILE%"
    echo DIAGNOSIS: python is not installed, or not in PATH at all.
    goto :report
)

echo First python in PATH: %FIRST_PY% >> "%LOGFILE%"

rem MSYS2 builds ship without pip on purpose - you're meant to install it via pacman instead
echo %FIRST_PY% | findstr /i "msys64 mingw64 ucrt64" >nul
if not errorlevel 1 echo DIAGNOSIS: this is an MSYS2 build of Python - it ships without pip by design. >> "%LOGFILE%"

"%FIRST_PY%" -m pip --version >nul 2>>"%LOGFILE%"
if not errorlevel 1 (
    echo pip already works on this interpreter, nothing to fix. >> "%LOGFILE%"
    echo pip already works fine here - no fix needed.
    goto :done
)

echo Confirmed: "No module named pip" on %FIRST_PY% >> "%LOGFILE%"
echo [2/4] Looking for another installed python.exe that already has pip...

for /f "delims=" %%P in ('where python 2^>nul') do (
    if not "%%P"=="%FIRST_PY%" if not defined GOOD_PY (
        "%%P" -m pip --version >nul 2>>"%LOGFILE%"
        if not errorlevel 1 set "GOOD_PY=%%P"
    )
)

if not defined GOOD_PY for /d %%F in ("%LocalAppData%\Programs\Python\Python3*") do (
    if exist "%%F\python.exe" if not defined GOOD_PY (
        "%%F\python.exe" -m pip --version >nul 2>>"%LOGFILE%"
        if not errorlevel 1 set "GOOD_PY=%%F\python.exe"
    )
)

if not defined GOOD_PY for /d %%F in ("%ProgramFiles%\Python3*") do (
    if exist "%%F\python.exe" if not defined GOOD_PY (
        "%%F\python.exe" -m pip --version >nul 2>>"%LOGFILE%"
        if not errorlevel 1 set "GOOD_PY=%%F\python.exe"
    )
)

if not defined GOOD_PY (
    echo No working python+pip combo found anywhere on this machine. >> "%LOGFILE%"
    echo Install Python from https://python.org and check "Add python.exe to PATH" during setup. >> "%LOGFILE%"
    echo DIAGNOSIS: no auto-fix available - a proper python.org Python is not installed.
    goto :report
)

echo [3/4] Found a working interpreter: %GOOD_PY%
echo Found working interpreter: %GOOD_PY% >> "%LOGFILE%"

for %%I in ("%GOOD_PY%") do set "GOOD_DIR=%%~dpI"

rem this actually sticks now in this window, since there's no setlocal wrapping it
set "PATH=%GOOD_DIR%;%PATH%"
echo Prepended %GOOD_DIR% to PATH for this cmd window. >> "%LOGFILE%"

python -m pip --version >>"%LOGFILE%" 2>&1
if not errorlevel 1 (
    set "FIXED=1"
    echo FIXED for this window: python now resolves to %GOOD_PY% >> "%LOGFILE%"
)

echo.
echo [4/4] Make this permanent, so every NEW terminal window works too?
echo This only edits YOUR user PATH (not the system-wide one) - no admin needed, nothing deleted.
set /p "PERM=Apply permanently? (Y/N): "
if /i "%PERM%"=="Y" (
    powershell -NoProfile -Command "$dir='%GOOD_DIR%'; $old=[Environment]::GetEnvironmentVariable('Path','User'); if ($old -notlike ('*'+$dir+'*')) { [Environment]::SetEnvironmentVariable('Path', $dir+';'+$old, 'User'); Write-Host 'User PATH updated.' } else { Write-Host 'Already present in user PATH.' }"
    echo Permanent user PATH updated to prefer %GOOD_DIR% >> "%LOGFILE%"
    echo Done - close and reopen any OTHER terminal windows for it to take effect there too.
) else (
    echo Skipped permanent change - only this window is fixed. >> "%LOGFILE%"
    echo Skipped. Only this window is fixed; new windows will need this script again.
)

:report
echo.
if "%FIXED%"=="1" (
    echo RESULT: this window is fixed - run build_all.bat now, same window.
) else (
    echo RESULT: could not auto-fix this window. Full details in %LOGFILE%
)
echo Full report: %LOGFILE%

:done
pause
rem End developer signature: Yusuf Al-Hamzi (email not supplied)
