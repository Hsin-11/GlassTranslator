@echo off
setlocal EnableExtensions EnableDelayedExpansion
set "PROJECT_ROOT=%~dp0.."
for %%I in ("%PROJECT_ROOT%") do set "PROJECT_ROOT=%%~fI"
cd /d "%PROJECT_ROOT%"
title Glass Translator 0.4.29 - Windows EXE Builder
for /f "usebackq delims=" %%V in ("%PROJECT_ROOT%\VERSION") do set "APP_VERSION=%%V"
set "VENV_PY=%PROJECT_ROOT%\.venv\Scripts\python.exe"

if not exist "%PROJECT_ROOT%\main.py" (
  echo [ERROR] main.py was not found. Extract the complete source package first.
  pause
  exit /b 1
)
if not exist "%PROJECT_ROOT%\GlassTranslator.spec" (
  echo [ERROR] GlassTranslator.spec was not found.
  pause
  exit /b 1
)

if not exist "%VENV_PY%" (
  echo [INFO] Creating a Python 3.11 virtual environment for building...
  where py >nul 2>nul
  if errorlevel 1 (
    echo [ERROR] Python Launcher not found. Install Python 3.11 x64 to BUILD the EXE.
    echo The final EXE does not require Python to be installed on its target PC.
    pause
    exit /b 1
  )
  py -3.11 -m venv "%PROJECT_ROOT%\.venv"
  if errorlevel 1 goto failed
)

echo.
echo ================================================================
echo Glass Translator %APP_VERSION% - Windows x64 EXE Builder
echo ================================================================
echo.

echo [1/5] Installing/checking the PaddlePaddle CPU runtime...
"%VENV_PY%" -m pip install --upgrade pip
if errorlevel 1 goto failed
"%VENV_PY%" -m pip install -r requirements-paddle-cpu.txt -i https://www.paddlepaddle.org.cn/packages/stable/cpu/
if errorlevel 1 goto failed
"%VENV_PY%" -m pip install -r requirements.txt "pyinstaller>=6.10,<7"
if errorlevel 1 goto failed
"%VENV_PY%" -m pip install -r requirements-nllb.txt
if errorlevel 1 echo [WARN] CTranslate2 unavailable; NLLB engine will not be bundled.
"%VENV_PY%" -m pip install -r requirements-wgcapture.txt
if errorlevel 1 echo [WARN] WGCapture unavailable; building with MSS fallback only.

echo.
echo [2/5] Running automated tests...
"%VENV_PY%" -m unittest discover -s tests -v
if errorlevel 1 goto failed

echo.
echo [3/5] Building the application with PyInstaller...
"%VENV_PY%" -m PyInstaller --noconfirm --clean "GlassTranslator.spec"
if errorlevel 1 goto failed
if not exist "%PROJECT_ROOT%\dist\GlassTranslator\GlassTranslator.exe" (
  echo [ERROR] PyInstaller finished but the EXE was not found.
  goto failed
)

echo.
echo [4/5] Adding portable launcher and Persian guides...
copy /Y "%PROJECT_ROOT%\scripts\run_portable_windows.bat" "%PROJECT_ROOT%\dist\GlassTranslator\run_portable_windows.bat" >nul
copy /Y "%PROJECT_ROOT%\docs\README_FA.md" "%PROJECT_ROOT%\dist\GlassTranslator\README_FA.md" >nul
copy /Y "%PROJECT_ROOT%\docs\README_BUILD_EXE_FA.md" "%PROJECT_ROOT%\dist\GlassTranslator\README_BUILD_EXE_FA.md" >nul
copy /Y "%PROJECT_ROOT%\docs\TRANSLATION_ENGINES_FA.md" "%PROJECT_ROOT%\dist\GlassTranslator\TRANSLATION_ENGINES_FA.md" >nul
copy /Y "%PROJECT_ROOT%\docs\THIRD_PARTY_NOTICES.md" "%PROJECT_ROOT%\dist\GlassTranslator\THIRD_PARTY_NOTICES.md" >nul
copy /Y "%PROJECT_ROOT%\scripts\download_offline_model.py" "%PROJECT_ROOT%\dist\GlassTranslator\download_offline_model.py" >nul
copy /Y "%PROJECT_ROOT%\scripts\download_offline_model.bat" "%PROJECT_ROOT%\dist\GlassTranslator\download_offline_model.bat" >nul
if not exist "%PROJECT_ROOT%\dist\GlassTranslator\data" mkdir "%PROJECT_ROOT%\dist\GlassTranslator\data"

echo.
echo [5/5] Creating the distributable ZIP...
if exist "%PROJECT_ROOT%\GlassTranslator_Windows_x64_v%APP_VERSION%.zip" del /q "%PROJECT_ROOT%\GlassTranslator_Windows_x64_v%APP_VERSION%.zip"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Compress-Archive -Path '%PROJECT_ROOT%\dist\GlassTranslator\*' -DestinationPath '%PROJECT_ROOT%\GlassTranslator_Windows_x64_v%APP_VERSION%.zip' -Force"
if errorlevel 1 (
  echo [WARN] EXE was built but ZIP creation failed. Keep the complete dist\GlassTranslator folder.
) else (
  echo [OK] ZIP created.
)

echo.
echo ================================================================
echo BUILD FINISHED
echo EXE: %PROJECT_ROOT%\dist\GlassTranslator\GlassTranslator.exe
echo ZIP: %PROJECT_ROOT%\GlassTranslator_Windows_x64_v%APP_VERSION%.zip
echo PP-OCRv6 model weights are downloaded on first OCR start.
echo WGCapture captures the selected game window when available; otherwise MSS fallback is used.
echo Marian ONNX model is downloaded on first offline translation or with scripts\download_offline_model.bat.
echo NLLB-200 Fast (600M) and Quality (1.3B) weights are downloaded separately from Settings; both are non-commercial CC-BY-NC-4.0.
echo Free online translation uses unofficial no-key Googletrans with Mozhi/MyMemory fallbacks.
echo Google Cloud Translation is optional and requires an API key; LM Studio remains optional.
echo Keep the entire output folder together; do not copy only the EXE.
echo ================================================================
pause
exit /b 0

:failed
echo.
echo BUILD FAILED. Keep the error text shown above and share it for diagnosis.
pause
exit /b 1
