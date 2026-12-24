#!/usr/bin/env bash
# Lanzador para macOS: doble clic en Finder abre Terminal y arranca Warren Strategy (motor + React/FastAPI).
# Si la app ya está corriendo en 8600, solo trae al frente su pestaña o abre una (no arranca una segunda copia).
# Para detenerla: Ctrl+C en la ventana de Terminal, o cerrar esa ventana.
cd "$(dirname "$0")" || exit 1

if lsof -nP -iTCP:8600 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Warren Strategy ya está corriendo: abriendo http://127.0.0.1:8600"
  PY=".venv/bin/python"
  [ -x "$PY" ] || PY="python3"
  "$PY" abrir_navegador.py "http://127.0.0.1:8600" --sin-recargar || open "http://127.0.0.1:8600"
  exit 0
fi

./iniciar.sh "$@"
codigo=$?
if [ "$codigo" -ne 0 ] && [ "$codigo" -ne 130 ]; then
  echo
  echo "La app terminó con error (código $codigo). Revisa el mensaje de arriba."
  read -r -p "Pulsa Enter para cerrar…" _
fi
