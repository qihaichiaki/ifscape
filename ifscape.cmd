@echo off
setlocal
python -X utf8 "%~dp0ifscape.py" %*
exit /b %ERRORLEVEL%
