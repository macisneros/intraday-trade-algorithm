#!/usr/bin/env bash
# Lanzador para macOS: doble clic en Finder abre Terminal y arranca Warren Strategy (motor + interfaz).
# Si la app ya está corriendo, solo abre el navegador (no arranca una segunda copia).
# Para detenerla: Ctrl+C en la ventana de Terminal, o cerrar esa ventana.
cd "$(dirname "$0")" || exit 1

if lsof -nP -iTCP:8501 -sTCP:LISTEN >/dev/null 2>&1; then
  echo "Warren Strategy ya está corriendo: abriendo http://localhost:8501"
  open "http://localhost:8501"
  exit 0
fi

./iniciar.sh "$@"
codigo=$?
if [ "$codigo" -ne 0 ] && [ "$codigo" -ne 130 ]; then
  echo
  echo "La app terminó con error (código $codigo). Revisa el mensaje de arriba."
  read -r -p "Pulsa Enter para cerrar…" _
fi
