@echo off
setlocal
set "PROJECT_ROOT=%~dp0.."
for %%I in ("%PROJECT_ROOT%") do set "PROJECT_ROOT=%%~fI"
set "GLASSTRANSLATOR_PORTABLE=1"
set "APP_EXE=%PROJECT_ROOT%\dist\GlassTranslator\GlassTranslator.exe"
if not exist "%APP_EXE%" (
  echo GlassTranslator.exe was not found in dist\GlassTranslator.
  echo Build the app first with scripts\build_windows_exe.bat.
  pause
  exit /b 1
)
start "" "%APP_EXE%"
exit /b 0
