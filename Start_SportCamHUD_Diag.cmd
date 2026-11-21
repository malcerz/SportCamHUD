@echo off
setlocal
pushd "%~dp0"
set "LOG_FILE=%~dp0sportcamhud_intel_diag.log"
echo Recording stdout/stderr to "%LOG_FILE%" ...
if exist "python\python.exe" (
    powershell -NoProfile -Command "& { & '.\python\python.exe' -s -E 'SportCamHUD.py' %* 2>&1 | Tee-Object -FilePath '%LOG_FILE%' ; exit $LASTEXITCODE }"
) else (
    powershell -NoProfile -Command "& { & python 'SportCamHUD.py' %* 2>&1 | Tee-Object -FilePath '%LOG_FILE%' ; exit $LASTEXITCODE }"
)
set "APP_EXIT_CODE=%ERRORLEVEL%"
echo Exit code: %APP_EXIT_CODE%>>"%LOG_FILE%"
if not "%APP_EXIT_CODE%"=="0" (
    echo SportCamHUD exited with code %APP_EXIT_CODE%. Log saved at "%LOG_FILE%".
    pause >nul
)
popd
exit /b %APP_EXIT_CODE%
