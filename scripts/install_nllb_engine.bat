@echo off
setlocal
set "PROJECT_ROOT=%~dp0.."
for %%I in ("%PROJECT_ROOT%") do set "PROJECT_ROOT=%%~fI"
cd /d "%PROJECT_ROOT%"
if not exist .venv\Scripts\python.exe (
  echo [ERROR] The main environment was not found.
  echo First run setup_windows.bat, then run this installer again.
  pause
  exit /b 1
)
set "PY=%PROJECT_ROOT%\.venv\Scripts\python.exe"
echo Installing optional CTranslate2 runtime for the NLLB offline engine...
"%PY%" -m pip install --upgrade pip
if errorlevel 1 goto failed
"%PY%" -m pip install -r requirements-nllb.txt
if errorlevel 1 goto failed
echo.
echo [OK] NLLB runtime installed.
echo Restart Glass Translator, open Settings - Translation, and download NLLB-200 Fast or Quality.
echo The model download is separate and is approximately 630 MB for Fast or 1.4 GB for Quality.
echo NLLB runs in an isolated worker process. Diagnostics are written to logs
llb_worker.log.
pause
exit /b 0
:failed
echo.
echo [ERROR] CTranslate2 installation failed. Check the pip output above.
echo On Windows, install Microsoft Visual C++ 2015-2022 Redistributable x64 if a DLL error appears.
echo Runtime errors are logged in logs
llb_worker.log when the worker can start.
pause
exit /b 1
