@echo off
setlocal
set "PROJECT_ROOT=%~dp0.."
for %%I in ("%PROJECT_ROOT%") do set "PROJECT_ROOT=%%~fI"
cd /d "%PROJECT_ROOT%"
where py >nul 2>nul
if errorlevel 1 (
  echo Python Launcher was not found. Install Python 3.11 x64 first.
  pause
  exit /b 1
)
if not exist .venv\Scripts\python.exe (
  py -3.11 -m venv .venv
  if errorlevel 1 (
    echo Could not create a Python 3.11 environment. Check your Python installation.
    pause
    exit /b 1
  )
)
set "PY=%PROJECT_ROOT%\.venv\Scripts\python.exe"
"%PY%" -m pip install --upgrade pip
if errorlevel 1 goto failed
echo.
echo [1/4] Installing PaddlePaddle 3.2.0 CPU runtime...
"%PY%" -m pip install -r requirements-paddle-cpu.txt -i https://www.paddlepaddle.org.cn/packages/stable/cpu/
if errorlevel 1 goto failed
echo.
echo [2/4] Installing Glass Translator and PaddleOCR dependencies...
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto failed
echo.
echo [3/4] Trying optional Windows Graphics Capture backend...
"%PY%" -m pip install -r requirements-wgcapture.txt
if errorlevel 1 (
  echo [WARN] WGCapture could not be installed. Glass Translator will use MSS fallback.
)
echo.
echo [4/4] Downloading and validating all PP-OCRv6 model profiles...
"%PY%" packaging\prepare_ocr_models.py
if errorlevel 1 goto failed

echo.
echo [OK] Tiny, Small and Medium OCR models were verified in build\ocr-models.
echo Setup finished. Run scripts\run_windows.bat to start Glass Translator.
echo Source setup requires internet access for the initial OCR model download.
echo WGCapture is optional; MSS remains the fallback if window capture is unavailable.
echo Optional: run scripts\install_nllb_engine.bat only if you want the NLLB offline translator.
echo NLLB Fast (600M) and Quality (1.3B) weights are downloaded separately from Settings; both are non-commercial only.
pause
exit /b 0
:failed
echo.
echo Installation failed. Check the internet connection and pip error above.
pause
exit /b 1
