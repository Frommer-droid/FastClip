@echo off
cd /d "%~dp0"
if not exist "%~dp0.venv\Scripts\pythonw.exe" goto missing
if not exist "%~dp0fastclip.pyw" goto missing
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0fastclip.pyw" %*
exit /b %errorlevel%

:missing
echo FastClip requires .venv\Scripts\pythonw.exe and fastclip.pyw in the project.
pause
exit /b 1
