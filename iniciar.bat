@echo off
rem Inicia Warren Strategy en Windows: motor (motor.py), API FastAPI + React (127.0.0.1:8600)
rem e interfaz Streamlit (8501).
rem
rem   iniciar.bat                     -> motor + API/React (8600) + Streamlit (8501)
rem   iniciar.bat --sin-motor         -> sin motor en segundo plano
rem   iniciar.bat --sin-api           -> solo motor + Streamlit (sin FastAPI/React)
rem   iniciar.bat --server.port=8502  -> los demas argumentos se pasan a Streamlit
rem
rem El motor y la API corren en ventanas minimizadas. Al cerrar la interfaz (Ctrl+C)
rem este script los detiene tambien.
setlocal EnableExtensions
cd /d "%~dp0"

set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

set "CON_MOTOR=1"
set "CON_API=1"
set "ARGS_UI="
:leer_args
if "%~1"=="" goto fin_args
if /i "%~1"=="--sin-motor" (
  set "CON_MOTOR=0"
) else if /i "%~1"=="--sin-api" (
  set "CON_API=0"
) else (
  set "ARGS_UI=%ARGS_UI% %1"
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
"%PY%" -c "import streamlit" >nul 2>&1
if errorlevel 1 (
  echo.
  echo [ERROR] Faltan las dependencias del proyecto ^(streamlit y demas^).
  echo   Abre CMD en esta carpeta y ejecuta:
  echo     python -m venv .venv
  echo     .venv\Scripts\pip install -r requirements.txt
  echo.
  pause
  exit /b 1
)

set "DIR_MOTOR=%TRADING_MOTOR_DIR%"
if "%DIR_MOTOR%"=="" set "DIR_MOTOR=.motor"

if "%CON_MOTOR%"=="1" (
  if not exist "%DIR_MOTOR%" mkdir "%DIR_MOTOR%"
  start "Warren motor" /min cmd /c ""%PY%" motor.py >> "%DIR_MOTOR%\motor.log" 2>&1"
  echo Motor en segundo plano iniciado. Registro: %DIR_MOTOR%\motor.log
)

set "API_INICIADA=0"
if "%CON_API%"=="1" (
  "%PY%" -c "import fastapi, uvicorn" >nul 2>&1
  if not errorlevel 1 (
    if not exist "web\dist\index.html" if exist "web\package.json" (
      where npm >nul 2>&1
      if not errorlevel 1 (
        echo Compilando frontend React ^(web\dist^)...
        pushd web
        if not exist "node_modules" call npm install
        call npm run build
        popd
      ) else (
        echo Aviso: npm no esta instalado; se arranca la API sin compilar web\dist.
      )
    )
    if not exist "%DIR_MOTOR%" mkdir "%DIR_MOTOR%"
    start "Warren API" /min cmd /c ""%PY%" -m uvicorn api.main:app --host 127.0.0.1 --port 8600 >> "%DIR_MOTOR%\api.log" 2>&1"
    set "API_INICIADA=1"
    echo API FastAPI + Web React iniciada: http://127.0.0.1:8600 ^(docs: /docs^). Registro: %DIR_MOTOR%\api.log
  ) else (
    echo Aviso: faltan fastapi/uvicorn en %PY%; ejecuta .venv\Scripts\pip install -r requirements.txt
  )
)

"%PY%" -m streamlit run ui\app.py %ARGS_UI%
set "ERR_UI=%ERRORLEVEL%"

if "%API_INICIADA%"=="1" (
  echo Deteniendo API FastAPI/React...
  taskkill /fi "WINDOWTITLE eq Warren API*" /t /f >nul 2>&1
)
if "%CON_MOTOR%"=="1" (
  echo Deteniendo motor...
  taskkill /fi "WINDOWTITLE eq Warren motor*" /t /f >nul 2>&1
)
if not "%ERR_UI%"=="0" (
  echo.
  echo La interfaz termino con error ^(codigo %ERR_UI%^). Revisa el mensaje de arriba.
  pause
)
endlocal
