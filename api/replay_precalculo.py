"""Recorte compartido y precálculo en segundo plano de las velas vecinas del ⏪ Modo Replay (API).

Equivalente a `ui/replay_prefetch.py` de Streamlit:

- **Recorte compartido:** al avanzar una vela, Radar, Gráfico, Volumen, Portafolio, Posiciones y la
  barra de estado piden a la vez los datos recortados al mismo instante. Antes cada una recortaba
  por su cuenta (≈3 s cada una, compitiendo por el procesador); ahora el primero lo calcula y los
  demás esperan y reciben una copia.
- **Precálculo de vecinas:** tras cada paso del Replay, un único hilo prepara las velas siguientes
  (y la anterior): recorta los datos y evalúa el Cuadro con los mismos ajustes, para que al pulsar
  ⏭️/→ el resultado ya esté hecho. Cada paso REEMPLAZA la cola, y el hilo solo trabaja cuando no hay
  peticiones de la interfaz en curso, para no quitarle procesador a lo que el usuario espera.

Si algo falla, cada endpoint calcula como siempre. Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Any

import pandas as pd

_COND = threading.Condition()
# clave -> (datos_raw: se guarda para que los id() de la firma sigan siendo válidos, recorte)
_RECORTES: "OrderedDict[tuple, tuple[dict, dict]]" = OrderedDict()
_EN_CURSO: dict[tuple, threading.Event] = {}
# Vela actual + 6 siguientes + 1 anterior y algo de margen (cada recorte ocupa unas decenas de MB).
_MAX_RECORTES = 10

_ESTADO: dict[str, Any] = {
    "activas": 0,  # peticiones HTTP en curso
    "ultima": 0.0,  # monotonic de la última petición terminada
    "cola": [],  # instantes pendientes del trabajo vigente
    "trabajo": None,  # dict con marco, ficticias y datos del trabajo vigente
    "generacion": 0,  # cambia con cada paso: el trabajo viejo se abandona
    "hilo": None,
}
# Tras la última petición, esperar esto antes de calcular (las pestañas piden justo después del paso).
_REPOSO_SEG = 0.3
_ESPERA_MAX_SEG = 60.0
# Primero las siguientes (lo habitual es avanzar), luego la anterior y después más adelante: así al
# avanzar seguido la vela casi siempre está lista. Cada paso reemplaza la cola y las ya hechas se saltan.
_VECINAS = (1, 2, 3, -1, 4, 5, 6)


# ---------------------------------------------------------------- peticiones en curso (middleware)
def peticion_inicio() -> None:
    with _COND:
        _ESTADO["activas"] += 1


def peticion_fin() -> None:
    with _COND:
        _ESTADO["activas"] = max(0, _ESTADO["activas"] - 1)
        _ESTADO["ultima"] = time.monotonic()
        _COND.notify_all()


class ContadorPeticiones:
    """Middleware ASGI: cuenta las peticiones HTTP en curso para que el precálculo no compita con ellas."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        peticion_inicio()
        try:
            await self.app(scope, receive, send)
        finally:
            peticion_fin()


# ---------------------------------------------------------------- recorte compartido
def _firma_datos(datos_raw: dict) -> tuple:
    partes = []
    for tk, info in datos_raw.items():
        if not isinstance(info, dict):
            continue
        for m, df in info.items():
            partes.append((str(tk), str(m), id(df), len(df) if isinstance(df, pd.DataFrame) else -1))
    partes.sort()
    return tuple(partes)


def _copiar(recorte: dict) -> dict:
    # Con copy-on-write (siempre activo desde pandas 3) una copia superficial ya se comporta como una
    # copia propia: si quien llama modifica su tabla, pandas la duplica entonces y el recorte guardado
    # queda intacto. Así no se duplican ~300 tablas en cada petición del paso de Replay.
    profunda = not _COPY_ON_WRITE
    return {
        tk: (
            {m: (df.copy(deep=profunda) if isinstance(df, pd.DataFrame) else df) for m, df in info.items()}
            if isinstance(info, dict)
            else info
        )
        for tk, info in recorte.items()
    }


def _copy_on_write_activo() -> bool:
    try:
        if int(str(pd.__version__).split(".")[0]) >= 3:
            return True
        return bool(pd.options.mode.copy_on_write is True)
    except Exception:
        return False


_COPY_ON_WRITE = _copy_on_write_activo()


def _ajustes_eval(marco: str, ts_iso: str, ficticias: bool | None):
    """(params_m, estado_ui, firma) con que el Radar evaluará este instante, para adelantarlo."""
    if ficticias is None:
        return None
    try:
        from api.rutas.radar import ajustes_evaluacion_replay

        aj = ajustes_evaluacion_replay(str(marco), str(ts_iso), bool(ficticias))
        return None if aj is None else (aj[2], aj[3], aj[4])
    except Exception:
        return None


def recorte(datos_raw: dict, ts_iso: str, marco: str, ficticias: bool | None = None) -> dict:
    """Datos de `datos_raw` recortados a `ts_iso` sin fuga futura (una copia propia para quien llama)."""
    from replay_engine import recortar_datos_mtf_en_instante

    clave = (_firma_datos(datos_raw), str(ts_iso), str(marco))
    while True:
        with _COND:
            guardado = _RECORTES.get(clave)
            if guardado is not None:
                _RECORTES.move_to_end(clave)
            ev = _EN_CURSO.get(clave) if guardado is None else None
            mio = guardado is None and ev is None
            if mio:
                ev = threading.Event()
                _EN_CURSO[clave] = ev
        if guardado is not None:
            return _copiar(guardado[1])
        if not mio:
            # Otra petición (o el precálculo) ya lo está recortando: esperar y reutilizarlo.
            ev.wait(_ESPERA_MAX_SEG)
            continue
        try:
            from api import replay_paralelo

            # Repartido entre varios núcleos si se puede; si no, en este proceso como siempre.
            res = replay_paralelo.recortar(
                datos_raw,
                replay_paralelo.clave_datos(clave[0]),
                str(ts_iso),
                str(marco),
                eval_ajustes=_ajustes_eval(marco, ts_iso, ficticias),
            )
            if not res:
                res = recortar_datos_mtf_en_instante(datos_raw, ts_iso, marco_activo=marco)
            with _COND:
                _RECORTES[clave] = (datos_raw, res)
                while len(_RECORTES) > _MAX_RECORTES:
                    _RECORTES.popitem(last=False)
            return _copiar(res)
        finally:
            with _COND:
                _EN_CURSO.pop(clave, None)
            ev.set()


def tiene_recorte(datos_raw: dict, ts_iso: str, marco: str) -> bool:
    """Indica si este instante ya se recortó por aquí (y por tanto también en los procesos auxiliares)."""
    clave = (_firma_datos(datos_raw), str(ts_iso), str(marco))
    with _COND:
        return clave in _RECORTES


# ---------------------------------------------------------------- precálculo de vecinas
def reiniciar() -> None:
    """Vacía la cola y los recortes guardados (al salir de Replay y en pruebas)."""
    with _COND:
        _ESTADO["generacion"] += 1
        _ESTADO["cola"] = []
        _ESTADO["trabajo"] = None
        _RECORTES.clear()
        _COND.notify_all()
    from api import replay_paralelo

    replay_paralelo.cerrar()


def programar(datos_raw: dict, tickers, marco_tab: str, marco_paso: str, ts_actual: str, ficticias: bool) -> None:
    """Tras un paso del Replay: precalcular las velas vecinas de `ts_actual` (reemplaza lo pendiente)."""
    try:
        from replay_engine import buscar_indice_instante, obtener_instantes_disponibles

        inst_paso = obtener_instantes_disponibles(datos_raw, marco=marco_paso, tickers=tickers)
        if not inst_paso:
            return
        inst_tab = (
            inst_paso
            if marco_tab == marco_paso
            else obtener_instantes_disponibles(datos_raw, marco=marco_tab, tickers=tickers)
        )
        if not inst_tab:
            return
        i = buscar_indice_instante(inst_paso, ts_actual)
        actual = inst_tab[buscar_indice_instante(inst_tab, ts_actual)].isoformat()
        cola: list[str] = []
        for d in _VECINAS:
            j = i + d
            if 0 <= j < len(inst_paso):
                iso = inst_tab[buscar_indice_instante(inst_tab, inst_paso[j].isoformat())].isoformat()
                if iso != actual and iso not in cola:
                    cola.append(iso)
    except Exception:
        return
    with _COND:
        _ESTADO["generacion"] += 1
        _ESTADO["cola"] = cola
        _ESTADO["trabajo"] = {"datos_raw": datos_raw, "marco": marco_tab, "ficticias": bool(ficticias)}
        hilo = _ESTADO["hilo"]
        if hilo is None or not hilo.is_alive():
            hilo = threading.Thread(target=_trabajador, daemon=True, name="replay-precalculo-api")
            _ESTADO["hilo"] = hilo
            hilo.start()
        _COND.notify_all()


def _esperar_reposo(generacion: int) -> bool:
    """Espera a que no haya peticiones en curso. False si llegó otro paso (trabajo obsoleto)."""
    with _COND:
        while True:
            if _ESTADO["generacion"] != generacion:
                return False
            libre = _ESTADO["activas"] == 0 and time.monotonic() - _ESTADO["ultima"] >= _REPOSO_SEG
            if libre:
                return True
            _COND.wait(0.2)


def _trabajador() -> None:
    while True:
        with _COND:
            while not _ESTADO["cola"]:
                _COND.wait(1.0)
            generacion = _ESTADO["generacion"]
            ts_iso = _ESTADO["cola"].pop(0)
            trabajo = _ESTADO["trabajo"]
        if not trabajo or not _esperar_reposo(generacion):
            continue
        try:
            datos = recorte(trabajo["datos_raw"], ts_iso, trabajo["marco"], ficticias=trabajo["ficticias"])
            # La evaluación ya se lanzó en los procesos auxiliares junto al recorte: recogerla sin esperar más.
            with _COND:
                obsoleto = _ESTADO["generacion"] != generacion
            if not datos or obsoleto:
                continue
            from api.rutas.radar import precalentar_evaluacion_replay

            precalentar_evaluacion_replay(trabajo["marco"], ts_iso, datos, trabajo["ficticias"])
        except Exception:
            pass  # sin precálculo: el endpoint calculará como siempre
