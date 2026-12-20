@echo off
setlocal
if exist "%~dp0Studio.json" if exist "%~dp0..\Ifscape.Cli.exe" goto installed
python -B -X utf8 "%~dp0..\ifscape.py" studio open %*
set "status=%errorlevel%"
goto done
:installed
"%~dp0..\Ifscape.Cli.exe" studio open %*
set "status=%errorlevel%"
:done
if not "%status%"=="0" if "%~1"=="" pause
exit /b %status%
