@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

set "CONFIG_FILE=%~1"
if not defined CONFIG_FILE (
    set /p "CONFIG_FILE=请输入配置文件路径（可直接拖入，回车默认 生成配置.txt）："
)
if not defined CONFIG_FILE set "CONFIG_FILE=生成配置.txt"

where python >nul 2>nul
if errorlevel 1 (
    py -3 -X utf8 "%~dp0run_config.py" "%CONFIG_FILE%"
) else (
    python -X utf8 "%~dp0run_config.py" "%CONFIG_FILE%"
)
echo.
pause
endlocal
