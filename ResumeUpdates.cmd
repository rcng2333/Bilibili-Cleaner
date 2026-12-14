@echo off
setlocal
cd /d "%~dp0" || exit /b 1
python -X utf8 cleaner.py resume-updates
set "result=%errorlevel%"
pause
exit /b %result%
