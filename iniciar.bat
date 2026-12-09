@echo off
rem Inicia Warren Strategy en Windows: el motor en segundo plano (motor.py) y la interfaz (Streamlit).
rem
rem   iniciar.bat                     -> motor + interfaz
rem   iniciar.bat --sin-motor         -> solo la interfaz
rem   iniciar.bat --server.port=8502  -> los demas argumentos se pasan a Streamlit
rem
rem El motor corre en una ventana minimizada llamada "Warren motor". Al cerrar la interfaz
rem (Ctrl+C) este script la cierra tambien.
setlocal EnableExtensions
cd /d "%~dp0"

set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"

set "CON_MOTOR=1"
set "ARGS_UI="
:leer_args
if "%~1"=="" goto fin_args
if /i "%~1"=="--sin-motor" (
  set "CON_MOTOR=0"
) else (
  set "ARGS_UI=%ARGS_UI% %1"
)
shift
goto leer_args
:fin_args

if "%CON_MOTOR%"=="1" (
  if not exist ".motor" mkdir ".motor"
  start "Warren motor" /min cmd /c ""%PY%" motor.py >> ".motor\motor.log" 2>&1"
  echo Motor en segundo plano iniciado. Registro: .motor\motor.log
)

"%PY%" -m streamlit run ui\app.py %ARGS_UI%

if "%CON_MOTOR%"=="1" (
  echo Deteniendo motor...
  taskkill /fi "WINDOWTITLE eq Warren motor*" /t /f >nul 2>&1
)
endlocal
