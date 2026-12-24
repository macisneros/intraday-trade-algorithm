"""Reparto entre varios núcleos de lo que la API calcula en vivo activo por activo.

Son las dos partes lentas al cambiar un ajuste o abrir un marco: evaluar el Cuadro y sacar de las velas la
muestra de la Prob. Éxito. Cada proceso auxiliar recibe una sola vez las velas de su grupo de activos (y SPY,
que todos usan de referencia) y las reutiliza en todos los marcos hasta que hay velas nuevas.

Se usa el mismo código que en un solo proceso y el resultado sale en el mismo orden. Con pocos activos, con los
procesos aún arrancando o si algo falla devuelve None y quien llama calcula como siempre. Los procesos se
cierran solos tras un rato sin uso. El ⏪ Replay tiene su propio reparto (`replay_paralelo`).
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ProcessPoolExecutor

import pandas as pd

from api import replay_paralelo, turnos

# Más procesos apenas aceleran (el resto del cálculo no se reparte) y cada uno ocupa memoria.
_MAX_PROCESOS = 4
_MIN_ACTIVOS = 8
# Activos por proceso en cada tanda: entre tandas puede colarse una petición corta (las filas a la vista).
_POR_TANDA = 4
_CERRAR_TRAS_S = 600.0
_LOCK = threading.Lock()
# `datos` y `firma`: velas que ya tienen los procesos. Guardar `datos` evita que sus id() se reutilicen.
_VACIO = {"ejecutores": None, "listo": False, "datos": None, "firma": None, "envio": 0, "reloj": None}
_POOL: dict = dict(_VACIO)


class VelasCambiadas(Exception):
    """El proceso tiene las velas de otra descarga (llegaron entre dos tandas) o no recibió estas."""


def cerrar() -> None:
    """Detiene los procesos auxiliares."""
    with _LOCK:
        ejecutores, reloj = _POOL["ejecutores"], _POOL["reloj"]
        _POOL.update(_VACIO)
    if reloj is not None:
        reloj.cancel()
    for ej in ejecutores or []:
        ej.shutdown(wait=False, cancel_futures=True)


def _cerrar_luego() -> None:
    with _LOCK:
        if _POOL["reloj"] is not None:
            _POOL["reloj"].cancel()
        reloj = threading.Timer(_CERRAR_TRAS_S, cerrar)
        reloj.daemon = True
        _POOL["reloj"] = reloj
        reloj.start()


def _arrancar(ejecutores: list) -> None:
    try:
        for f in [ej.submit(_w_listo) for ej in ejecutores]:
            f.result(timeout=120)
        with _LOCK:
            if _POOL["ejecutores"] is ejecutores:
                _POOL["listo"] = True
        _cerrar_luego()
    except Exception:
        cerrar()


def _procesos_listos() -> bool:
    """True si ya se puede repartir. Si no hay procesos los arranca en segundo plano, sin esperarlos."""
    with _LOCK:
        if _POOL["ejecutores"] is not None:
            return _POOL["listo"]
        n = min(_MAX_PROCESOS, replay_paralelo._num_procesos())
        ejecutores = [ProcessPoolExecutor(max_workers=1, initializer=replay_paralelo._w_inicio) for _ in range(n)]
        _POOL["ejecutores"] = ejecutores
    threading.Thread(target=_arrancar, args=(ejecutores,), daemon=True, name="api-evaluacion-procesos").start()
    return False


def esperar_procesos(activos: int, maximo_s: float = 20.0) -> None:
    """Para lo que se calcula de fondo: espera a que los procesos arranquen, porque sin ellos no se puede ceder el turno."""
    fin = time.monotonic() + maximo_s
    while activos >= _MIN_ACTIVOS and replay_paralelo.habilitado() and not _procesos_listos() and time.monotonic() < fin:
        time.sleep(0.2)


def _repartir(datos_mtf: dict, activos: list[str], tarea, *args) -> dict | None:
    """{activo: resultado} de `tarea(activos_del_grupo, *args)` en cada proceso, o None."""
    if len(datos_mtf) < _MIN_ACTIVOS or not replay_paralelo.habilitado() or not _procesos_listos():
        return None
    from api.replay_precalculo import _firma_datos

    try:
        firma = _firma_datos(datos_mtf)
        with _LOCK:
            ejecutores = _POOL["ejecutores"]
            if not ejecutores:
                return None
            grupos = replay_paralelo._grupos(datos_mtf, len(ejecutores))
            if "SPY" in datos_mtf:
                grupos[0].append("SPY")
            if _POOL["firma"] != firma:
                _POOL["envio"] += 1
                for ej, grupo in zip(ejecutores, grupos):
                    ej.submit(_w_datos, _POOL["envio"], {t: datos_mtf[t] for t in {*grupo, "SPY"} if t in datos_mtf})
                _POOL["datos"], _POOL["firma"] = datos_mtf, firma
            pedidos = set(activos)
            envio = _POOL["envio"]
        partes = [[t for t in g if t in pedidos] for g in grupos]
        salida: dict = {}
        for i in range(0, max(map(len, partes)), _POR_TANDA):
            turnos.ceder_si_esperan()
            futs = [ej.submit(tarea, envio, p[i : i + _POR_TANDA], *args) for ej, p in zip(ejecutores, partes) if p[i:]]
            for f in futs:
                salida.update(f.result(timeout=120))
        _cerrar_luego()
        return salida
    except VelasCambiadas:
        if _POOL["envio"] == envio:  # no hay otras más nuevas: el envío falló
            cerrar()
        return None
    except Exception:
        cerrar()
        return None


def evaluar(advisor, datos_mtf: dict, tickers: list, marco: str) -> tuple[pd.DataFrame, pd.DataFrame] | None:
    """(cuadro_ind, cuadro_est), igual que `advisor.generar_tableros`, en el orden de `tickers`; o None."""
    por_activo = _repartir(datos_mtf, list(tickers or []), _w_evaluar, advisor, marco)
    if por_activo is None:
        return None
    filas = [por_activo[t] for t in tickers if t in por_activo]
    return advisor.tableros_desde_filas([f[1] for f in filas], [f[2] for f in filas])


def muestra_historica(advisor, datos_mtf: dict, **opciones) -> pd.DataFrame | None:
    """Igual que `CalibradorProbabilidad.generar_muestra_historica_desde_mtf`, o None."""
    por_activo = _repartir(datos_mtf, list(datos_mtf), _w_muestra, advisor, opciones)
    if por_activo is None:
        return None
    partes = [por_activo[t] for t in datos_mtf if t in por_activo]
    if not partes:
        return None
    # Se rehace la tabla con todas las filas juntas para que el tipo de cada columna sea el mismo.
    out = pd.DataFrame([f for filas, _, _ in partes for f in filas], columns=partes[0][1])
    out.attrs["errores"] = {k: v for _, _, errores in partes for k, v in errores.items()}
    return out


# ---------------------------------------------------------------- lado de cada proceso auxiliar
# `preparadas`: velas con sus indicadores ya calculados, que valen mientras no lleguen otras velas.
_W: dict = {"envio": None, "datos": None, "preparadas": {}}


def _w_listo() -> bool:
    from advisor import calibracion_probabilidad  # noqa: F401  (precarga pandas y el evaluador)
    from nucleo import market_service  # noqa: F401

    return True


def _w_datos(envio: int, datos: dict) -> None:
    _W.update(envio=envio, datos=datos, preparadas={})


def _w_velas(envio: int) -> dict:
    if _W["envio"] != envio:
        raise VelasCambiadas
    return _W["datos"]


def _w_evaluar(envio: int, activos: list[str], advisor, marco: str) -> dict:
    return {f[0]: f for f in advisor.filas_tableros(_w_velas(envio), activos, marco=marco)}


def _w_muestra(envio: int, activos: list[str], advisor, opciones: dict) -> dict:
    from advisor.calibracion_probabilidad import CalibradorProbabilidad

    datos, salida = _w_velas(envio), {}
    for t in activos:
        df = CalibradorProbabilidad.generar_muestra_historica_desde_mtf(
            advisor, datos, solo_activo=t, preparadas=_W["preparadas"], **opciones
        )
        salida[t] = (df.to_dict(orient="records"), list(df.columns), dict(df.attrs.get("errores") or {}))
    return salida
