@echo off
rem Inicia Warren Strategy en Windows: motor en segundo plano (motor.py) y app FastAPI + React (127.0.0.1:8600).
rem
rem   iniciar.bat                  -> motor + API/React en http://127.0.0.1:8600 (abre el navegador)
rem   iniciar.bat --sin-motor      -> solo API/React (sin motor en segundo plano)
rem   iniciar.bat --sin-navegador  -> no abre el navegador automaticamente
rem   iniciar.bat --port 8601      -> los demas argumentos se pasan a uvicorn
rem
rem El motor corre en una ventana minimizada llamada "Warren motor". Al cerrar (Ctrl+C)
rem este script lo detiene tambien.
setlocal EnableExtensions
cd /d "%~dp0"

set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

set "CON_MOTOR=1"
set "ABRIR_NAV=1"
set "PUERTO=8600"
set "TIENE_PUERTO=0"
set "ARGS_API="
:leer_args
if "%~1"=="" goto fin_args
if /i "%~1"=="--sin-motor" (
  set "CON_MOTOR=0"
) else if /i "%~1"=="--sin-navegador" (
  set "ABRIR_NAV=0"
) else if /i "%~1"=="--port" (
  set "TIENE_PUERTO=1"
  set "PUERTO=%~2"
  set "ARGS_API=%ARGS_API% %1 %2"
  shift
) else (
  set "ARGS_API=%ARGS_API% %1"
)
shift
goto leer_args
:fin_args

rem Comprobaciones previas: si falta algo, se explica y la ventana no se cierra sola.
"%PY%" --version >nul 2>&1
if errorlevel 1 (
  echo.
  echo [ERROR] No se encontro Python.
  echo   - Instala Python 3.12 desde https://www.python.org ^(marca "Add python.exe to PATH"^)
  echo   - o crea el entorno del proyecto:  python -m venv .venv
  echo.
  pause
  exit /b 1
)
"%PY%" -c "import fastapi, uvicorn" >nul 2>&1
if errorlevel 1 (
  echo.
  echo [ERROR] Faltan las dependencias del proyecto ^(fastapi, uvicorn y demas^).
  echo   Abre CMD en esta carpeta y ejecuta:
  echo     python -m venv .venv
  echo     .venv\Scripts\pip install -r requirements.txt
  echo.
  pause
  exit /b 1
)

rem Compilar el frontend si falta o si algo de web\ es mas nuevo que la ultima compilacion
rem (p. ej. tras un `git pull`); asi no hace falta acordarse de `npm run build`.
set "WEB_COMPILAR=0"
set "WEB_INSTALAR=0"
if exist "web\package.json" (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$d = Get-Item 'web\dist\index.html' -ErrorAction SilentlyContinue; if (-not $d) { exit 1 }; $n = Get-ChildItem -Path 'web\src','web\index.html','web\package.json','web\package-lock.json','web\vite.config.ts','web\tsconfig*.json' -Recurse -File -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -gt $d.LastWriteTime } | Select-Object -First 1; if ($n) { exit 1 } else { exit 0 }"
  if errorlevel 1 set "WEB_COMPILAR=1"
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$m = Get-Item 'web\node_modules\.package-lock.json' -ErrorAction SilentlyContinue; if (-not $m) { exit 1 }; $n = Get-ChildItem -Path 'web\package.json','web\package-lock.json' -File -ErrorAction SilentlyContinue | Where-Object { $_.LastWriteTime -gt $m.LastWriteTime } | Select-Object -First 1; if ($n) { exit 1 } else { exit 0 }"
  if errorlevel 1 set "WEB_INSTALAR=1"
)
if "%WEB_COMPILAR%"=="1" (
  where npm >nul 2>&1
  if not errorlevel 1 (
    echo Compilando frontend React ^(web\dist^)...
    pushd web
    if "%WEB_INSTALAR%"=="1" call npm install
    call npm run build
    if errorlevel 1 echo Aviso: no se pudo compilar web\dist; la API arrancara igualmente.
    popd
  ) else (
    echo Aviso: npm no esta instalado; se arranca la API sin compilar web\dist.
  )
)

set "DIR_MOTOR=%TRADING_MOTOR_DIR%"
if "%DIR_MOTOR%"=="" set "DIR_MOTOR=.motor"

if "%CON_MOTOR%"=="1" (
  if not exist "%DIR_MOTOR%" mkdir "%DIR_MOTOR%"
  start "Warren motor" /min cmd /c ""%PY%" motor.py >> "%DIR_MOTOR%\motor.log" 2>&1"
  echo Motor en segundo plano iniciado. Registro: %DIR_MOTOR%\motor.log
)

set "URL_APP=http://127.0.0.1:%PUERTO%"
echo Iniciando Warren Strategy ^(React + FastAPI^) en %URL_APP% ^(docs: %URL_APP%/docs^)...

if "%ABRIR_NAV%"=="1" (
  start "" /b cmd /c "timeout /t 2 /nobreak >nul & start "" "%URL_APP%""
)

if "%TIENE_PUERTO%"=="1" (
  "%PY%" -m uvicorn api.main:app --host 127.0.0.1 %ARGS_API%
) else (
  "%PY%" -m uvicorn api.main:app --host 127.0.0.1 --port %PUERTO% %ARGS_API%
)
set "ERR_API=%ERRORLEVEL%"

if "%CON_MOTOR%"=="1" (
  echo Deteniendo motor...
  taskkill /fi "WINDOWTITLE eq Warren motor*" /t /f >nul 2>&1
)
if not "%ERR_API%"=="0" (
  echo.
  echo La app termino con error ^(codigo %ERR_API%^). Revisa el mensaje de arriba.
  pause
)
endlocal
