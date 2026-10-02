@echo off
rem EpiSpan on Windows: run serve.py or any script with the right Python.
rem
rem     run_windows.bat scripts\tutorial.py
rem     run_windows.bat scripts\export_coding.py
rem
rem This is the Windows form of "python3 <script> [arguments]" in the README.
rem It finds Python 3.8 or newer ("py" launcher first, then "python") and turns
rem on Python's UTF-8 mode so files read the same as on macOS and Linux.
setlocal
set "PYTHONUTF8=1"
set "PY="

py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if defined PY goto have_python

python -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" >nul 2>nul
if not errorlevel 1 set "PY=python"
if defined PY goto have_python

echo.
echo EpiSpan needs Python 3.8 or newer, and none was found on this computer.
echo.
echo   1. Install Python from https://www.python.org/downloads/windows/
echo      and keep the "py launcher" option ticked in the installer.
echo   2. Run this file again.
echo.
exit /b 9

:have_python
if "%~1"=="" goto usage
%PY% %*
exit /b %errorlevel%

:usage
echo usage: run_windows.bat ^<script.py^> [arguments]
echo   e.g. run_windows.bat scripts\tutorial.py
echo To start EpiSpan itself, double-click start_windows.bat instead.
exit /b 2
