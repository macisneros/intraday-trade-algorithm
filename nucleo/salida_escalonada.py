"""Salida escalonada: cómo ir cerrando una operación por partes (pareja de `nucleo/entrada_escalonada.py`).

Regla fija y sencilla, sin Streamlit:

- Objetivo < +1.5R (o una sola acción sin fraccionadas) → **todo en el objetivo** (escalonar no compensa).
- Objetivo de +1.5R a < +3R → **2 partes**: la mitad en **+1R** (y el Stop pasa a **breakeven**) y el resto
  en el **objetivo**, protegido por el Stop dinámico.
- Objetivo ≥ +3R → **3 partes**: un tercio en **+1R** (Stop a breakeven), un tercio a **mitad de camino** entre
  +1R y el objetivo (Stop a +1R; +2R con objetivo +3R, +5.5R con +10R) y el resto en el **objetivo** con Stop
  dinámico.

Con «Salir por partes» apagado (💼 Gestión de Riesgo), todo en el objetivo. Cada posición guarda el modo con el que se
abrió (`salida_por_partes`, solo si es False): cambiar el ajuste no toca las que ya están abiertas.

El Stop inicial y el total de acciones no cambian. Se usa en la columna «Salida» del Cuadro, en «🪜 Cómo
entrar» del modo básico y en el aviso «🛡️ +1R» de las posiciones abiertas.
"""
from __future__ import annotations

import math
import re

from nucleo import pares

OBJETIVO_MIN_2_PARTES = 1.5
OBJETIVO_MIN_3_PARTES = 3.0
# Los precios van a centavos: un objetivo configurado de +3R puede quedar en +2.9R y sigue contando como +3R.
MARGEN_OBJETIVO_R = 0.15
REPARTO_SALIDA: dict[int, tuple[int, ...]] = {1: (100,), 2: (50, 50), 3: (34, 33, 33)}
# Un cierre parcial a mano cuenta como la parte de +1R / +2R desde este R; la parte se da por hecha con ese margen.
R_MIN_PASO_1 = 0.5
R_MIN_PASO_2 = 1.5
TOLERANCIA_PARTE = 0.10


def _num(valor) -> float | None:
    try:
        f = float(valor)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _repartir(total: float, pcts: tuple[int, ...], fraccionadas: bool, ticker: str = "") -> list[float]:
    if pares.clase(ticker) == pares.DIVISA:
        return [n * pares.MICRO for n in _repartir(total / pares.MICRO, pcts, False)]
    if pares.clase(ticker):
        return pares.repartir(total, pcts, ticker, resto=-1)
    if fraccionadas:
        partes = [round(total * p / 100.0, 4) for p in pcts]
        partes[-1] = round(total - sum(partes[:-1]), 4)
        return partes
    entero = int(round(total))
    partes = [int(math.floor(entero * p / 100.0)) for p in pcts]
    partes[-1] += entero - sum(partes)
    for i, p in enumerate(partes):  # Con 3 acciones en 3 partes, el 33 % se queda en 0: una en cada parte.
        if p == 0 and partes[-1] > 1:
            partes[i], partes[-1] = 1, partes[-1] - 1
    return [float(p) for p in partes]


def _fmt_acc(v: float, fraccionadas: bool) -> str:
    if fraccionadas:
        return f"{v:.2f}" if v >= 1.0 else f"{v:.4f}"
    return str(int(round(v)))


def _acc(v: float, fraccionadas: bool, ticker: str) -> str:
    return pares.acciones_texto(v, ticker, _fmt_acc(v, fraccionadas))


def _fmt_r(v: float) -> str:
    return f"+{v:g}R"


def r_segundo_paso(objetivo_r: float) -> float:
    """R de la segunda venta en una salida en 3 partes: a mitad de camino entre +1R y el objetivo.

    Se ajusta al cuarto de R más próximo si solo lo separa el redondeo a centavos (+1.98R → +2R)."""
    medio = (1.0 + float(objetivo_r)) / 2.0
    cuarto = round(medio * 4.0) / 4.0
    return cuarto if abs(cuarto - medio) <= 0.08 else round(medio, 2)


def numero_partes(objetivo_r: float, acciones: float, fraccionadas: bool, ticker: str = "") -> int:
    partes = 1
    if objetivo_r >= OBJETIVO_MIN_3_PARTES - MARGEN_OBJETIVO_R:
        partes = 3
    elif objetivo_r >= OBJETIVO_MIN_2_PARTES - MARGEN_OBJETIVO_R:
        partes = 2
    if not fraccionadas:
        partes = max(1, min(partes, int(round(pares.unidades(acciones, ticker)))))
    return partes


def sugerir_salida(
    *,
    direccion: str,
    precio: float,
    sl: float,
    acciones: float,
    tp: float | None = None,
    fraccionadas: bool = False,
    por_partes: bool = True,
    ticker: str = "",
) -> dict | None:
    """Plan de salida para una entrada en `precio` con Stop `sl` y objetivo `tp`; None si faltan datos.

    `por_partes`: el ajuste «Salir por partes»; apagado, todo en el objetivo."""
    if direccion not in ("COMPRA", "VENTA"):
        return None
    precio_v, sl_v, acc_v, tp_v = _num(precio), _num(sl), _num(acciones), _num(tp)
    if not precio_v or not sl_v or not acc_v or acc_v <= 0:
        return None
    fraccionadas = pares.con_fracciones(ticker, fraccionadas)
    r_v = abs(precio_v - sl_v)
    if r_v <= 1e-9:
        return None
    signo = 1.0 if direccion == "COMPRA" else -1.0
    objetivo_r = round(abs(tp_v - precio_v) / r_v, 2) if tp_v else 0.0
    if objetivo_r <= 0:
        objetivo_r = 1.0
        tp_v = precio_v + signo * r_v

    partes = numero_partes(objetivo_r, acc_v, fraccionadas, ticker) if por_partes else 1
    cantidades = _repartir(acc_v, REPARTO_SALIDA[partes], fraccionadas, ticker)

    def nivel(mult: float) -> float:
        return pares.redondear(precio_v + signo * mult * r_v, ticker)

    tramos: list[dict] = []
    if partes == 1:
        tramos.append({
            "parte": 1, "pct": 100, "acciones": cantidades[0], "r": objetivo_r, "precio": pares.redondear(tp_v, ticker),
            "cuando": f"Todo en el objetivo {_fmt_r(objetivo_r)}",
            "stop_despues": None, "stop_despues_texto": "",
        })
    else:
        pasos = [(1.0, pares.redondear(precio_v, ticker), "Stop a breakeven (tu precio de entrada)")]
        if partes == 3:
            pasos.append((r_segundo_paso(objetivo_r), nivel(1.0), "Stop a +1R"))
        for i, (mult, stop_nuevo, texto_stop) in enumerate(pasos):
            tramos.append({
                "parte": i + 1, "pct": REPARTO_SALIDA[partes][i], "acciones": cantidades[i], "r": mult,
                "precio": nivel(mult), "cuando": f"En {_fmt_r(mult)}",
                "stop_despues": stop_nuevo, "stop_despues_texto": texto_stop,
            })
        tramos.append({
            "parte": partes, "pct": REPARTO_SALIDA[partes][-1], "acciones": cantidades[-1], "r": objetivo_r,
            "precio": pares.redondear(tp_v, ticker), "cuando": f"El resto en el objetivo {_fmt_r(objetivo_r)}",
            "stop_despues": None,
            "stop_despues_texto": "o antes si salta el Stop dinámico (trailing) que vas subiendo",
        })

    if partes == 1:
        resumen = (
            f"Todo en el objetivo: {_acc(acc_v, fraccionadas, ticker)} en {pares.texto(tp_v, ticker)} ({_fmt_r(objetivo_r)})"
        )
    else:
        numeros = ("①", "②", "③")
        trozos = []
        for i, t in enumerate(tramos):
            base = f"{numeros[i]} {_acc(t['acciones'], fraccionadas, ticker)} en {pares.texto(t['precio'], ticker)} ({_fmt_r(t['r'])})"
            if t["stop_despues"] is not None:
                base += f" y sube el Stop a {pares.texto(t['stop_despues'], ticker)}" + (" (breakeven)" if i == 0 else " (+1R)")
            elif i == len(tramos) - 1:
                base += " o con Stop dinámico"
            trozos.append(base)
        resumen = f"{partes} partes: " + " · ".join(trozos)

    # R que se asegura si el precio llega a cada tramo y luego vuelve al Stop movido (peor caso tras +1R).
    asegurado_r = 0.0
    if partes >= 2:
        asegurado_r = round(tramos[0]["pct"] / 100.0 * 1.0, 2)
    return {
        "partes": partes,
        "objetivo_r": objetivo_r,
        "tramos": tramos,
        "resumen": resumen,
        "asegurado_r_tras_1r": asegurado_r,
        "por_partes": bool(por_partes),
    }


def parciales_de(posiciones: list | None, pos: dict) -> list[dict]:
    """Cierres parciales ya registrados de una posición abierta.

    Los guardados antes de conservar `posicion_origen_id` se reconocen por tener su mismo activo, dirección y hora
    exacta de entrada."""
    pid = str(pos.get("id") or "")

    def clave(p: dict) -> tuple:
        return tuple(str(p.get(k) or "").upper() for k in ("ticker", "direccion", "entrada_ts")) + (bool(p.get("ficticia")),)

    def es_suya(p: dict) -> bool:
        origen = str(p.get("posicion_origen_id") or "")
        return origen == pid if origen else bool(pos.get("entrada_ts")) and clave(p) == clave(pos)

    return [
        p
        for p in (posiciones or [])
        if isinstance(p, dict)
        and str(p.get("estado", "")).upper() == "CERRADA"
        and str(p.get("id") or "") != pid
        and es_suya(p)
    ]


def _paso_de(p: dict) -> int:
    """Paso de la salida al que corresponde un cierre parcial: 1 (+1R), 2 (segunda venta) o 0 (ajeno al plan).

    La segunda venta cuenta desde +1.5R aunque el plan la pusiera más lejos: si la adelantas, no se vuelve a pedir."""
    m = re.match(r"Salida escalonada: parte (\d)", str(p.get("nota") or ""))
    if m:  # Cerrada con el botón del aviso.
        return int(m.group(1))
    r = _num(p.get("r_realizado"))
    if r is None or r < R_MIN_PASO_1:
        return 0
    # El cierre guarda el Stop que tenía la posición: sin breakeven aún, es la primera parte aunque sea tarde.
    entrada, sl = _num(p.get("precio_entrada")), _num(p.get("sl"))
    tol = pares.tolerancia(entrada, p.get("ticker"))
    compra = str(p.get("direccion", "LONG")).upper() == "LONG"
    protegida = bool(p.get("en_breakeven")) or bool(
        entrada and sl and (sl >= entrada - tol if compra else sl <= entrada + tol)
    )
    return 2 if protegida and r >= R_MIN_PASO_2 else 1


def _cerradas_por_paso(parciales: list | None) -> tuple[float, float]:
    """Acciones ya cerradas en el paso de +1R y en el de la segunda venta.

    Lo cerrado a mano cuenta desde +0.5R (al llegar el aviso el precio puede haber cedido algo); con menos, no se
    toma como parte de la salida escalonada."""
    sumas = {1: 0.0, 2: 0.0}
    for p in parciales or []:
        cant, paso = _num(p.get("cantidad")), _paso_de(p)
        if cant and cant > 0 and paso in sumas:
            sumas[paso] += cant
    return sumas[1], sumas[2]


def estado_salida(pos: dict, parciales: list | None = None, fraccionadas: bool = False) -> dict | None:
    """Plan de salida de una posición ABIERTA con lo que ya se hizo; None si faltan datos.

    Mandan las acciones: el reparto se calcula sobre las abiertas más las ya cerradas en cada paso, así que cerrar
    una parte no hace que se vuelva a pedir. Cada tramo lleva `estado`: "hecha" (ya cerraste esa parte),
    "omitida" (subiste el Stop sin cerrar nada) o "pendiente" (`acciones` = lo que falta), más `cerradas` y
    `stop_hecho`."""
    compra = str(pos.get("direccion", "LONG")).upper() == "LONG"
    entrada, cant, sl = _num(pos.get("precio_entrada")), _num(pos.get("cantidad")), _num(pos.get("sl"))
    sl_ini = _num(pos.get("sl_inicial")) or sl
    if not entrada or not cant or cant <= 0 or not sl_ini:
        return None
    # Al promediar, el precio medio puede quedar al otro lado del Stop inicial: ya no hay 1R que medir.
    if (sl_ini >= entrada) if compra else (sl_ini <= entrada):
        return None
    en_1r, en_2r = _cerradas_por_paso(parciales)
    tk = str(pos.get("ticker") or "")
    base = pares.redondear_cantidad(cant + en_1r + en_2r, tk)
    fracc = pares.con_fracciones(tk, fraccionadas or not float(cant).is_integer() or not float(base).is_integer())
    plan = sugerir_salida(
        direccion="COMPRA" if compra else "VENTA",
        precio=entrada,
        sl=sl_ini,
        acciones=base,
        tp=pos.get("tp"),
        fraccionadas=fracc,
        por_partes=pos.get("salida_por_partes") is not False,
        ticker=tk,
    )
    if not plan:
        return None

    tol = pares.tolerancia(entrada, tk)

    def stop_en(nivel: float) -> bool:
        return sl is not None and (sl >= nivel - tol if compra else sl <= nivel + tol)

    def redondear(v: float) -> float:
        v = max(v, 0.0)
        if pares.clase(tk):
            return pares.caben(v, tk, True)
        return round(v, 4) if fracc else float(int(v + 1e-6))

    resto = cant
    tramos: list[dict] = []
    for i, t in enumerate(plan["tramos"]):
        if i == len(plan["tramos"]) - 1:
            tramos.append({**t, "acciones": pares.redondear_cantidad(resto, tk), "cerradas": 0.0, "estado": "pendiente", "stop_hecho": False})
            break
        if i == 0:
            cerradas, objetivo = en_1r, float(t["acciones"])
            stop_hecho = bool(pos.get("en_breakeven")) or stop_en(float(entrada))
        else:
            p2, p3 = REPARTO_SALIDA[3][1:]
            cerradas, objetivo = en_2r, (resto + en_2r) * p2 / (p2 + p3)
            stop_hecho = stop_en(float(t["stop_despues"]))
        falta = 0.0
        if cerradas > 0 and cerradas >= objetivo * (1.0 - TOLERANCIA_PARTE):
            estado = "hecha"
        elif stop_hecho:
            estado = "hecha" if cerradas > 0 else "omitida"
        else:
            falta = redondear(objetivo - cerradas)
            if falta >= resto:
                falta = 0.0
            estado = "pendiente"
        resto -= falta
        tramos.append({**t, "acciones": falta, "cerradas": pares.redondear_cantidad(cerradas, tk), "estado": estado, "stop_hecho": stop_hecho})
    return {
        "partes": plan["partes"],
        "objetivo_r": plan["objetivo_r"],
        "tramos": tramos,
        "fraccionadas": fracc,
        "sin_objetivo": not _num(pos.get("tp")),
        "por_partes": plan["por_partes"],
    }


def _accion_cerrar(tramo: dict, fraccionadas: bool, ticker: str) -> str:
    """«vende N acc. y sube» / «ya cerraste esa parte: sube», según lo que falte por cerrar del tramo."""
    if tramo["estado"] == "hecha":
        return "ya cerraste esta parte; ahora sube"
    if tramo["acciones"] <= 0:
        return "sube"
    n = _acc(tramo["acciones"], fraccionadas, ticker)
    if tramo["cerradas"] > 0:
        return f"ya cerraste {_acc(tramo['cerradas'], fraccionadas, ticker)} de esta parte; vende {n.removesuffix(' acc.')} más y sube"
    return f"vende {n} y sube"


def aviso_1r(pos: dict, fraccionadas: bool = False, parciales: list | None = None) -> dict | None:
    """«🛡️ +1R»: acciones por cerrar (0 si ya cerraste esa parte) y texto, para subir el Stop a breakeven."""
    est = estado_salida(pos, parciales, fraccionadas)
    if not est:
        return None
    if est["partes"] == 1:
        if est["sin_objetivo"]:
            texto = "No has puesto objetivo: sube el Stop a breakeven."
        elif not est["por_partes"]:
            texto = f"Sube el Stop a breakeven ({pares.texto(pos.get('precio_entrada'), pos.get('ticker'))}) y déjala entera hasta el objetivo."
        else:
            texto = "Salida escalonada: con este objetivo conviene dejarla entera; sube el Stop a breakeven."
        return {"acciones_vender": 0.0, "partes": 1, "texto": texto}
    t1 = est["tramos"][0]
    accion = _accion_cerrar(t1, est["fraccionadas"], pos.get("ticker"))
    if t1["estado"] == "pendiente" and t1["acciones"] > 0 and not t1["cerradas"]:
        accion = accion.replace(" y sube", f" ({t1['pct']}%) y sube")
    return {
        "acciones_vender": t1["acciones"] if t1["estado"] == "pendiente" else 0.0,
        "partes": est["partes"],
        "texto": f"Salida escalonada: {accion} el Stop a breakeven ({pares.texto(pos.get('precio_entrada'), pos.get('ticker'))}).",
    }


def texto_aviso_1r(pos: dict, fraccionadas: bool = False, parciales: list | None = None) -> str:
    """Instrucción para el aviso «🛡️ +1R» de una posición abierta según su salida escalonada."""
    a = aviso_1r(pos, fraccionadas, parciales)
    return a["texto"] if a else ""


def aviso_2r(
    pos: dict, ev: dict | None = None, fraccionadas: bool = False, parciales: list | None = None
) -> dict | None:
    """Segunda venta de una salida en 3 partes: el Stop ya está en breakeven y el precio llegó a su nivel
    (`r_segundo_paso`: +2R con objetivo +3R) → vender la segunda parte (si no la cerraste ya) y subir el Stop a +1R.
    `r` es ese nivel. None si no toca (o ya está hecho)."""
    ev = ev or {}
    compra = str(pos.get("direccion", "LONG")).upper() == "LONG"
    precio = _num(ev.get("precio_actual"))
    if not precio or ev.get("sl_tocado") or ev.get("tp_tocado"):
        return None
    est = estado_salida(pos, parciales, fraccionadas)
    if not est or est["partes"] < 3:
        return None
    t1, t2 = est["tramos"][0], est["tramos"][1]
    if max(_num(ev.get("r_actual")) or 0.0, _num(ev.get("mfe_r")) or 0.0) < float(t2["r"]):
        return None
    # Primer paso hecho (Stop en breakeven o mejor) y el segundo no (Stop aún por debajo de +1R).
    if not t1["stop_hecho"] or t2["stop_hecho"]:
        return None
    nivel_1r = float(t2["stop_despues"])
    # Si el precio volvió por debajo de +1R no se puede poner el Stop ahí.
    if (precio <= nivel_1r) if compra else (precio >= nivel_1r):
        return None
    return {
        "acciones_vender": t2["acciones"] if t2["estado"] == "pendiente" else 0.0,
        "nuevo_sl": nivel_1r,
        "r": float(t2["r"]),
        "nivel_texto": _fmt_r(float(t2["r"])),
        "texto": f"Salida escalonada: {_accion_cerrar(t2, est['fraccionadas'], pos.get('ticker'))} el Stop a +1R ({pares.texto(nivel_1r, pos.get('ticker'))}).",
    }


AYUDA_SALIDA = (
    "Cómo **salir por partes** de la operación (con las **Acciones** sugeridas y el Stop inicial):\n"
    f"- **Objetivo menor de +{OBJETIVO_MIN_2_PARTES:g}R** → todo en el objetivo (escalonar no compensa).\n"
    f"- **De +{OBJETIVO_MIN_2_PARTES:g}R a menos de +{OBJETIVO_MIN_3_PARTES:g}R** → 2 partes: la mitad en **+1R** "
    "y subes el Stop a **breakeven**; el resto en el objetivo o con Stop dinámico.\n"
    f"- **+{OBJETIVO_MIN_3_PARTES:g}R o más** → 3 partes: un tercio en +1R (Stop a breakeven), un tercio a mitad de "
    "camino entre +1R y el objetivo (Stop a +1R) y el resto en el objetivo. La segunda venta sale en +2R con "
    "objetivo +3R, o en +5.5R con +10R.\n\n"
    "Así, al llegar a +1R la operación ya **no puede acabar en pérdida**. A cambio, si el precio llega directo al "
    "objetivo ganas algo menos que saliendo de golpe. "
    "Con «Salir por partes» apagado en 💼 Gestión de Riesgo, siempre es todo en el objetivo. "
    "Es una regla orientativa, no una recomendación personalizada."
)
