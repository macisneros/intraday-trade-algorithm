"""
Comunicación entre la interfaz (Streamlit) y el motor en segundo plano (motor.py).

- La interfaz guarda una «foto» de su configuración vigente (parámetros, ajustes del evaluador,
  tema ntfy, activos permitidos…). El motor la usa para evaluar exactamente igual que la interfaz.
- El motor escribe un «latido» periódico. Mientras el latido esté fresco, la interfaz le cede la
  grabación en vivo y las notificaciones ntfy de señales (así no se duplican).

Este módulo NO importa streamlit.
"""
from __future__ import annotations

import copy
import json
import os
import pickle
import threading
import time
from pathlib import Path

from escritura_atomica import escribir_bytes_atomico
from nucleo import canales_avisos

_MOTOR_ESTADO_REV = 2

# Si el latido tiene más de esto, se considera que el motor está detenido.
SEGUNDOS_LATIDO_VIGENTE = 90.0

_RAIZ = Path(__file__).resolve().parent.parent


def carpeta_motor() -> Path:
    env = os.environ.get("TRADING_MOTOR_DIR", "").strip()
    carpeta = Path(env) if env else _RAIZ / ".motor"
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def carpeta_comun() -> Path:
    """Lo que no es de una cuenta (`nucleo/cuentas.py`): datos de mercado y la clave de la IA. Con una sola, la del motor."""
    env = os.environ.get("TRADING_COMUN_DIR", "").strip()
    if not env:
        return carpeta_motor()
    carpeta = Path(env)
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def ruta_latido() -> Path:
    return carpeta_motor() / "latido.json"


def ruta_foto_config() -> Path:
    return carpeta_motor() / "config_interfaz.pkl"


def ruta_historial_ntfy_motor() -> Path:
    """Historial ntfy propio del motor (separado del de la interfaz, que lo usa el navegador)."""
    return carpeta_motor() / ".ntfy_historial_motor.json"


def ruta_historial_ntfy_pares() -> Path:
    """Como `ruta_historial_ntfy_motor`, de las señales de criptos y divisas, que se avisan a todas horas."""
    ruta = ruta_historial_ntfy_motor()
    propia = ruta.with_name(f"{ruta.stem}_pares{ruta.suffix}")
    if not propia.exists() and ruta.exists():
        # La primera vez parte de lo que ya se había avisado de ellos junto con las acciones, para no repetirlo.
        for parte in ("_avisos", "_movimientos", ""):
            previa = ruta.with_name(f"{ruta.stem}{parte}{ruta.suffix}")
            if previa.exists():
                try:
                    escribir_bytes_atomico(propia.with_name(f"{propia.stem}{parte}{ruta.suffix}"), previa.read_bytes())
                except OSError:
                    pass
    return propia


def ruta_historial_posiciones_movil() -> Path:
    """Avisos de posiciones ya enviados a la app móvil. Lo comparten el motor y la interfaz (envía uno u otro,
    nunca los dos): así, al encender o apagar el motor no se repiten."""
    ruta = carpeta_motor() / ".ntfy_posiciones_movil.json"
    if not ruta.exists():
        # La primera vez parte de lo que la interfaz ya había avisado, para no reenviarlo.
        previo = Path(os.environ.get("TRADING_NTFY_DIR", "").strip() or _RAIZ) / ".ntfy_posiciones_historial.json"
        try:
            escribir_bytes_atomico(ruta, previo.read_bytes() if previo.exists() else b"{}")
        except OSError:
            pass
    return ruta


def _escribir_atomico(ruta: Path, datos: bytes) -> None:
    # Temporal único por escritura (no solo por proceso: la app escribe desde varios hilos) y solo
    # legible por el usuario (la foto de configuración lleva el tema de ntfy).
    escribir_bytes_atomico(ruta, datos, permisos=0o600)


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


_CICLO_NO_SANO = {
    "error": "su último ciclo falló",
    "sin_config": "no tiene la configuración de la interfaz",
    "sin_datos": "no consiguió descargar velas",
}


def salud_motor(ahora: float | None = None) -> dict:
    """{"activo", "sano", "motivo"}: `activo` si el latido está vigente; `sano` si además su último ciclo
    funcionó y no lleva colgado más de 2 velas (el latido lo escribe otro hilo: puede seguir llegando
    aunque los ciclos fallen o se queden colgados en una descarga)."""
    ahora = time.time() if ahora is None else float(ahora)
    if not motor_activo(ahora):
        return {"activo": False, "sano": False, "motivo": ""}
    lat = leer_latido() or {}
    try:
        import config

        intervalo = float(getattr(config, "SYNC_INTERVALO_SEG", 300))
    except Exception:
        intervalo = 300.0
    limite_seg = 2 * intervalo + 120.0
    ultimo = lat.get("ultimo_ciclo") if isinstance(lat.get("ultimo_ciclo"), dict) else None
    try:
        if ultimo is None:
            # Recién arrancado: se le da margen hasta su primer ciclo.
            if ahora - float(lat.get("inicio", ahora)) > limite_seg:
                return {"activo": True, "sano": False, "motivo": "no ha completado ningún ciclo"}
            return {"activo": True, "sano": True, "motivo": ""}
        estado = str(ultimo.get("estado", ""))
        if estado in _CICLO_NO_SANO:
            detalle = str(ultimo.get("detalle", "") or "").strip()
            motivo = _CICLO_NO_SANO[estado] + (f" ({detalle[:120]})" if detalle else "")
            return {"activo": True, "sano": False, "motivo": motivo}
        if ahora - float(ultimo.get("ts", ahora)) > limite_seg:
            return {"activo": True, "sano": False, "motivo": "su ciclo lleva varios minutos sin terminar"}
    except (TypeError, ValueError):
        pass
    return {"activo": True, "sano": True, "motivo": ""}


def motor_sano(ahora: float | None = None) -> bool:
    return bool(salud_motor(ahora).get("sano"))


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


_FOTO_CACHE_LOCK = threading.Lock()
_FOTO_CACHE: dict[str, object] = {"clave": None, "foto": None}


def leer_foto_config() -> dict | None:
    ruta = ruta_foto_config()
    try:
        st = os.stat(ruta)
    except OSError:
        return None
    clave = (str(ruta), st.st_ino, st.st_mtime_ns, st.st_size)
    with _FOTO_CACHE_LOCK:
        if _FOTO_CACHE["clave"] == clave and isinstance(_FOTO_CACHE["foto"], dict):
            return copy.deepcopy(_FOTO_CACHE["foto"])
    try:
        foto = pickle.loads(ruta.read_bytes())
        if isinstance(foto, dict):
            if isinstance(foto.get("params"), dict):
                canales_avisos.emparejar(foto["params"])
            with _FOTO_CACHE_LOCK:
                _FOTO_CACHE["clave"] = clave
                _FOTO_CACHE["foto"] = copy.deepcopy(foto)
            return foto
        return None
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


# --- Ajustes cambiados desde fuera de Streamlit (API / app React) ---------------------------------
# La API escribe aquí un id nuevo cada vez que guarda ajustes. Cada sesión de Streamlit recuerda el
# último id que vio: si cambia, recarga sus ajustes del archivo en vez de volver a guardar los suyos
# (que ya no están al día) y pisar el cambio.


def ruta_config_externa() -> Path:
    return carpeta_motor() / "config_externa.json"


def marcar_config_externa(origen: str = "api") -> str:
    """Anuncia que los ajustes guardados cambiaron fuera de Streamlit. Devuelve el id nuevo."""
    import uuid

    id_nuevo = uuid.uuid4().hex
    datos = {"id": id_nuevo, "ts": time.time(), "origen": str(origen)}
    _escribir_atomico(ruta_config_externa(), json.dumps(datos).encode("utf-8"))
    return id_nuevo


def leer_id_config_externa() -> str:
    """Id del último cambio externo de ajustes ("" si nunca hubo uno)."""
    try:
        datos = json.loads(ruta_config_externa().read_text(encoding="utf-8"))
        return str(datos.get("id") or "") if isinstance(datos, dict) else ""
    except Exception:
        return ""
