@echo off
setlocal EnableExtensions
set "PROJECT_ROOT=%~dp0.."
for %%I in ("%PROJECT_ROOT%") do set "PROJECT_ROOT=%%~fI"
cd /d "%PROJECT_ROOT%"
title Glass Translator - Windows x64 Release Builder

rem A release build starts from a clean environment by default.
rem Use --reuse-env only when deliberately debugging a prepared toolchain.
set "RECREATE_ENV=1"
set "BUILD_ARGS="
:parse_args
if "%~1"=="" goto args_parsed
if /I "%~1"=="--recreate-env" (
  set "RECREATE_ENV=1"
) else if /I "%~1"=="--reuse-env" (
  set "RECREATE_ENV=0"
) else (
  set "BUILD_ARGS=%BUILD_ARGS% %~1"
)
shift
goto parse_args
:args_parsed
if "%RECREATE_ENV%"=="1" (
  echo [INFO] Removing the previous isolated build environment.
  if exist ".venv-build" rmdir /s /q ".venv-build"
)

where py >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Python Launcher was not found.
  echo Install CPython 3.11 x64. Python is required only on the build machine.
  if not defined CI pause
  exit /b 1
)

py -3.11 -c "import platform,struct,sys; assert sys.version_info[:2] == (3,11), sys.version; assert struct.calcsize('P') == 8; assert platform.machine().lower() in ('amd64','x86_64')" >nul 2>nul
if errorlevel 1 (
  echo [ERROR] CPython 3.11 x64 is required for this Windows release build.
  py -0p
  if not defined CI pause
  exit /b 1
)

if exist ".venv-build\Scripts\python.exe" (
  ".venv-build\Scripts\python.exe" -c "import platform,struct,sys; assert sys.version_info[:2] == (3,11); assert struct.calcsize('P') == 8; assert platform.machine().lower() in ('amd64','x86_64')" >nul 2>nul
  if errorlevel 1 (
    echo [INFO] Existing build environment is not CPython 3.11 x64. Recreating it.
    rmdir /s /q ".venv-build"
  )
)

if not exist ".venv-build\Scripts\python.exe" (
  echo [1/2] Creating isolated build environment .venv-build ...
  py -3.11 -m venv ".venv-build"
  if errorlevel 1 goto failed
)

echo.
echo ================================================================
echo Glass Translator - Windows x64 Release Build
echo ================================================================
echo Build log: release\build.log
echo.

"%PROJECT_ROOT%\.venv-build\Scripts\python.exe" "%PROJECT_ROOT%\packaging\build.py" %BUILD_ARGS%
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" goto failed

echo.
echo [SUCCESS] Portable release package has been created.
echo OCR Tiny, Small and Medium models were bundled and offline-tested.
echo Open the release folder for the ZIP, SHA-256, and dependency lock.
if not defined CI pause
exit /b 0

:failed
echo.
echo [ERROR] Windows release build failed. Read release\build.log and share it for diagnosis.
if not defined CI pause
exit /b 1
