@echo off
setlocal EnableExtensions

rem This launcher works both from the source tree and from the portable package.
set "SCRIPT_DIR=%~dp0"
set "APP_EXE=%SCRIPT_DIR%GlassTranslator.exe"
set "APP_DIR=%SCRIPT_DIR%"

if not exist "%APP_EXE%" (
  set "APP_DIR=%SCRIPT_DIR%..\dist\GlassTranslator"
  set "APP_EXE=%APP_DIR%\GlassTranslator.exe"
)

if not exist "%APP_EXE%" (
  echo [ERROR] GlassTranslator.exe was not found.
  echo Run packaging\build_windows.bat first, or place this launcher beside the EXE.
  pause
  exit /b 1
)

set "GLASSTRANSLATOR_PORTABLE=1"
start "" /D "%APP_DIR%" "%APP_EXE%" %*
exit /b 0
