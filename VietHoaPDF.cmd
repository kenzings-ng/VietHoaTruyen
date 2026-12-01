@echo off
setlocal
set "PYTHONUTF8=1"
set "TOOL=%~dp0"
set "PY=%TOOL%..\.vietocr\Scripts\python.exe"
if not exist "%PY%" (
    set "PY=%TOOL%.venv\Scripts\python.exe"
    if not exist "%TOOL%.venv\Scripts\python.exe" (
        py -3.12 -m venv "%TOOL%.venv" || goto :fail
    )
    "%TOOL%.venv\Scripts\python.exe" -c "import pymupdf,tesserocr,rapidocr_onnxruntime,PIL,cv2" >nul 2>&1
    if errorlevel 1 (
        "%TOOL%.venv\Scripts\python.exe" -m pip install -r "%TOOL%requirements.txt" || goto :fail
    )
)
"%PY%" "%TOOL%app.py" %*
if errorlevel 1 exit /b 1
exit /b 0
:fail
echo Could not launch. Install Python 3.12 x64 with Tcl/Tk and the Python Launcher.
pause
exit /b 1