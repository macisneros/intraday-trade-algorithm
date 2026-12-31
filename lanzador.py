"""Arranca la app con la cuenta elegida y un motor por cada cuenta (lo usan `iniciar.sh` e `iniciar.bat`).

    python lanzador.py api [argumentos de uvicorn]   → la app; al cambiar de cuenta la vuelve a arrancar con los datos de la nueva
    python lanzador.py motor [argumentos de motor.py] → un motor por cuenta sin archivar, así que se vigilan todas a la vez

Cada proceso recibe la carpeta de su cuenta en las variables `TRADING_*` (`nucleo/cuentas.py`): con uno por cuenta, nada de lo que la
app guarda en memoria puede mezclar dos.
"""
from __future__ import annotations

import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

from nucleo import cuentas

_RAIZ = Path(__file__).resolve().parent
_detener = threading.Event()


def _entorno(ident: str) -> dict[str, str]:
    env = cuentas.entorno(ident)
    # Para saber desde otra cuenta si «Principal» tiene posiciones abiertas.
    env["WARREN_POSICIONES_PRINCIPAL"] = str(
        Path(os.environ.get("TRADING_POSITIONS_JSON", "").strip() or _RAIZ / "user_positions.json").resolve()
    )
    env["WARREN_LANZADOR"] = "1"
    return env


def _parar(procesos: list[subprocess.Popen], espera: float) -> None:
    """Pide a todos que terminen y, a los que no lo hagan a tiempo, los cierra."""
    for p in procesos:
        if p.poll() is None:
            p.terminate()
    limite = time.monotonic() + espera
    for p in procesos:
        try:
            p.wait(max(0.1, limite - time.monotonic()))
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def _elegida(previa: str) -> str:
    try:
        return cuentas.activa()
    except (cuentas.ErrorCuenta, OSError) as exc:
        if not previa:
            print(f"[AVISO] {exc} Se abre la cuenta principal.", flush=True)
        return previa or cuentas.PRINCIPAL


def api(args: list[str]) -> int:
    ident = _elegida("")
    while True:
        # Con una pestaña abierta la app no terminaría nunca de cerrarse: se le dan 3 segundos.
        proceso = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "api.main:app", "--timeout-graceful-shutdown", "3", *args], cwd=_RAIZ, env=_entorno(ident)
        )
        nueva = ident
        while proceso.poll() is None and nueva == ident and not _detener.wait(0.3):
            nueva = _elegida(ident)
        if proceso.poll() is not None and not _detener.is_set():
            return proceso.returncode
        _parar([proceso], 6)
        if _detener.is_set():
            return 0
        print("Cambio de cuenta: la app vuelve a arrancar con los datos de la nueva.", flush=True)
        ident = nueva


def _motor(ident: str, args: list[str]) -> subprocess.Popen:
    orden = [sys.executable, str(_RAIZ / "motor.py"), *args]
    env = _entorno(ident)
    if ident == cuentas.PRINCIPAL:
        return subprocess.Popen(orden, cwd=_RAIZ, env=env)
    registro = Path(env["TRADING_MOTOR_DIR"]) / "motor.log"
    registro.parent.mkdir(parents=True, exist_ok=True)
    with open(registro, "ab") as salida:
        return subprocess.Popen(orden, cwd=_RAIZ, env=env, stdout=salida, stderr=subprocess.STDOUT)


def motor(args: list[str]) -> int:
    hijos: dict[str, subprocess.Popen] = {}
    vivas = [cuentas.PRINCIPAL]
    while not _detener.is_set():
        try:
            vivas = cuentas.en_marcha()
        except (cuentas.ErrorCuenta, OSError):
            pass  # se sigue con las que había
        # Los de las cuentas que se acaban de archivar. Uno que termine solo no se repite, como siempre.
        _parar([hijos.pop(i) for i in list(hijos) if i not in vivas], 12)
        for ident in vivas:
            if ident not in hijos:
                hijos[ident] = _motor(ident, args)
        _detener.wait(1.0)
    _parar(list(hijos.values()), 12)
    return 0


def main() -> int:
    partes = {"api": api, "motor": motor}
    if len(sys.argv) < 2 or sys.argv[1] not in partes:
        print(__doc__)
        return 2
    for nombre in ("SIGINT", "SIGTERM", "SIGHUP"):
        if hasattr(signal, nombre):
            signal.signal(getattr(signal, nombre), lambda *_: _detener.set())
    return partes[sys.argv[1]](sys.argv[2:])


if __name__ == "__main__":
    sys.exit(main())
