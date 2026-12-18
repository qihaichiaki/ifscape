@echo off
setlocal
python -B -X utf8 "%~dp0..\ifscape.py" studio open %*
set "status=%errorlevel%"
if not "%status%"=="0" if "%~1"=="" pause
exit /b %status%
