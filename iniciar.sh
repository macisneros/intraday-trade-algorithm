#!/usr/bin/env bash
# Inicia Warren Strategy: motor en segundo plano (motor.py), API FastAPI + React (127.0.0.1:8600)
# e interfaz Streamlit (8501). Al cerrar la interfaz (Ctrl+C) o detener el contenedor se detienen todos.
#
#   ./iniciar.sh                     → motor + API/React (8600) + Streamlit (8501)
#   ./iniciar.sh --sin-motor         → sin motor en segundo plano
#   ./iniciar.sh --sin-api           → solo motor + Streamlit (sin FastAPI/React)
#   ./iniciar.sh --server.port=8502  → los demás argumentos se pasan a Streamlit
set -uo pipefail
cd "$(dirname "$0")"

PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"

CON_MOTOR=1
CON_API=1
ARGS_UI=()
for arg in "$@"; do
  if [ "$arg" = "--sin-motor" ]; then
    CON_MOTOR=0
  elif [ "$arg" = "--sin-api" ]; then
    CON_API=0
  else
    ARGS_UI+=("$arg")
  fi
done

DIR_MOTOR="${TRADING_MOTOR_DIR:-.motor}"
MOTOR_PID=""
API_PID=""
UI_PID=""

detener_todo() {
  trap - EXIT INT TERM HUP
  if [ -n "$UI_PID" ] && kill -0 "$UI_PID" 2>/dev/null; then
    kill "$UI_PID" 2>/dev/null || true
  fi
  if [ -n "$API_PID" ] && kill -0 "$API_PID" 2>/dev/null; then
    echo "Deteniendo API FastAPI/React (pid $API_PID)…"
    kill "$API_PID" 2>/dev/null || true
  fi
  if [ -n "$MOTOR_PID" ] && kill -0 "$MOTOR_PID" 2>/dev/null; then
    echo "Deteniendo motor (pid $MOTOR_PID)…"
    kill "$MOTOR_PID" 2>/dev/null || true
  fi
  wait 2>/dev/null || true
}
trap detener_todo EXIT INT TERM HUP  # HUP: cerrar la ventana de Terminal

if [ "$CON_MOTOR" = "1" ]; then
  # Misma carpeta que usa el motor para su estado (TRADING_MOTOR_DIR en Docker)
  mkdir -p "$DIR_MOTOR"
  "$PY" motor.py >> "$DIR_MOTOR/motor.log" 2>&1 &
  MOTOR_PID=$!
  echo "Motor en segundo plano iniciado (pid $MOTOR_PID). Registro: $DIR_MOTOR/motor.log"
fi

if [ "$CON_API" = "1" ]; then
  if "$PY" -c "import fastapi, uvicorn" >/dev/null 2>&1; then
    if [ ! -f "web/dist/index.html" ] && [ -f "web/package.json" ]; then
      if command -v npm >/dev/null 2>&1; then
        echo "Compilando frontend React (web/dist)…"
        (
          cd web
          [ -d "node_modules" ] || npm install
          npm run build
        ) || echo "Aviso: no se pudo compilar web/dist; la API arrancará igualmente."
      else
        echo "Aviso: npm no está instalado; se arranca la API sin compilar web/dist."
      fi
    fi
    mkdir -p "$DIR_MOTOR"
    "$PY" -m uvicorn api.main:app --host 127.0.0.1 --port 8600 >> "$DIR_MOTOR/api.log" 2>&1 &
    API_PID=$!
    echo "API FastAPI + Web React iniciada (pid $API_PID): http://127.0.0.1:8600 (docs: /docs). Registro: $DIR_MOTOR/api.log"
  else
    echo "Aviso: faltan fastapi/uvicorn en $PY; instala requirements.txt para levantar la API en 8600."
  fi
fi

# La interfaz corre en segundo plano y el script la espera: así Ctrl+C o `docker stop`
# llegan al instante y se detienen todos los procesos.
"$PY" -m streamlit run ui/app.py "${ARGS_UI[@]+"${ARGS_UI[@]}"}" &
UI_PID=$!
wait "$UI_PID"
