@echo off
setlocal
set "PROJECT_ROOT=%~dp0.."
for %%I in ("%PROJECT_ROOT%") do set "PROJECT_ROOT=%%~fI"
cd /d "%PROJECT_ROOT%"
title Glass Translator - Automated Tests
if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] The project virtual environment is missing.
  echo Run setup_windows.bat first.
  pause
  exit /b 1
)
echo Running the Glass Translator automated test suite...
echo.
"%PROJECT_ROOT%\.venv\Scripts\python.exe" -m unittest discover -s tests -v
set "RESULT=%ERRORLEVEL%"
echo.
if "%RESULT%"=="0" (
  echo All automated tests passed.
) else (
  echo Some tests failed. Send the complete report above when asking for help.
)
pause
exit /b %RESULT%
