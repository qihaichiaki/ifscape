@echo off
rem Emscripten's Windows drivers use -E, so PYTHONDONTWRITEBYTECODE alone is ignored.
if not defined IFSCAPE_BUILD_PYTHON exit /b 1
"%IFSCAPE_BUILD_PYTHON%" -B %*
exit /b %errorlevel%
