@echo off
rem EpiSpan on Windows: double-click to start the local server and open the
rem landing page in your browser. Close this window (or press Ctrl-C) to stop.
rem
rem Arguments are passed to serve.py, e.g. another port:
rem     start_windows.bat 8001
setlocal
cd /d "%~dp0"

if exist "%~dp0serve.py" goto extracted
echo.
echo serve.py was not found next to this file.
echo If you opened this from inside the zip, extract the zip first:
echo right-click the zip, choose "Extract All", then run start_windows.bat
echo from the extracted folder.
echo.
pause
exit /b 1

:extracted
title EpiSpan
echo Starting EpiSpan. This can take a few seconds.
echo Leave this window open while you work; close it to stop EpiSpan.
echo.
call "%~dp0run_windows.bat" serve.py --open %*
if errorlevel 1 (
  echo.
  echo EpiSpan stopped with an error; the message is above.
  echo If it says the port is in use, EpiSpan is probably already running:
  echo open http://localhost:8000/ in your browser, or pick another port
  echo with:  start_windows.bat 8001
  echo.
  pause
)
