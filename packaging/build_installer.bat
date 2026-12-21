@echo off
setlocal EnableExtensions
set "PROJECT_ROOT=%~dp0.."
for %%I in ("%PROJECT_ROOT%") do set "PROJECT_ROOT=%%~fI"
cd /d "%PROJECT_ROOT%"

if not exist "release\staging\GlassTranslator\GlassTranslator.exe" (
  echo [ERROR] GlassTranslator.exe is missing from the validated staging directory.
  echo Run packaging\build_windows.bat and ensure all release checks passed first.
  if not defined CI pause
  exit /b 1
)
if not exist "release\staging\GlassTranslator\GlassTranslatorNLLBWorker.exe" (
  echo [ERROR] GlassTranslatorNLLBWorker.exe is missing from the validated staging directory.
  echo The installer must include the independent NLLB worker executable.
  if not defined CI pause
  exit /b 1
)
if not exist "release\staging\GlassTranslator\_internal" (
  echo [ERROR] The PyInstaller _internal runtime folder is missing.
  if not defined CI pause
  exit /b 1
)

if not exist "release\staging\GlassTranslator\_internal\models\ocr\model_manifest.json" (
  echo [ERROR] The bundled PP-OCRv6 model manifest is missing.
  echo The installer must contain Tiny, Small and Medium detector/recognizer models.
  if not defined CI pause
  exit /b 1
)

if not exist "release\staging\GlassTranslator\BUILD_ENVIRONMENT.lock.txt" (
  echo [ERROR] BUILD_ENVIRONMENT.lock.txt is missing from the validated staging directory.
  echo Re-run packaging\build_windows.bat before creating the installer.
  if not defined CI pause
  exit /b 1
)

for /f "usebackq delims=" %%V in ("VERSION") do set "APP_VERSION=%%V"
set "ISCC_EXE="
where ISCC.exe >nul 2>nul
if not errorlevel 1 set "ISCC_EXE=ISCC.exe"
if not defined ISCC_EXE if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC_EXE=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC_EXE if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC_EXE=%ProgramFiles%\Inno Setup 6\ISCC.exe"

if not defined ISCC_EXE (
  echo [ERROR] Inno Setup 6 compiler (ISCC.exe) was not found.
  echo The Portable ZIP does not require Inno Setup.
  if not defined CI pause
  exit /b 1
)

rem CTranslate2 requires the Microsoft Visual C++ runtime on Windows.
rem Prepare the official, Authenticode-verified x64 redistributable before compiling
rem the installer, because the Inno Setup script embeds it as a prerequisite.
set "VC_REDIST_PATH=%PROJECT_ROOT%\installer\prerequisites\vc_redist.x64.exe"
echo.
echo [INFO] Preparing the official Microsoft Visual C++ x64 Redistributable...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%PROJECT_ROOT%\scripts\prepare_vcredist.ps1" -DestinationPath "%VC_REDIST_PATH%"
if errorlevel 1 goto failed
if not exist "%VC_REDIST_PATH%" (
  echo [ERROR] The verified Visual C++ Redistributable was not created.
  if not defined CI pause
  exit /b 1
)

"%ISCC_EXE%" /DAppVersion=%APP_VERSION% "%PROJECT_ROOT%\packaging\installer\GlassTranslator.iss"
if errorlevel 1 goto failed

echo.
echo [OK] Installer created under release\installer.
if not defined CI pause
exit /b 0

:failed
echo.
echo [ERROR] Inno Setup failed. Check the compiler output.
if not defined CI pause
exit /b 1
