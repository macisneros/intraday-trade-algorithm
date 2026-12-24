"""🏛️ Festivos y cierres tempranos de la bolsa de Nueva York, sin Streamlit.

Solo lee `<carpeta del motor>/calendario_macro.json` (lo descarga `nucleo/calendario_macro.py` de nyse.com). Sin
ese archivo, o con fechas que no trae, se supone un día normal: 09:30–16:00 de lunes a viernes.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time as dt_time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

NOMBRE_ARCHIVO = "calendario_macro.json"
CIERRE_NORMAL = dt_time(16, 0)

_cache: tuple = (None, {})


def ruta_archivo() -> Path:
    from nucleo import motor_estado

    return motor_estado.carpeta_motor() / NOMBRE_ARCHIVO


def leer_archivo() -> dict:
    """Contenido del calendario descargado ({} si no existe). Se relee solo cuando cambia el archivo."""
    global _cache
    try:
        ruta = ruta_archivo()
        st = ruta.stat()
        firma = (str(ruta), st.st_mtime_ns, st.st_size)
        if _cache[0] == firma:
            return _cache[1]
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        datos = datos if isinstance(datos, dict) else {}
        _cache = (firma, datos)
        return datos
    except Exception:
        return {}


def _iso(fecha) -> str:
    return (fecha.date() if isinstance(fecha, datetime) else fecha).isoformat()


def festivo(fecha: date | datetime) -> str:
    """Nombre del festivo si ese día la bolsa no abre; "" si abre (los fines de semana no son festivos)."""
    dias = leer_archivo().get("festivos")
    return str(dias.get(_iso(fecha)) or "") if isinstance(dias, dict) else ""


def hora_cierre(fecha: date | datetime) -> dt_time:
    """Hora NY a la que cierra la sesión regular ese día: 16:00, o antes en los cierres tempranos."""
    dias = leer_archivo().get("cierres")
    txt = str(dias.get(_iso(fecha)) or "") if isinstance(dias, dict) else ""
    try:
        h, m = txt.split(":")
        return dt_time(int(h), int(m))
    except ValueError:
        return CIERRE_NORMAL


def hora_cierre_extendido(fecha: date | datetime) -> dt_time:
    """Fin del horario extendido: cuatro horas después del cierre regular (20:00 un día normal)."""
    c = hora_cierre(fecha)
    return dt_time(min(c.hour + 4, 23), c.minute)


def dia_sin_cerrar(dia: date, leido_en: float) -> bool:
    """True si la vela diaria de ese día se descargó (`leido_en`, en segundos) antes de que cerrara la bolsa."""
    ny = datetime.fromtimestamp(leido_en, ZoneInfo("America/New_York"))
    return ny.date() < dia or (ny.date() == dia and ny.time() < hora_cierre(dia))


def minutos(t: dt_time) -> int:
    return t.hour * 60 + t.minute


def restar_minutos(t: dt_time, n: int) -> dt_time:
    return (datetime.combine(date(2000, 1, 1), t) - timedelta(minutes=n)).time()


def cerca_del_cierre(momento: datetime, margen_min: int = 15) -> bool:
    """True en los últimos `margen_min` minutos de la sesión regular de un día en que abre la bolsa."""
    if momento.weekday() >= 5 or festivo(momento):
        return False
    fin = minutos(hora_cierre(momento))
    return fin - margen_min <= momento.hour * 60 + momento.minute <= fin
