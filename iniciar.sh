#!/usr/bin/env bash
# Inicia Warren Strategy: el motor en segundo plano (motor.py) y la interfaz (Streamlit).
# Al cerrar la interfaz (Ctrl+C) también se detiene el motor.
#
#   ./iniciar.sh            → motor + interfaz
#   ./iniciar.sh --sin-motor → solo la interfaz (como antes)
set -euo pipefail
cd "$(dirname "$0")"

PY=".venv/bin/python"
[ -x "$PY" ] || PY="python3"

MOTOR_PID=""
detener_motor() {
  if [ -n "$MOTOR_PID" ] && kill -0 "$MOTOR_PID" 2>/dev/null; then
    echo "Deteniendo motor (pid $MOTOR_PID)…"
    kill "$MOTOR_PID" 2>/dev/null || true
    wait "$MOTOR_PID" 2>/dev/null || true
  fi
}
trap detener_motor EXIT INT TERM

if [ "${1:-}" != "--sin-motor" ]; then
  mkdir -p .motor
  "$PY" motor.py >> .motor/motor.log 2>&1 &
  MOTOR_PID=$!
  echo "Motor en segundo plano iniciado (pid $MOTOR_PID). Registro: .motor/motor.log"
fi

"$PY" -m streamlit run ui/app.py
