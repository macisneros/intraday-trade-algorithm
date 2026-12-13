#!/usr/bin/env bash
# Inicia Warren Strategy: el motor en segundo plano (motor.py) y la interfaz (Streamlit).
# Al cerrar la interfaz (Ctrl+C) o detener el contenedor (docker stop) se detienen ambos.
#
#   ./iniciar.sh                     → motor + interfaz
#   ./iniciar.sh --sin-motor         → solo la interfaz (como antes)
#   ./iniciar.sh --server.port=8502  → los demás argumentos se pasan a Streamlit
set -uo pipefail
cd "$(dirname "$0")"

PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"

CON_MOTOR=1
ARGS_UI=()
for arg in "$@"; do
  if [ "$arg" = "--sin-motor" ]; then
    CON_MOTOR=0
  else
    ARGS_UI+=("$arg")
  fi
done

MOTOR_PID=""
UI_PID=""
detener_todo() {
  trap - EXIT INT TERM HUP
  if [ -n "$UI_PID" ] && kill -0 "$UI_PID" 2>/dev/null; then
    kill "$UI_PID" 2>/dev/null || true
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
  DIR_MOTOR="${TRADING_MOTOR_DIR:-.motor}"
  mkdir -p "$DIR_MOTOR"
  "$PY" motor.py >> "$DIR_MOTOR/motor.log" 2>&1 &
  MOTOR_PID=$!
  echo "Motor en segundo plano iniciado (pid $MOTOR_PID). Registro: $DIR_MOTOR/motor.log"
fi

# La interfaz corre en segundo plano y el script la espera: así Ctrl+C o `docker stop`
# llegan al instante y se detienen los dos procesos.
"$PY" -m streamlit run ui/app.py "${ARGS_UI[@]+"${ARGS_UI[@]}"}" &
UI_PID=$!
wait "$UI_PID"
