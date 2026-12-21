@echo off
setlocal EnableExtensions

set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"
cd /d "%SCRIPT_DIR%"

set "ENV_FILE=%SCRIPT_DIR%\.env"
set "ENV_HOST="
set "ENV_PORT="

if exist "%ENV_FILE%" (
    for /f "usebackq tokens=1,* delims==" %%A in ("%ENV_FILE%") do (
        set "K=%%~A"
        set "V=%%~B"
        call :parse_env
    )
)

if not defined WEB_HOST set "WEB_HOST=%ENV_HOST%"
if not defined WEB_PORT set "WEB_PORT=%ENV_PORT%"
if not defined WEB_HOST set "WEB_HOST=127.0.0.1"
if not defined WEB_PORT set "WEB_PORT=8050"

set "URL=http://%WEB_HOST%:%WEB_PORT%"
set "STATUS_URL=%URL%/api/status"
set "SHUTDOWN_URL=%URL%/api/shutdown"
set "LOG_FILE=%SCRIPT_DIR%\logs\web_server.log"
set "ERR_FILE=%SCRIPT_DIR%\logs\web_server.err.log"
set "PID_FILE=%SCRIPT_DIR%\logs\web_server.pid"
set "PY_BIN=%SCRIPT_DIR%\.venv\Scripts\python.exe"

if not exist "%PY_BIN%" (
    echo [ERROR] No se encontro el entorno virtual en "%PY_BIN%".
    exit /b 1
)

set "MODE=default"
if "%~1"=="" goto :args_done
if /i "%~1"=="--stop" goto :stop_server
if /i "%~1"=="--app-window" (
    set "MODE=app"
    goto :args_done
)
echo Uso: %~nx0 [--app-window ^| --stop]
exit /b 2

:args_done
call :check_ready
if %errorlevel%==0 (
    call :open_ui
    exit /b 0
)

if not exist "%SCRIPT_DIR%\logs" mkdir "%SCRIPT_DIR%\logs"

set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
set "IADOTA_PY=%PY_BIN%"
set "IADOTA_RUN=%SCRIPT_DIR%\run_web.py"
set "IADOTA_DIR=%SCRIPT_DIR%"
set "IADOTA_HOST=%WEB_HOST%"
set "IADOTA_PORT=%WEB_PORT%"
set "IADOTA_LOG=%LOG_FILE%"
set "IADOTA_ERR=%ERR_FILE%"
set "IADOTA_PID=%PID_FILE%"
set "IADOTA_NO_PRELOAD=%IA_DOTA_NO_PRELOAD%"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$runArg = [char]34 + $env:IADOTA_RUN + [char]34; $argsList = @($runArg, '--no-browser', '--host', $env:IADOTA_HOST, '--port', $env:IADOTA_PORT); if ($env:IADOTA_NO_PRELOAD -eq '1') { $argsList += '--no-preload' }; $p = Start-Process -FilePath $env:IADOTA_PY -ArgumentList $argsList -WorkingDirectory $env:IADOTA_DIR -WindowStyle Hidden -RedirectStandardOutput $env:IADOTA_LOG -RedirectStandardError $env:IADOTA_ERR -PassThru; Set-Content -Path $env:IADOTA_PID -Value $p.Id -Encoding ASCII"
if %errorlevel% neq 0 (
    echo [ERROR] No se pudo iniciar el proceso del servidor. Revisa "%ERR_FILE%".
    exit /b 1
)

set "SERVER_PID="
if exist "%PID_FILE%" set /p SERVER_PID=<"%PID_FILE%"

set /a ATTEMPTS=0
:wait_loop
set /a ATTEMPTS+=1
call :check_ready
if %errorlevel%==0 (
    call :open_ui
    exit /b 0
)
if defined SERVER_PID (
    tasklist /FI "PID eq %SERVER_PID%" /NH 2>nul | find "%SERVER_PID%" >nul
    if errorlevel 1 goto :start_failed
)
if %ATTEMPTS% geq 30 goto :start_failed
powershell -NoProfile -Command "Start-Sleep -Milliseconds 500"
goto :wait_loop

:start_failed
if exist "%PID_FILE%" del /f /q "%PID_FILE%" >nul 2>&1
echo [ERROR] No se pudo iniciar el servidor IA DOTA v2. Revisa "%LOG_FILE%" y "%ERR_FILE%".
exit /b 1

:stop_server
"%PY_BIN%" -c "import sys, urllib.request; req = urllib.request.Request(sys.argv[1], data=b'{}', method='POST'); urllib.request.urlopen(req, timeout=1.5)" "%SHUTDOWN_URL%" >nul 2>&1
set /a STOP_ATTEMPTS=0
:stop_wait
call :check_ready
if %errorlevel% neq 0 goto :stop_cleanup
set /a STOP_ATTEMPTS+=1
if %STOP_ATTEMPTS% geq 12 goto :stop_cleanup
powershell -NoProfile -Command "Start-Sleep -Milliseconds 250"
goto :stop_wait

:stop_cleanup
if exist "%PID_FILE%" (
    set "IADOTA_PID=%PID_FILE%"
    powershell -NoProfile -ExecutionPolicy Bypass -Command "$pidTxt = (Get-Content -Path $env:IADOTA_PID -ErrorAction SilentlyContinue | Select-Object -First 1); if ($pidTxt -match '^\d+$') { $proc = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $pidTxt) -ErrorAction SilentlyContinue; if ($proc -and $proc.CommandLine -like '*run_web.py*') { Stop-Process -Id ([int]$pidTxt) -Force -ErrorAction SilentlyContinue; Start-Sleep -Milliseconds 500 } }"
    del /f /q "%PID_FILE%" >nul 2>&1
)
echo Servidor IA DOTA v2 detenido correctamente.
exit /b 0

:check_ready
"%PY_BIN%" -c "import sys, urllib.request; r = urllib.request.urlopen(sys.argv[1], timeout=1.0); sys.exit(0 if r.status == 200 else 1)" "%STATUS_URL%" >nul 2>&1
exit /b %errorlevel%

:open_ui
if "%IA_DOTA_NO_OPEN%"=="1" exit /b 0
if /i "%MODE%"=="app" (
    set "BRAVE_EXE="
    if exist "%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe" set "BRAVE_EXE=%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe"
    if not defined BRAVE_EXE if exist "%ProgramFiles(x86)%\BraveSoftware\Brave-Browser\Application\brave.exe" set "BRAVE_EXE=%ProgramFiles(x86)%\BraveSoftware\Brave-Browser\Application\brave.exe"
    if not defined BRAVE_EXE if exist "%LocalAppData%\BraveSoftware\Brave-Browser\Application\brave.exe" set "BRAVE_EXE=%LocalAppData%\BraveSoftware\Brave-Browser\Application\brave.exe"
    if defined BRAVE_EXE (
        start "" "%BRAVE_EXE%" --app="%URL%"
        exit /b 0
    )
)
start "" "%URL%"
exit /b 0

:parse_env
if "%K%"=="" exit /b 0
if "%K:~0,1%"=="#" exit /b 0
set "V=%V:"=%"
if /i "%K%"=="WEB_HOST" set "ENV_HOST=%V%"
if /i "%K%"=="WEB_PORT" set "ENV_PORT=%V%"
exit /b 0
