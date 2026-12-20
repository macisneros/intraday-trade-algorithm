#!/usr/bin/env bash
# Inicia Warren Strategy: el motor en segundo plano (motor.py) y la app FastAPI + React (127.0.0.1:8600).
# Al cerrar (Ctrl+C) o detener el contenedor se detienen ambos.
#
#   ./iniciar.sh                  → motor + API/React en http://127.0.0.1:8600 (abre el navegador)
#   ./iniciar.sh --sin-motor      → solo API/React (sin motor en segundo plano)
#   ./iniciar.sh --sin-navegador  → no abre el navegador automáticamente
#   ./iniciar.sh --port 8601      → los demás argumentos se pasan a uvicorn
set -uo pipefail
cd "$(dirname "$0")"

PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"

CON_MOTOR=1
ABRIR_NAV=1
PUERTO="8600"
ARGS_API=()
SIGUIENTE_ES_PUERTO=0
for arg in "$@"; do
  if [ "$SIGUIENTE_ES_PUERTO" = "1" ]; then
    PUERTO="$arg"
    ARGS_API+=("$arg")
    SIGUIENTE_ES_PUERTO=0
  elif [ "$arg" = "--sin-motor" ]; then
    CON_MOTOR=0
  elif [ "$arg" = "--sin-navegador" ]; then
    ABRIR_NAV=0
  elif [ "$arg" = "--port" ]; then
    SIGUIENTE_ES_PUERTO=1
    ARGS_API+=("$arg")
  elif [[ "$arg" == --port=* ]]; then
    PUERTO="${arg#--port=}"
    ARGS_API+=("$arg")
  else
    ARGS_API+=("$arg")
  fi
done

if ! "$PY" -c "import fastapi, uvicorn" >/dev/null 2>&1; then
  echo "[ERROR] Faltan fastapi/uvicorn en $PY."
  echo "  Instala dependencias con: $PY -m pip install -r requirements.txt"
  exit 1
fi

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

DIR_MOTOR="${TRADING_MOTOR_DIR:-.motor}"
MOTOR_PID=""
API_PID=""

detener_todo() {
  trap - EXIT INT TERM HUP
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
  mkdir -p "$DIR_MOTOR"
  "$PY" motor.py >> "$DIR_MOTOR/motor.log" 2>&1 &
  MOTOR_PID=$!
  echo "Motor en segundo plano iniciado (pid $MOTOR_PID). Registro: $DIR_MOTOR/motor.log"
fi

URL_APP="http://127.0.0.1:${PUERTO}"
echo "Iniciando Warren Strategy (React + FastAPI) en $URL_APP (docs: $URL_APP/docs)…"

# Comprobación de si el usuario ya pasó --port; si no, fijamos el puerto por defecto 8600.
TIENE_PUERTO=0
for a in "${ARGS_API[@]+"${ARGS_API[@]}"}"; do
  if [ "$a" = "--port" ] || [[ "$a" == --port=* ]]; then
    TIENE_PUERTO=1
    break
  fi
done

if [ "$TIENE_PUERTO" = "1" ]; then
  "$PY" -m uvicorn api.main:app --host 127.0.0.1 "${ARGS_API[@]}" &
else
  "$PY" -m uvicorn api.main:app --host 127.0.0.1 --port "$PUERTO" "${ARGS_API[@]+"${ARGS_API[@]}"}" &
fi
API_PID=$!

if [ "$ABRIR_NAV" = "1" ]; then
  (
    for _ in $(seq 1 30); do
      if "$PY" -c "import urllib.request; urllib.request.urlopen('$URL_APP/api/salud', timeout=0.5)" >/dev/null 2>&1; then
        break
      fi
      sleep 0.2
    done
    if command -v open >/dev/null 2>&1; then
      open "$URL_APP" >/dev/null 2>&1 || true
    elif command -v xdg-open >/dev/null 2>&1; then
      xdg-open "$URL_APP" >/dev/null 2>&1 || true
    fi
  ) &
fi

wait "$API_PID"
