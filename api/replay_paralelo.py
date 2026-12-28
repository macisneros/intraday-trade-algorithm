"""Reparto del recorte y la evaluación del ⏪ Modo Replay entre varios núcleos del procesador.

Cada vela nueva del Replay exige recortar las velas de todos los activos a ese instante (recalculando
15m/1h/4h/1D/1W) y evaluar el Cuadro de todos ellos. Ese trabajo es independiente por activo, pero
con pandas en un solo proceso solo usa un núcleo. Aquí se reparte en `N` procesos auxiliares:

- Los activos se dividen siempre igual en `N` grupos; cada proceso recibe una sola vez las velas
  de su grupo (y SPY, que todos necesitan como referencia) y guarda sus recortes recientes.
- `recortar` pide a cada proceso su parte del recorte y las une.
- `evaluar` pide a cada proceso las filas del Cuadro de sus activos (reutilizando su recorte, sin
  volver a enviar datos) y devuelve las filas en el orden de la lista de activos, para que el Cuadro
  sea idéntico al calculado en un solo proceso.

Se usa el mismo código de recorte y evaluación que en un solo proceso. Si algo falla (o hay pocos
activos), quien llama calcula como siempre. Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

import copy
import hashlib
import os
import threading
from collections import OrderedDict
from concurrent.futures import ProcessPoolExecutor
from typing import Any

# Con pocos activos no compensa repartir (y así las pruebas con datos pequeños no abren procesos).
_MIN_ACTIVOS = 8
_MAX_RECORTES_PROCESO = 3


def _num_procesos() -> int:
    try:
        n = int(os.environ.get("TRADING_REPLAY_PROCESOS", "0") or 0)
    except ValueError:
        n = 0
    if n <= 0:
        # Hasta 6 procesos (dejando núcleos libres para la interfaz y el motor).
        n = min(6, max(2, (os.cpu_count() or 2) - 2))
    return n


def habilitado() -> bool:
    return os.environ.get("TRADING_REPLAY_PARALELO", "1") != "0" and _num_procesos() >= 2


# ---------------------------------------------------------------- lado del proceso principal
_LOCK = threading.Lock()
_POOL: dict[str, Any] = {"ejecutores": None, "enviado": None}
# Evaluaciones adelantadas (lanzadas junto al recorte): (clave, ts, marco, firma) -> futuros por proceso.
_PENDIENTES: "OrderedDict[tuple, list]" = OrderedDict()
_MAX_PENDIENTES = 6


def _ejecutores() -> list[ProcessPoolExecutor]:
    if _POOL["ejecutores"] is None:
        n = _num_procesos()
        # Un ejecutor de un solo proceso por grupo: cada grupo de activos va siempre al mismo proceso.
        _POOL["ejecutores"] = [ProcessPoolExecutor(max_workers=1, initializer=_w_inicio) for _ in range(n)]
        _POOL["enviado"] = [None] * n
    return _POOL["ejecutores"]


def cerrar() -> None:
    """Detiene los procesos auxiliares (al salir de Replay o si alguno falla)."""
    with _LOCK:
        ejecutores = _POOL["ejecutores"]
        _POOL["ejecutores"] = None
        _POOL["enviado"] = None
        _PENDIENTES.clear()
    for ej in ejecutores or []:
        try:
            ej.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass


def preparar() -> None:
    """Arranca los procesos en segundo plano (al entrar en Replay) para que el primer paso no espere."""
    if not habilitado() or _POOL["ejecutores"] is not None:
        return

    def _arrancar() -> None:
        try:
            with _LOCK:
                futs = [ej.submit(_w_listo) for ej in _ejecutores()]
            for f in futs:
                f.result(timeout=120)
        except Exception:
            cerrar()

    threading.Thread(target=_arrancar, daemon=True, name="replay-procesos").start()


def clave_datos(firma: tuple) -> str:
    return hashlib.sha1(repr(firma).encode("utf-8")).hexdigest()


def _grupos(datos_raw: dict, n: int) -> list[list[str]]:
    activos = sorted(str(t) for t in datos_raw.keys() if str(t) != "SPY")
    return [activos[i::n] for i in range(n)]


def _enviar_evaluacion(ejecutores, grupos, clave, ts_iso, marco_recorte, params, estado_ui) -> list:
    lista = [str(t) for t in (params.get("tickers") or [])]
    futs = []
    for i, ej in enumerate(ejecutores):
        propios = set(grupos[i])
        if i == 0:
            propios.add("SPY")
        sub = [t for t in lista if t in propios]
        futs.append(
            ej.submit(_w_evaluar, clave, str(ts_iso), str(marco_recorte), {**params, "tickers": sub}, copy.deepcopy(estado_ui))
        )
    return futs


def recortar(
    datos_raw: dict,
    clave: str,
    ts_iso: str,
    marco: str,
    eval_ajustes: tuple | None = None,
) -> dict | None:
    """Recorte de todos los activos a `ts_iso` repartido entre procesos (None: calcular como siempre).

    Con `eval_ajustes=(params, estado_ui, firma)` cada proceso empieza a evaluar su parte del Cuadro
    en cuanto termina de recortar, y `evaluar` recoge ese resultado adelantado.
    """
    if not habilitado() or len(datos_raw) < _MIN_ACTIVOS:
        return None
    try:
        with _LOCK:
            ejecutores = _ejecutores()
            grupos = _grupos(datos_raw, len(ejecutores))
            futs = []
            for i, ej in enumerate(ejecutores):
                parte = None
                if _POOL["enviado"][i] != clave:
                    parte = {t: datos_raw[t] for t in grupos[i]}
                    if "SPY" in datos_raw:
                        parte["SPY"] = datos_raw["SPY"]
                    _POOL["enviado"][i] = clave
                futs.append(ej.submit(_w_recortar, clave, parte, str(ts_iso), str(marco), i == 0))
            if eval_ajustes is not None:
                p_eval, eu_eval, firma = eval_ajustes
                _PENDIENTES[(clave, str(ts_iso), str(marco), firma)] = _enviar_evaluacion(
                    ejecutores, grupos, clave, ts_iso, marco, p_eval, eu_eval
                )
                while len(_PENDIENTES) > _MAX_PENDIENTES:
                    _PENDIENTES.popitem(last=False)
        # Mientras los procesos calculan: las velas de 5m son solo un corte de las originales y se
        # hacen aquí (así no viajan de vuelta, que es la mayor parte del volumen de datos).
        from nucleo import pares
        from replay_engine import recortar_5m_en_instante

        cortes_5m = {
            t: recortar_5m_en_instante(info.get("5m"), ts_iso, marco, pares.clase(t))
            for t, info in datos_raw.items()
            if isinstance(info, dict)
        }
        salida: dict = {}
        for f in futs:
            salida.update(f.result(timeout=120))
        # Mismo orden de activos y de marcos que el recorte en un solo proceso.
        resultado: dict = {}
        for t in datos_raw.keys():
            if t not in salida:
                continue
            c5 = cortes_5m.get(t)
            if c5 is None:
                return None
            resultado[t] = {"5m": c5, **salida[t]}
        return resultado
    except Exception:
        cerrar()
        return None


def evaluar(
    datos_raw: dict,
    clave: str,
    ts_iso: str,
    marco_recorte: str,
    params: dict,
    estado_ui: dict,
    firma: str | None = None,
) -> list[tuple[str, dict, dict]] | None:
    """Filas `(ticker, fila_ind, fila_est)` del Cuadro repartidas entre procesos, en el orden de `params["tickers"]`."""
    if not habilitado() or len(datos_raw) < _MIN_ACTIVOS:
        return None
    try:
        with _LOCK:
            ejecutores = _POOL["ejecutores"]
            enviado = _POOL["enviado"]
            # Solo si cada proceso ya tiene sus velas (las recibió al recortar este mismo paquete).
            if not ejecutores or any(e != clave for e in enviado):
                return None
            lista = [str(t) for t in (params.get("tickers") or [])]
            futs = _PENDIENTES.pop((clave, str(ts_iso), str(marco_recorte), firma), None) if firma else None
            if futs is None:
                grupos = _grupos(datos_raw, len(ejecutores))
                futs = _enviar_evaluacion(ejecutores, grupos, clave, ts_iso, marco_recorte, params, estado_ui)
        por_ticker: dict[str, tuple[str, dict, dict]] = {}
        for f in futs:
            for fila in f.result(timeout=120):
                por_ticker[fila[0]] = fila
        return [por_ticker[t] for t in lista if t in por_ticker]
    except Exception:
        cerrar()
        return None


# ---------------------------------------------------------------- lado de cada proceso auxiliar
_W: dict[str, Any] = {"clave": None, "datos": None, "recortes": OrderedDict()}


def _w_terminar_con_la_app() -> None:
    import multiprocessing

    principal = multiprocessing.parent_process()
    if principal is not None:
        principal.join()
        os._exit(0)


def _w_inicio() -> None:
    """Prioridad algo más baja: si el procesador está lleno, la interfaz (proceso principal) va primero.

    Además ignora Ctrl+C: al detener la app lo recibe todo el grupo de procesos, y el proceso
    principal ya se encarga de cerrar los auxiliares (así no se llena la terminal de trazas).

    Y si la app se cierra de golpe, este proceso termina con ella en vez de quedarse ocupando memoria.
    """
    threading.Thread(target=_w_terminar_con_la_app, daemon=True, name="vigia-app").start()
    try:
        import signal

        signal.signal(signal.SIGINT, signal.SIG_IGN)
    except Exception:
        pass
    try:
        if hasattr(os, "nice"):
            os.nice(5)
    except Exception:
        pass


def _w_listo() -> bool:
    import replay_engine  # noqa: F401  (precarga pandas y el motor de Replay)
    from nucleo import market_service  # noqa: F401

    return True


def _w_recorte(clave: str, ts_iso: str, marco: str) -> dict:
    from replay_engine import recortar_datos_mtf_en_instante

    if _W["clave"] != clave or _W["datos"] is None:
        raise RuntimeError("El proceso no tiene las velas de este paquete.")
    k = (ts_iso, marco)
    res = _W["recortes"].get(k)
    if res is None:
        res = recortar_datos_mtf_en_instante(_W["datos"], ts_iso, marco_activo=marco)
        _W["recortes"][k] = res
        while len(_W["recortes"]) > _MAX_RECORTES_PROCESO:
            _W["recortes"].popitem(last=False)
    else:
        _W["recortes"].move_to_end(k)
    return res


def _w_recortar(clave: str, parte: dict | None, ts_iso: str, marco: str, con_spy: bool) -> dict:
    if parte is not None:
        import replay_engine

        _W["clave"] = clave
        _W["datos"] = parte
        _W["recortes"].clear()
        # Este proceso ya guarda sus recortes recientes: la caché por activo del motor de Replay
        # solo duplicaría memoria (basta con la del instante actual).
        replay_engine._MAX_CACHE_RECORTES = len(parte) + 1
    res = _w_recorte(clave, ts_iso, marco)
    # Sin las velas de 5m: el proceso principal las corta por su cuenta (ver `recortar`).
    return {
        t: {m: df for m, df in v.items() if m != "5m"}
        for t, v in res.items()
        if (con_spy or t != "SPY") and isinstance(v, dict)
    }


def _w_evaluar(clave: str, ts_iso: str, marco_recorte: str, params: dict, estado_ui: dict) -> list:
    from nucleo.market_service import MarketDataService

    datos = _w_recorte(clave, ts_iso, marco_recorte)
    advisor = MarketDataService.construir_advisor(params, estado_ui)
    return advisor.filas_tableros(datos, params["tickers"], marco=params["marco"])
