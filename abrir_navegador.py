"""Abre la app en el navegador; en macOS, si ya está abierta en una pestaña, usa esa en vez de abrir otra.

    python abrir_navegador.py http://127.0.0.1:8600                 → recarga la pestaña que haya y la trae al frente
    python abrir_navegador.py http://127.0.0.1:8600 --sin-recargar  → solo la trae al frente

Solo mira el navegador por defecto (Chrome, Edge, Brave o Safari). La primera vez macOS pide permiso para controlarlo;
sin permiso, sin pestaña o con otro navegador, se abre una nueva como siempre.
"""
from __future__ import annotations

from pathlib import Path
import plistlib
import shutil
import subprocess
import sys

# Lo que hay que esperar como mucho: la primera vez, a que se conteste a la pregunta del permiso.
_ESPERA_SEG = 60
_SAFARI = "com.apple.safari"
_CHROMIUM = ("com.google.chrome", "com.microsoft.edgemac", "com.brave.browser")

# Cada pestaña se recarga antes de mover su ventana: al cambiar el orden, `v` y `p` pasarían a ser otras.
_GUION = """
on run argv
  set recargar to item 1 of argv is "si"
  set bases to rest of argv
  if application id "{app}" is not running then return "no"
  tell application id "{app}"
    repeat with v in windows
      try
        set n to 0
        repeat with p in tabs of v
          set n to n + 1
          set u to (URL of p) as text
          repeat with b in bases
            set b to b as text
            if (u is b or u starts with (b & "/")) and not (u starts with (b & "/docs")) and not (u starts with (b & "/api")) then
              if recargar then {recargar}
              {elegir}
              try
                set {minimizada} of v to false
              end try
              set index of v to 1
              activate
              return "si"
            end if
          end repeat
        end repeat
      on error mensaje number codigo
        -- Sin permiso, o ventanas sin pestañas (las de ajustes): solo lo primero acaba aquí.
        if codigo is -1743 then error mensaje number codigo
      end try
    end repeat
  end tell
  return "no"
end run
"""


def guion(app: str) -> str | None:
    """AppleScript para ese navegador, o None si no se puede controlar (Firefox)."""
    if app.lower() == _SAFARI:
        return _GUION.format(app=app, recargar="set URL of p to u", elegir="set current tab of v to p", minimizada="miniaturized")
    if app.lower() in _CHROMIUM:
        return _GUION.format(app=app, recargar="reload p", elegir="set active tab index of v to n", minimizada="minimized")
    return None


def navegador_por_defecto(carpeta: Path | None = None) -> str:
    """Identificador del navegador que abre los enlaces. Safari si nunca se eligió otro."""
    ruta = (carpeta or Path.home()) / "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist"
    try:
        entradas = plistlib.loads(ruta.read_bytes()).get("LSHandlers") or []
    except (OSError, ValueError, plistlib.InvalidFileException):
        return _SAFARI
    for esquema in ("http", "https"):
        for e in entradas:
            if e.get("LSHandlerURLScheme") == esquema and e.get("LSHandlerRoleAll"):
                return str(e["LSHandlerRoleAll"])
    return _SAFARI


def reutilizar(url: str, recargar: bool = True) -> bool:
    """Trae al frente la pestaña que ya tenga la app. False si no hay ninguna o no se pudo."""
    texto = guion(navegador_por_defecto())
    if texto is None:
        return False
    bases = [url.rstrip("/"), url.rstrip("/").replace("127.0.0.1", "localhost")]
    try:
        r = subprocess.run(
            ["osascript", "-", "si" if recargar else "no", *bases], input=texto, capture_output=True, text=True, timeout=_ESPERA_SEG
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0 and r.stdout.strip() == "si"


def abrir(url: str, recargar: bool = True) -> None:
    if sys.platform == "darwin" and reutilizar(url, recargar):
        return
    orden = next((c for c in ("open", "xdg-open") if shutil.which(c)), None)
    if orden:
        subprocess.run([orden, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


if __name__ == "__main__":
    direcciones = [a for a in sys.argv[1:] if not a.startswith("--")]
    abrir(direcciones[0] if direcciones else "http://127.0.0.1:8600", "--sin-recargar" not in sys.argv)
