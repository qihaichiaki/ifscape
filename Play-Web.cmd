@echo off
setlocal
echo Ifscape Engine / Web  -  keep this window open while playing. Press Ctrl+C to stop.
python -X utf8 "%~dp0ifscape.py" serve %*
if errorlevel 1 (
  echo Extract the Web collection under dist\v0.3.0 or pass the directory containing index.html.
  echo If port 8174 is already in use run Play-Web.cmd --port 0
  pause
  exit /b 1
)
