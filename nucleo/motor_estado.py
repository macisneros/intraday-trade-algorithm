"""
Comunicación entre la interfaz (Streamlit) y el motor en segundo plano (motor.py).

- La interfaz guarda una «foto» de su configuración vigente (parámetros, ajustes del evaluador,
  tema ntfy, activos permitidos…). El motor la usa para evaluar exactamente igual que la interfaz.
- El motor escribe un «latido» periódico. Mientras el latido esté fresco, la interfaz le cede la
  grabación en vivo y las notificaciones ntfy de señales (así no se duplican).

Este módulo NO importa streamlit.
"""
from __future__ import annotations

import json
import os
import pickle
import time
from pathlib import Path

_MOTOR_ESTADO_REV = 2

# Si el latido tiene más de esto, se considera que el motor está detenido.
SEGUNDOS_LATIDO_VIGENTE = 90.0

_RAIZ = Path(__file__).resolve().parent.parent


def carpeta_motor() -> Path:
    env = os.environ.get("TRADING_MOTOR_DIR", "").strip()
    carpeta = Path(env) if env else _RAIZ / ".motor"
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def ruta_latido() -> Path:
    return carpeta_motor() / "latido.json"


def ruta_foto_config() -> Path:
    return carpeta_motor() / "config_interfaz.pkl"


def ruta_historial_ntfy_motor() -> Path:
    """Historial ntfy propio del motor (separado del de la interfaz, que lo usa el navegador)."""
    return carpeta_motor() / ".ntfy_historial_motor.json"


def _escribir_atomico(ruta: Path, datos: bytes) -> None:
    tmp = ruta.with_name(ruta.name + f".tmp{os.getpid()}")
    tmp.write_bytes(datos)
    os.replace(tmp, ruta)


# ---------------------------------------------------------------- latido
def escribir_latido(**extra) -> None:
    info = {"pid": os.getpid(), "ts": time.time()}
    info.update(extra)
    try:
        _escribir_atomico(ruta_latido(), json.dumps(info, default=str).encode("utf-8"))
    except Exception:
        pass


def leer_latido() -> dict | None:
    try:
        data = json.loads(ruta_latido().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def borrar_latido() -> None:
    try:
        ruta_latido().unlink()
    except Exception:
        pass


def motor_activo(ahora: float | None = None) -> bool:
    """True si el motor escribió su latido hace poco (está corriendo)."""
    lat = leer_latido()
    if not lat:
        return False
    try:
        edad = (time.time() if ahora is None else float(ahora)) - float(lat.get("ts", 0))
    except (TypeError, ValueError):
        return False
    return 0 <= edad <= SEGUNDOS_LATIDO_VIGENTE


# ---------------------------------------------------------------- foto de configuración
def guardar_foto_config(foto: dict) -> bool:
    """Guarda la configuración vigente de la interfaz (solo si cambió). Devuelve True si escribió."""
    try:
        datos = pickle.dumps(foto, protocol=pickle.HIGHEST_PROTOCOL)
    except Exception:
        return False
    ruta = ruta_foto_config()
    try:
        if ruta.exists() and ruta.read_bytes() == datos:
            return False
        _escribir_atomico(ruta, datos)
        return True
    except Exception:
        return False


def leer_foto_config() -> dict | None:
    try:
        foto = pickle.loads(ruta_foto_config().read_bytes())
        return foto if isinstance(foto, dict) else None
    except Exception:
        return None


# ---------------------------------------------------------------- datos y tablero publicados por el motor
# El motor descarga una sola vez por vela y publica aquí las velas y el Cuadro ya evaluado;
# la interfaz los lee del disco (rápido) en lugar de volver a descargar de Yahoo.
def ruta_datos_vivo() -> Path:
    return carpeta_motor() / "datos_vivo.pkl"


def ruta_meta_datos_vivo() -> Path:
    return carpeta_motor() / "datos_vivo.json"


def publicar_datos_vivo(paquete: dict) -> bool:
    """`paquete` debe traer: id, slot, config, tickers, intra, diario, bloque_diario, descargado_en."""
    try:
        _escribir_atomico(ruta_datos_vivo(), pickle.dumps(paquete, protocol=pickle.HIGHEST_PROTOCOL))
        meta = {k: paquete.get(k) for k in ("id", "slot", "config", "tickers", "bloque_diario", "descargado_en")}
        meta["tickers"] = sorted(meta.get("tickers") or [])
        meta["config"] = list(meta.get("config") or [])
        _escribir_atomico(ruta_meta_datos_vivo(), json.dumps(meta, default=str).encode("utf-8"))
        return True
    except Exception:
        return False


def leer_meta_datos_vivo() -> dict | None:
    try:
        meta = json.loads(ruta_meta_datos_vivo().read_text(encoding="utf-8"))
        return meta if isinstance(meta, dict) else None
    except Exception:
        return None


def leer_datos_vivo(id_esperado: str) -> dict | None:
    try:
        paquete = pickle.loads(ruta_datos_vivo().read_bytes())
    except Exception:
        return None
    if not isinstance(paquete, dict) or paquete.get("id") != id_esperado:
        return None
    return paquete
