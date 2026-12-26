@echo off
setlocal
cd /d "%~dp0"

rem Keep this wrapper ASCII-only with CRLF line endings for cmd.exe.
where python >nul 2>nul
if errorlevel 1 goto fallback_py
python -X utf8 "%~dp0run_config.py" %*
goto done

:fallback_py
py -3 -X utf8 "%~dp0run_config.py" %*

:done
set "RUN_EXIT=%ERRORLEVEL%"
echo.
pause
endlocal & exit /b %RUN_EXIT%
