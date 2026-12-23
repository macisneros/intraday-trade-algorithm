"""📏 Barrido de la vela en curso: el de las tablas del Radar (`GET /api/barrido/{marco}`) y las piezas que comparte con el
de 4️⃣ Gráfico, para que los dos den los mismos precios y probabilidades.

Cada activo se prueba alrededor de su precio, en un rango que deja fuera más o menos el 1 % de los cierres posibles.
Primero a saltos y, donde cambia la señal, afinando casi al centavo: unas 12 evaluaciones en vez de 25. El trabajo se
reparte en procesos auxiliares (como `replay_paralelo`), que se cierran solos si no se usan.

Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

import math
import threading
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import datetime
from types import SimpleNamespace

import pandas as pd

from api import replay_paralelo
from api.esquemas import BarridoActivo, TramoBarrido
from nucleo import prob_cierre, vela_fantasma as vf

# Pasos a cada lado del precio y cuántos se saltan en la primera pasada.
PASOS_POR_LADO = 12
SALTO = 4
# El precio donde cambia la señal se busca hasta esta parte del paso: ahí cada centavo mueve la probabilidad.
AFINAR = 16
# Con pocos activos no compensa abrir procesos.
_MIN_ACTIVOS = 4
_CERRAR_TRAS_S = 600.0
_POOL: dict = {"ejecutor": None, "reloj": None}
_LOCK = threading.Lock()
# Lo que necesita la evaluación: el resto (paquete completo, velas de los demás) no viaja a los procesos.
_CAMPOS = ("tk", "marco", "inicio", "fin", "ahora", "extendido", "datos_tk", "hoy", "real", "habitual", "params_m", "estado_ui", "referencia")


def clase(veredicto: str) -> str:
    """La señal, con todos los «ESPERAR (motivo)» como uno solo."""
    return "ESPERAR" if veredicto.startswith("ESPERAR") else veredicto


def precios_de(centro: float, mitad: float) -> tuple[list[float], float]:
    """(precios de prueba, del más bajo al más alto y con el actual en el centro; paso entre ellos, en centavos)."""
    paso = max(1, math.ceil(mitad / PASOS_POR_LADO * 100 - 1e-6)) / 100
    lados = range(-PASOS_POR_LADO, PASOS_POR_LADO + 1)
    return sorted({p for p in (round(round(centro, 2) + k * paso, 2) for k in lados) if p > 0}), paso


def base(ctx: SimpleNamespace, desde, atr: float | None, muestras: dict | None = None) -> SimpleNamespace:
    """Precio actual, recorrido posible y precios automáticos del activo. `muestras`: caché entre activos."""
    muestras = {} if muestras is None else muestras
    if ctx.marco in vf.MARCOS_DIAS:
        rec, atr = _recorrido_dias(ctx, atr, muestras)
        return _precios_auto(ctx, rec, atr)
    # La muestra es de todos los activos: se prepara una vez por vela y no una por activo.
    if ctx.inicio not in muestras:
        muestras[ctx.inicio] = prob_cierre.preparar(ctx.datos_mtf, antes_de=ctx.inicio)
    if (desde, ctx.fin) not in muestras:
        muestras[(desde, ctx.fin)] = prob_cierre.recorrido(muestras[ctx.inicio], desde, ctx.fin)
    return _precios_auto(ctx, muestras[(desde, ctx.fin)], atr)


def _recorrido_dias(ctx: SimpleNamespace, atr_5m: float | None, muestras: dict) -> tuple[tuple | None, float | None]:
    """(recorrido posible, ATR diario) de una vela de 1D o 1W: lo que queda de hoy más las sesiones que falten."""
    hoy = pd.Timestamp(ctx.ahora).tz_convert(vf.TZ_NY).normalize() if ctx.ahora is not None else ctx.inicio
    diarias = ctx.datos_tk.get("1D")
    diarias = diarias[diarias.index < hoy] if isinstance(diarias, pd.DataFrame) and "ATR" in diarias.columns else None
    atr = float(diarias["ATR"].iloc[-1]) if diarias is not None and len(diarias) else 0.0
    if not atr > 0:
        return None, None
    cierra_hoy, n = vf.por_delante(ctx.marco, ctx.inicio, ctx.ahora)
    rec_hoy = dias = None
    if cierra_hoy is not None:
        if (hoy, "hoy") not in muestras:
            muestras[(hoy, "hoy")] = prob_cierre.recorrido(
                prob_cierre.preparar(ctx.datos_mtf, antes_de=hoy), pd.Timestamp(ctx.ahora).tz_convert(vf.TZ_NY), cierra_hoy
            )
        rec_hoy = muestras[(hoy, "hoy")]
        if rec_hoy is None or not atr_5m:
            return None, atr
    if n:
        if (hoy, n) not in muestras:
            # En Replay se cuenta desde el cierre anterior: en 1W, el de la otra semana; en 1D, el de cualquier día.
            desde_otra = False if ctx.ahora is not None else (True if ctx.marco == "1W" else None)
            muestras[(hoy, n)] = prob_cierre.movimientos_dias(prob_cierre.preparar_dias(ctx.datos_mtf, hoy), n, desde_otra)
        dias = muestras[(hoy, n)]
        if dias is None:
            return None, atr
    if rec_hoy is None and dias is None:
        return None, atr
    return prob_cierre.sumar(rec_hoy, (atr_5m or 0.0) / atr, dias), atr


def _precios_auto(ctx: SimpleNamespace, rec: tuple | None, atr: float | None) -> SimpleNamespace:
    precio = float(ctx.real["close"])
    mitad = prob_cierre.alcance(rec, atr) or 2 * (atr or precio * 0.002)
    precios, paso = precios_de(precio, min(mitad, precio * 0.4))
    return SimpleNamespace(rec=rec, atr=atr, precio=precio, precios=precios, paso=paso)


def fila_en(ctx: SimpleNamespace, precio: float) -> dict | None:
    """El activo evaluado con la vela en curso cerrando en ese precio."""
    _, velas = vf.velas_con_cierre(ctx, precio)
    return vf.evaluar(ctx.params_m, ctx.estado_ui, ctx.referencia, ctx.tk, velas)


def frontera(ctx: SimpleNamespace, abajo: float, arriba: float, senal_abajo: str) -> tuple[float, float]:
    """Entre dos precios con señal distinta: (último con la de abajo, primero con otra), casi al centavo."""
    margen = max(0.01, (arriba - abajo) / AFINAR)
    while arriba - abajo > margen + 1e-6:
        medio = round((abajo + arriba) / 2, 2)
        if medio <= abajo or medio >= arriba:
            break
        fila = fila_en(ctx, medio)
        if fila is None:
            break
        if clase(str(fila.get("Veredicto") or "")) == senal_abajo:
            abajo = medio
        else:
            arriba = medio
    return abajo, arriba


def senales(ctx: SimpleNamespace, precios: list[float]) -> tuple[list[str], dict[int, tuple[float, float]]] | None:
    """(señal en cada precio, evaluando solo los necesarios; fronteras). None si el activo no se puede evaluar."""
    vistas: dict[int, str] = {}

    def _ver(i: int) -> str | None:
        if i not in vistas:
            fila = fila_en(ctx, precios[i])
            if fila is None:
                return None
            vistas[i] = clase(str(fila.get("Veredicto") or ""))
        return vistas[i]

    ult = len(precios) - 1
    puestos = sorted({*range(0, ult + 1, SALTO), ult})
    if any(_ver(i) is None for i in puestos):
        return None
    pares = list(zip(puestos, puestos[1:]))
    while pares:
        a, b = pares.pop()
        if b - a > 1 and vistas[a] != vistas[b]:
            medio = (a + b) // 2
            if _ver(medio) is None:
                return None
            pares += [(a, medio), (medio, b)]
    salida: list[str] = []
    for i in range(ult + 1):
        salida.append(vistas.get(i) or salida[-1])
    return salida, fronteras(ctx, precios, salida)


def fronteras(ctx: SimpleNamespace, precios: list[float], senal: list[str]) -> dict[int, tuple[float, float]]:
    """Por posición, la frontera entre ese precio y el siguiente cuando cambia la señal."""
    return {i: frontera(ctx, precios[i], precios[i + 1], senal[i]) for i in range(len(precios) - 1) if senal[i] != senal[i + 1]}


def tramos(b: SimpleNamespace, precios: list[float], veredictos: list[str], cortes: dict[int, tuple[float, float]],
           confluencias: list[float | None] | None = None) -> tuple[list[TramoBarrido], float | None]:
    """(precios seguidos con el mismo veredicto y su probabilidad, probabilidad de cerrar fuera del rango)."""
    salida: list[TramoBarrido] = []
    borde = precios[0] - 0.005
    ini = 0
    desde = precios[0]
    for i in range(len(precios)):
        ultimo = i == len(precios) - 1
        if not ultimo and veredictos[i + 1] == veredictos[i]:
            continue
        hasta, siguiente = (precios[i], 0.0) if ultimo else cortes.get(i, (precios[i], precios[i + 1]))
        fin = precios[i] + 0.005 if ultimo else (hasta + siguiente) / 2
        confs = [c for c in (confluencias or [])[ini : i + 1] if c is not None]
        salida.append(TramoBarrido(
            veredicto=veredictos[i], desde=desde, hasta=hasta, prob=prob_cierre.entre(b.rec, borde, fin, b.precio, b.atr),
            conf_min=min(confs) if confs else None, conf_max=max(confs) if confs else None,
        ))
        borde, desde, ini = fin, siguiente, i + 1
    dentro = prob_cierre.entre(b.rec, precios[0] - 0.005, precios[-1] + 0.005, b.precio, b.atr)
    return salida, None if dentro is None else max(0.0, 1.0 - dentro)


def _procesos() -> ProcessPoolExecutor:
    with _LOCK:
        if _POOL["reloj"] is not None:
            _POOL["reloj"].cancel()
            _POOL["reloj"] = None
        if _POOL["ejecutor"] is None:
            _POOL["ejecutor"] = ProcessPoolExecutor(max_workers=replay_paralelo._num_procesos(), initializer=replay_paralelo._w_inicio)
        return _POOL["ejecutor"]


def cerrar() -> None:
    with _LOCK:
        ej, _POOL["ejecutor"] = _POOL["ejecutor"], None
        if _POOL["reloj"] is not None:
            _POOL["reloj"].cancel()
            _POOL["reloj"] = None
    if ej is not None:
        ej.shutdown(wait=False, cancel_futures=True)


def _cerrar_luego() -> None:
    with _LOCK:
        reloj = threading.Timer(_CERRAR_TRAS_S, cerrar)
        reloj.daemon = True
        _POOL["reloj"] = reloj
        reloj.start()


def _repartir(trabajos: list[tuple[SimpleNamespace, list[float]]]) -> list:
    if len(trabajos) >= _MIN_ACTIVOS and replay_paralelo.habilitado():
        try:
            ej = _procesos()
            futs = [ej.submit(senales, SimpleNamespace(**{c: getattr(ctx, c) for c in _CAMPOS}), precios) for ctx, precios in trabajos]
            salida = [f.result(timeout=120) for f in futs]
            _cerrar_luego()
            return salida
        except Exception:
            cerrar()
    return [senales(ctx, precios) for ctx, precios in trabajos]


def barrer(comun: SimpleNamespace, tickers: list[str], preparar_activo, desde_ahora, atr_5m) -> list[BarridoActivo]:
    """Un `BarridoActivo` por ticker, en el mismo orden."""
    leidas: dict = {}
    if comun.ahora is not None and vf.inicio_vela(comun.ahora, comun.marco, comun.ahora, comun.extendido)[0] is not None:
        with ThreadPoolExecutor(max_workers=8) as hilos:
            leidas = dict(zip(tickers, hilos.map(lambda t: vf.leer_hoy(t, comun.extendido), tickers)))
        # La hora buena es la de después de leer: es la de los precios que se usan.
        comun = SimpleNamespace(**{**vars(comun), "ahora": datetime.now(vf.TZ_NY)})

    resultado: dict[str, BarridoActivo] = {}
    bases: list[tuple[SimpleNamespace, SimpleNamespace]] = []
    muestras: dict = {}
    for tk in tickers:
        ctx = preparar_activo(comun, tk, leidas.get(tk))
        if ctx.motivo:
            resultado[tk] = BarridoActivo(ticker=tk, disponible=False, motivo=ctx.motivo)
        else:
            bases.append((ctx, base(ctx, desde_ahora(ctx), atr_5m(ctx), muestras)))

    for (ctx, b), res in zip(bases, _repartir([(ctx, b.precios) for ctx, b in bases])):
        if res is None:
            resultado[ctx.tk] = BarridoActivo(ticker=ctx.tk, disponible=False, motivo=f"No hay velas suficientes de {ctx.tk} para evaluar el marco {ctx.marco}.")
            continue
        partes, fuera = tramos(b, b.precios, *res)
        resultado[ctx.tk] = BarridoActivo(
            ticker=ctx.tk,
            horario=vf.texto_horario(ctx.inicio, ctx.fin, ctx.marco),
            cierra_en=ctx.fin.timestamp(),
            en_vivo=ctx.viva is not None,
            precio_actual=b.precio,
            prob_fuera=fuera,
            tramos=partes,
        )
    return [resultado[t] for t in tickers]
