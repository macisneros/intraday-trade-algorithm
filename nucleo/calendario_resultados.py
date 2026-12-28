"""📅 Próximas presentaciones de resultados (earnings) de los activos del Radar, sin Streamlit.

Las fechas salen de yfinance (`Ticker.get_calendar()["Earnings Date"]`), una consulta por activo. Para no
frenar nada se descargan en un hilo en segundo plano y se guardan una vez al día (hora NY) en
`<carpeta del motor>/resultados_empresas.json`; mientras tanto se devuelve lo que haya en caché.
Yahoo a veces no trae la fecha (ETFs, activos pequeños): entonces simplemente no hay aviso.
"""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from escritura_atomica import escribir_texto_atomico
from nucleo import motor_estado, pares, sesion_bolsa

_TZ_NY = "America/New_York"
_NOMBRE_ARCHIVO = "resultados_empresas.json"
_HILOS = 4
# Tras un fallo de red no se vuelve a intentar antes de este tiempo.
_ESPERA_REINTENTO_S = 30 * 60

_LOCK = threading.Lock()
_memoria: dict = {}
_en_curso = False
_ultimo_intento = 0.0
# Solo la app real (API servida por uvicorn o Streamlit) descarga; las pruebas nunca salen a la red.
_descarga_habilitada = False


def habilitar_descarga(activa: bool = True) -> None:
    global _descarga_habilitada
    _descarga_habilitada = bool(activa)


def ruta_archivo() -> Path:
    return motor_estado.carpeta_motor() / _NOMBRE_ARCHIVO


def _hoy_ny() -> date:
    return pd.Timestamp.now(tz=_TZ_NY).date()


def _leer_disco() -> dict:
    try:
        datos = json.loads(ruta_archivo().read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except Exception:
        return {}


def _estado_actual(hoy: date) -> dict:
    """{"fecha_ny": hoy, "fechas": {TICKER: "YYYY-MM-DD" | ""}} del día; vacío si es de otro día."""
    global _memoria
    with _LOCK:
        if _memoria.get("fecha_ny") != hoy.isoformat():
            disco = _leer_disco()
            _memoria = disco if disco.get("fecha_ny") == hoy.isoformat() else {"fecha_ny": hoy.isoformat(), "fechas": {}}
        return {"fecha_ny": _memoria["fecha_ny"], "fechas": dict(_memoria.get("fechas") or {})}


def _fecha_proxima(ticker: str, hoy: date) -> str:
    """Próxima fecha de resultados ≥ hoy, o "" si Yahoo no la trae. Lanza la excepción si falla la red."""
    import yfinance as yf

    cal = yf.Ticker(ticker).get_calendar() or {}
    fechas = cal.get("Earnings Date") if isinstance(cal, dict) else None
    if not isinstance(fechas, (list, tuple)):
        fechas = [fechas] if fechas else []
    futuras = []
    for f in fechas:
        try:
            d = pd.Timestamp(f).date()
        except Exception:
            continue
        if d >= hoy:
            futuras.append(d)
    return min(futuras).isoformat() if futuras else ""


def _descargar(tickers: list[str], hoy: date) -> None:
    global _en_curso, _ultimo_intento
    nuevas: dict[str, str] = {}
    hubo_fallo = False

    def _una(tk: str):
        try:
            return tk, _fecha_proxima(tk, hoy)
        except Exception:
            return tk, None

    try:
        with ThreadPoolExecutor(max_workers=_HILOS) as pool:
            for tk, fecha in pool.map(_una, tickers):
                if fecha is None:
                    hubo_fallo = True
                else:
                    nuevas[tk] = fecha
        if nuevas:
            global _memoria
            with _LOCK:
                if _memoria.get("fecha_ny") != hoy.isoformat():
                    _memoria = {"fecha_ny": hoy.isoformat(), "fechas": {}}
                _memoria.setdefault("fechas", {}).update(nuevas)
                copia = {"fecha_ny": _memoria["fecha_ny"], "fechas": dict(_memoria["fechas"])}
            try:
                ruta = ruta_archivo()
                ruta.parent.mkdir(parents=True, exist_ok=True)
                escribir_texto_atomico(str(ruta), json.dumps(copia, ensure_ascii=False, sort_keys=True))
            except Exception:
                pass
    finally:
        with _LOCK:
            _en_curso = False
            if not hubo_fallo:
                _ultimo_intento = 0.0


def _programar(faltan: list[str], hoy: date) -> None:
    global _en_curso, _ultimo_intento
    if not _descarga_habilitada:
        return
    with _LOCK:
        if _en_curso or (time.time() - _ultimo_intento) < _ESPERA_REINTENTO_S and _ultimo_intento > 0:
            return
        _en_curso = True
        _ultimo_intento = time.time()
    threading.Thread(target=_descargar, args=(faltan, hoy), name="calendario-resultados", daemon=True).start()


def _siguiente_habil(d: date) -> date:
    sig = d + timedelta(days=1)
    while sig.weekday() >= 5 or sesion_bolsa.festivo(sig):
        sig += timedelta(days=1)
    return sig


_DIAS = ("el lunes", "el martes", "el miércoles", "el jueves", "el viernes", "el sábado", "el domingo")


def proximos_resultados(tickers, *, descargar: bool = True, hoy: date | None = None) -> dict[str, dict]:
    """Activos que presentan resultados hoy o el próximo día hábil:
    {TICKER: {"fecha": "YYYY-MM-DD", "cuando": "hoy" | "mañana" | "el lunes", "texto": "📅 Resultados hoy"}}.

    No espera a la red: devuelve lo que haya en caché y, si faltan activos de hoy, los descarga en segundo plano.
    """
    hoy_d = hoy or _hoy_ny()
    lista = sorted({str(t).strip().upper() for t in (tickers or []) if str(t).strip()})
    if not lista:
        return {}
    estado = _estado_actual(hoy_d)
    fechas = estado["fechas"]
    faltan = [t for t in lista if t not in fechas and not pares.clase(t)]
    if faltan and descargar:
        _programar(faltan, hoy_d)
    siguiente = _siguiente_habil(hoy_d)
    salida: dict[str, dict] = {}
    for tk in lista:
        f = fechas.get(tk) or ""
        if not f:
            continue
        try:
            d = date.fromisoformat(f)
        except ValueError:
            continue
        if d == hoy_d:
            cuando = "hoy"
        elif d == siguiente:
            cuando = "mañana" if (siguiente - hoy_d).days == 1 else _DIAS[siguiente.weekday()]
        else:
            continue
        salida[tk] = {"fecha": f, "cuando": cuando, "texto": f"📅 Resultados {cuando}"}
    return salida


def fechas_proximas(tickers, *, hoy: date | None = None) -> dict[str, date]:
    """{TICKER: fecha de sus próximos resultados} de los que se conocen (hoy o después). Como `proximos_resultados`, no
    espera a la red: los que falten se piden en segundo plano."""
    hoy_d = hoy or _hoy_ny()
    lista = sorted({str(t).strip().upper() for t in (tickers or []) if str(t).strip()})
    if not lista:
        return {}
    fechas = _estado_actual(hoy_d)["fechas"]
    faltan = [t for t in lista if t not in fechas and not pares.clase(t)]
    if faltan:
        _programar(faltan, hoy_d)
    salida: dict[str, date] = {}
    for tk in lista:
        try:
            d = date.fromisoformat(fechas.get(tk) or "")
        except ValueError:
            continue
        if d >= hoy_d:
            salida[tk] = d
    return salida


def resultados_cercanos(tickers, *, dias: int = 7, hoy: date | None = None) -> dict[str, str]:
    """Activos que presentan resultados en los próximos `dias`: {TICKER: "Presenta resultados el viernes 2/01"}.

    Como `proximos_resultados`, no espera a la red."""
    hoy_d = hoy or _hoy_ny()
    lista = sorted({str(t).strip().upper() for t in (tickers or []) if str(t).strip()})
    if not lista:
        return {}
    fechas = _estado_actual(hoy_d)["fechas"]
    faltan = [t for t in lista if t not in fechas and not pares.clase(t)]
    if faltan:
        _programar(faltan, hoy_d)
    salida: dict[str, str] = {}
    for tk in lista:
        try:
            d = date.fromisoformat(fechas.get(tk) or "")
        except ValueError:
            continue
        quedan = (d - hoy_d).days
        if 0 <= quedan <= dias:
            cuando = {0: "hoy", 1: "mañana"}.get(quedan) or f"{_DIAS[d.weekday()]} {d.day}/{d.month:02d}"
            salida[tk] = f"Presenta resultados {cuando}"
    return salida


AYUDA_RESULTADOS = (
    "Si el activo presenta resultados trimestrales (earnings) **hoy** o el **próximo día hábil**, según el "
    "calendario de Yahoo Finance:\n"
    "- Ese día el precio puede dar saltos bruscos (gaps) que ignoran el análisis técnico y saltan el Stop.\n"
    "- La entrada sugerida lo cuenta como motivo de cautela.\n"
    "- **-**: sin resultados cerca o Yahoo no trae la fecha. Se actualiza una vez al día; no se muestra en Modo Replay."
)
