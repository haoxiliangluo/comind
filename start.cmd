@echo off
setlocal EnableExtensions DisableDelayedExpansion

rem =====================================================================
rem  CoMind universal launcher (Windows)
rem
rem  Why this file exists:
rem    - Contains no absolute paths, so it works from any checkout location.
rem    - Does not hardcode WHERE start.ps1 lives. The real start script can
rem      be moved into another folder without breaking shortcuts, scheduled
rem      tasks or documentation that point at this stable entry point.
rem    - Forwards every argument and the exit code verbatim, so a scheduled
rem      task or CI step can tell success from failure.
rem
rem  Usage:
rem    start.cmd              start, then open the browser
rem    start.cmd -NoBrowser   start without opening the browser
rem
rem  Set SMM_QUIET=1 to suppress the "launcher:" line.
rem =====================================================================

cd /d "%~dp0"
set "SELF_DIR=%~dp0"

set "PS1="
call :locate_start_script
if not defined PS1 (
    echo [comind] Cannot locate start.ps1 in this checkout.
    echo [comind] Run this from the repository root, or deploy first:
    echo [comind]   powershell -ExecutionPolicy Bypass -File windows\install.ps1
    exit /b 1
)

set "PS_EXE=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS_EXE%" set "PS_EXE=powershell.exe"

if not defined SMM_QUIET echo [comind] launcher: "%PS1%"

"%PS_EXE%" -NoProfile -ExecutionPolicy Bypass -File "%PS1%" %*
set "EXIT_CODE=%ERRORLEVEL%"
exit /b %EXIT_CODE%

rem ---------------------------------------------------------------------
rem  Resolution order:
rem    1. windows\start.ps1   documented layout
rem    2. .\start.ps1         legacy layout
rem    3. any start.ps1 in the tree, skipping vendored / generated folders
rem ---------------------------------------------------------------------
:locate_start_script
if exist "%SELF_DIR%windows\start.ps1" (
    set "PS1=%SELF_DIR%windows\start.ps1"
    exit /b 0
)
if exist "%SELF_DIR%start.ps1" (
    set "PS1=%SELF_DIR%start.ps1"
    exit /b 0
)
for /f "delims=" %%F in ('dir /b /s "%SELF_DIR%start.ps1" 2^>nul ^| findstr /v /i /l /c:"\node_modules\" /c:"\.venv\" /c:"\.git\" /c:"\dist\" /c:"\build\"') do (
    set "PS1=%%F"
    goto :locate_done
)
:locate_done
exit /b 0
