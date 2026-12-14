@echo off
setlocal
cd /d "%~dp0" || exit /b 1
python -X utf8 cleaner.py apply
set "result=%errorlevel%"
pause
exit /b %result%
