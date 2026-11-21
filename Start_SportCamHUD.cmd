@echo off
setlocal
pushd "%~dp0"
rem Portable runtime first (isolated: -s no user site, -E no PYTHON* env), then system Python.
if exist "python\python.exe" (
    "python\python.exe" -s -E "SportCamHUD.py" %*
) else (
    python "SportCamHUD.py" %*
)
set "APP_EXIT_CODE=%ERRORLEVEL%"
if not "%APP_EXIT_CODE%"=="0" (
    echo SportCamHUD exited with code %APP_EXIT_CODE%.
    echo Startup output is shown above. Press any key to close this window.
    pause >nul
)
popd
exit /b %APP_EXIT_CODE%
