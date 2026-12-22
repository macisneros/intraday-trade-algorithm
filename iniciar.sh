#!/usr/bin/env bash
# Inicia Warren Strategy: el motor en segundo plano (motor.py) y la app FastAPI + React (127.0.0.1:8600).
# Al cerrar (Ctrl+C) o detener el contenedor se detienen ambos.
#
#   ./iniciar.sh                  → motor + API/React en http://127.0.0.1:8600 (abre el navegador)
#   ./iniciar.sh --sin-motor      → solo API/React (sin motor en segundo plano)
#   ./iniciar.sh --sin-navegador  → no abre el navegador automáticamente
#   ./iniciar.sh --permitir-reposo → no usa caffeinate (macOS): el Mac puede dormirse con la app abierta
#   ./iniciar.sh --port 8601      → los demás argumentos se pasan a uvicorn
set -uo pipefail
cd "$(dirname "$0")"

PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"

CON_MOTOR=1
ABRIR_NAV=1
EVITAR_REPOSO=1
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
  elif [ "$arg" = "--permitir-reposo" ]; then
    EVITAR_REPOSO=0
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

# Compilar el frontend si falta o si algo de web/ es más nuevo que la última compilación
# (p. ej. tras un `git pull`); así no hace falta acordarse de `npm run build`.
web_desactualizada() {
  [ -f "web/dist/index.html" ] || return 0
  [ -n "$(find web/src web/index.html web/package.json web/package-lock.json web/vite.config.ts web/tsconfig*.json \
    -newer web/dist/index.html -print 2>/dev/null | head -n 1)" ]
}
dependencias_desactualizadas() {
  [ -d "web/node_modules" ] || return 0
  [ -f "web/node_modules/.package-lock.json" ] || return 0
  [ -n "$(find web/package.json web/package-lock.json -newer web/node_modules/.package-lock.json -print 2>/dev/null | head -n 1)" ]
}
if [ -f "web/package.json" ] && web_desactualizada; then
  if command -v npm >/dev/null 2>&1; then
    echo "Compilando frontend React (web/dist)…"
    (
      if dependencias_desactualizadas; then
        cd web && npm install && cd ..
      fi
      cd web
      npm run build
    ) || echo "Aviso: no se pudo compilar web/dist; la API arrancará igualmente."
  else
    echo "Aviso: npm no está instalado; se arranca la API sin compilar web/dist."
  fi
fi

DIR_MOTOR="${TRADING_MOTOR_DIR:-.motor}"
MOTOR_PID=""
API_PID=""
CAFE_PID=""

VIGIA_PID=""

# Detiene un proceso con TERM y, si sigue vivo tras unos segundos, lo fuerza (KILL).
detener_pid() {
  local pid="$1" espera="${2:-8}"
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null || return 0
  kill "$pid" 2>/dev/null || true
  for _ in $(seq 1 $((espera * 5))); do
    kill -0 "$pid" 2>/dev/null || return 0
    sleep 0.2
  done
  echo "El proceso $pid no se detuvo a tiempo: se fuerza el cierre."
  kill -9 "$pid" 2>/dev/null || true
}

detener_todo() {
  trap - EXIT INT TERM HUP
  if [ -n "$VIGIA_PID" ] && kill -0 "$VIGIA_PID" 2>/dev/null; then
    kill "$VIGIA_PID" 2>/dev/null || true
  fi
  if [ -n "$API_PID" ] && kill -0 "$API_PID" 2>/dev/null; then
    echo "Deteniendo API FastAPI/React (pid $API_PID)…"
    detener_pid "$API_PID" 8
  fi
  if [ -n "$MOTOR_PID" ] && kill -0 "$MOTOR_PID" 2>/dev/null; then
    echo "Deteniendo motor (pid $MOTOR_PID)…"
    detener_pid "$MOTOR_PID" 15
  fi
  if [ -n "$CAFE_PID" ] && kill -0 "$CAFE_PID" 2>/dev/null; then
    kill "$CAFE_PID" 2>/dev/null || true
  fi
  wait 2>/dev/null || true
}
trap detener_todo EXIT INT TERM HUP  # HUP: cerrar la ventana de Terminal

# macOS: evita que el Mac se duerma mientras la app está abierta (el motor sigue avisando).
# -i: sin reposo por inactividad · -s: sin reposo del sistema con corriente · -w: termina solo al cerrar este script.
# La pantalla sí puede apagarse. Al cerrar la tapa de un portátil macOS duerme igualmente (salvo con pantalla externa).
if [ "$EVITAR_REPOSO" = "1" ] && command -v caffeinate >/dev/null 2>&1; then
  caffeinate -i -s -w $$ &
  CAFE_PID=$!
  echo "Reposo del Mac desactivado mientras la app esté abierta (caffeinate, pid $CAFE_PID)."
fi

if [ "$CON_MOTOR" = "1" ]; then
  mkdir -p "$DIR_MOTOR"
  "$PY" motor.py >> "$DIR_MOTOR/motor.log" 2>&1 &
  MOTOR_PID=$!
  echo "Motor en segundo plano iniciado (pid $MOTOR_PID). Registro: $DIR_MOTOR/motor.log"
fi

# Dirección de escucha de la API: siempre 127.0.0.1 en local. Solo el contenedor Docker usa 0.0.0.0
# (WARREN_API_HOST), y docker-compose publica el puerto únicamente en 127.0.0.1 del equipo anfitrión.
HOST_API="${WARREN_API_HOST:-127.0.0.1}"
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
  "$PY" -m uvicorn api.main:app --host "$HOST_API" "${ARGS_API[@]}" &
else
  "$PY" -m uvicorn api.main:app --host "$HOST_API" --port "$PUERTO" "${ARGS_API[@]+"${ARGS_API[@]}"}" &
fi
API_PID=$!

# Vigía: si este script desaparece sin poder limpiar (p. ej. se cierra Terminal de golpe o se mata con
# KILL), detiene la API y el motor para que no queden encendidos sin ventana.
(
  trap '' INT HUP
  while kill -0 $$ 2>/dev/null; do sleep 2; done
  for pid in $API_PID $MOTOR_PID; do
    kill "$pid" 2>/dev/null || true
  done
  sleep 10
  for pid in $API_PID $MOTOR_PID; do
    kill -9 "$pid" 2>/dev/null || true
  done
) >/dev/null 2>&1 &
VIGIA_PID=$!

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
