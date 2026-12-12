@echo off
setlocal
if "%~1"=="" (
  echo Ifscape Studio ^| Preparing Skyway. Keep this window open until you close the editor.
  echo The first local Web build may take a few minutes.
)
python -B -X utf8 "%~dp0ifscape.py" studio open %*
set "status=%errorlevel%"
if not "%status%"=="0" if "%~1"=="" pause
exit /b %status%
