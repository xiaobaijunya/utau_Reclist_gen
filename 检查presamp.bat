@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
    py -3 -X utf8 "%~dp0check_presamp.py"
) else (
    python -X utf8 "%~dp0check_presamp.py"
)
echo.
pause
endlocal
