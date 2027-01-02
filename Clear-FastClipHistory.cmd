@echo off
setlocal
set "FASTCLIP_CLEAR_LAUNCHER=%~f0"
set "FASTCLIP_CLEAR_SCRIPT=%~dp0Clear-FastClipHistory.ps1"

if not exist "%FASTCLIP_CLEAR_SCRIPT%" (
    echo ERROR: Clear-FastClipHistory.ps1 was not found next to this launcher.
    exit /b 1
)

powershell.exe -NoProfile -Command "$identity = [Security.Principal.WindowsIdentity]::GetCurrent(); $principal = New-Object Security.Principal.WindowsPrincipal($identity); if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { exit 0 } else { exit 1 }"
if errorlevel 1 goto elevate

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%FASTCLIP_CLEAR_SCRIPT%"
set "FASTCLIP_CLEAR_EXIT=%ERRORLEVEL%"
echo.
if "%FASTCLIP_CLEAR_EXIT%"=="0" (
    echo Done.
) else (
    echo ERROR: FastClip history was not cleared successfully.
)
exit /b %FASTCLIP_CLEAR_EXIT%

:elevate
powershell.exe -NoProfile -Command "try { $quotes = [string][char]34; $arguments = '/d /c ' + $quotes + $quotes + $env:FASTCLIP_CLEAR_LAUNCHER + $quotes + $quotes; Start-Process -FilePath $env:ComSpec -ArgumentList $arguments -Verb RunAs -ErrorAction Stop; exit 0 } catch { Write-Host ('Unable to request administrator access: ' + $_.Exception.Message); exit 1 }"
if errorlevel 1 (
    exit /b 1
)
exit /b 0
