@echo off
setlocal
echo Ifscape Engine / Web  -  keep this window open while playing. Press Ctrl+C to stop.
python -B -X utf8 "%~dp0..\ifscape.py" serve %*
if errorlevel 1 (
  echo Extract the Web collection under the current version in dist or pass the directory containing index.html.
  echo If port 8174 is already in use run "%~f0" --port 0
  pause
  exit /b 1
)
