"""Salida escalonada: cómo ir cerrando una operación por partes (pareja de `nucleo/entrada_escalonada.py`).

Regla fija y sencilla, sin Streamlit:

- Objetivo < +1.5R (o una sola acción sin fraccionadas) → **todo en el objetivo** (escalonar no compensa).
- Objetivo de +1.5R a < +3R → **2 partes**: la mitad en **+1R** (y el Stop pasa a **breakeven**) y el resto
  en el **objetivo**, protegido por el Stop dinámico.
- Objetivo ≥ +3R → **3 partes**: un tercio en **+1R** (Stop a breakeven), un tercio en **+2R** (Stop a +1R)
  y el resto en el **objetivo** con Stop dinámico.

El Stop inicial y el total de acciones no cambian. Se usa en la columna «Salida» del Cuadro, en «🪜 Cómo
entrar» del modo básico y en el aviso «🛡️ +1R» de las posiciones abiertas.
"""
from __future__ import annotations

import math

OBJETIVO_MIN_2_PARTES = 1.5
OBJETIVO_MIN_3_PARTES = 3.0
REPARTO_SALIDA: dict[int, tuple[int, ...]] = {1: (100,), 2: (50, 50), 3: (34, 33, 33)}


def _num(valor) -> float | None:
    try:
        f = float(valor)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _repartir(total: float, pcts: tuple[int, ...], fraccionadas: bool) -> list[float]:
    if fraccionadas:
        partes = [round(total * p / 100.0, 4) for p in pcts]
        partes[-1] = round(total - sum(partes[:-1]), 4)
        return partes
    entero = int(round(total))
    partes = [int(math.floor(entero * p / 100.0)) for p in pcts]
    partes[-1] += entero - sum(partes)
    return [float(p) for p in partes]


def _fmt_acc(v: float, fraccionadas: bool) -> str:
    if fraccionadas:
        return f"{v:.2f}" if v >= 1.0 else f"{v:.4f}"
    return str(int(round(v)))


def _fmt_r(v: float) -> str:
    return f"+{v:g}R"


def numero_partes(objetivo_r: float, acciones: float, fraccionadas: bool) -> int:
    partes = 1
    if objetivo_r >= OBJETIVO_MIN_3_PARTES:
        partes = 3
    elif objetivo_r >= OBJETIVO_MIN_2_PARTES:
        partes = 2
    if not fraccionadas:
        partes = max(1, min(partes, int(round(acciones))))
    return partes


def sugerir_salida(
    *,
    direccion: str,
    precio: float,
    sl: float,
    acciones: float,
    tp: float | None = None,
    fraccionadas: bool = False,
) -> dict | None:
    """Plan de salida para una entrada en `precio` con Stop `sl` y objetivo `tp`; None si faltan datos."""
    if direccion not in ("COMPRA", "VENTA"):
        return None
    precio_v, sl_v, acc_v, tp_v = _num(precio), _num(sl), _num(acciones), _num(tp)
    if not precio_v or not sl_v or not acc_v or acc_v <= 0:
        return None
    r_v = abs(precio_v - sl_v)
    if r_v <= 1e-9:
        return None
    signo = 1.0 if direccion == "COMPRA" else -1.0
    objetivo_r = round(abs(tp_v - precio_v) / r_v, 2) if tp_v else 0.0
    if objetivo_r <= 0:
        objetivo_r = 1.0
        tp_v = precio_v + signo * r_v

    partes = numero_partes(objetivo_r, acc_v, fraccionadas)
    cantidades = _repartir(acc_v, REPARTO_SALIDA[partes], fraccionadas)

    def nivel(mult: float) -> float:
        return round(precio_v + signo * mult * r_v, 2)

    tramos: list[dict] = []
    if partes == 1:
        tramos.append({
            "parte": 1, "pct": 100, "acciones": cantidades[0], "r": objetivo_r, "precio": round(tp_v, 2),
            "cuando": f"Todo en el objetivo {_fmt_r(objetivo_r)}",
            "stop_despues": None, "stop_despues_texto": "",
        })
    else:
        pasos = [(1.0, round(precio_v, 2), "Stop a breakeven (tu precio de entrada)")]
        if partes == 3:
            pasos.append((2.0, nivel(1.0), "Stop a +1R"))
        for i, (mult, stop_nuevo, texto_stop) in enumerate(pasos):
            tramos.append({
                "parte": i + 1, "pct": REPARTO_SALIDA[partes][i], "acciones": cantidades[i], "r": mult,
                "precio": nivel(mult), "cuando": f"En {_fmt_r(mult)}",
                "stop_despues": stop_nuevo, "stop_despues_texto": texto_stop,
            })
        tramos.append({
            "parte": partes, "pct": REPARTO_SALIDA[partes][-1], "acciones": cantidades[-1], "r": objetivo_r,
            "precio": round(tp_v, 2), "cuando": f"El resto en el objetivo {_fmt_r(objetivo_r)}",
            "stop_despues": None,
            "stop_despues_texto": "o antes si salta el Stop dinámico (trailing) que vas subiendo",
        })

    if partes == 1:
        resumen = (
            f"Todo en el objetivo: {_fmt_acc(acc_v, fraccionadas)} acc. en ${tp_v:,.2f} ({_fmt_r(objetivo_r)})"
        )
    else:
        numeros = ("①", "②", "③")
        trozos = []
        for i, t in enumerate(tramos):
            base = f"{numeros[i]} {_fmt_acc(t['acciones'], fraccionadas)} acc. en ${t['precio']:,.2f} ({_fmt_r(t['r'])})"
            if t["stop_despues"] is not None:
                base += f" y sube el Stop a ${t['stop_despues']:,.2f}" + (" (breakeven)" if i == 0 else " (+1R)")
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
    }


def texto_aviso_1r(pos: dict, fraccionadas: bool = False) -> str:
    """Instrucción para el aviso «🛡️ +1R» de una posición abierta según su salida escalonada."""
    direccion = "COMPRA" if str(pos.get("direccion", "LONG")).upper() == "LONG" else "VENTA"
    plan = sugerir_salida(
        direccion=direccion,
        precio=pos.get("precio_entrada"),
        sl=pos.get("sl_inicial") or pos.get("sl"),
        acciones=pos.get("cantidad"),
        tp=pos.get("tp"),
        fraccionadas=fraccionadas or not float(pos.get("cantidad") or 0).is_integer(),
    )
    if not plan:
        return ""
    if plan["partes"] == 1:
        return "Salida escalonada: con este objetivo conviene dejarla entera; sube el Stop a breakeven."
    t1 = plan["tramos"][0]
    return (
        f"Salida escalonada: vende {_fmt_acc(t1['acciones'], fraccionadas)} acc. ({t1['pct']}%) "
        f"y sube el Stop a breakeven (${float(pos.get('precio_entrada')):,.2f})."
    )


AYUDA_SALIDA = (
    "Cómo **salir por partes** de la operación (con las **Acciones** sugeridas y el Stop inicial):\n"
    f"- **Objetivo menor de +{OBJETIVO_MIN_2_PARTES:g}R** → todo en el objetivo (escalonar no compensa).\n"
    f"- **De +{OBJETIVO_MIN_2_PARTES:g}R a menos de +{OBJETIVO_MIN_3_PARTES:g}R** → 2 partes: la mitad en **+1R** "
    "y subes el Stop a **breakeven**; el resto en el objetivo o con Stop dinámico.\n"
    f"- **+{OBJETIVO_MIN_3_PARTES:g}R o más** → 3 partes: un tercio en +1R (Stop a breakeven), un tercio en +2R "
    "(Stop a +1R) y el resto en el objetivo.\n\n"
    "Así, al llegar a +1R la operación ya **no puede acabar en pérdida**. A cambio, si el precio llega directo al "
    "objetivo ganas algo menos que saliendo de golpe. Se desactiva en 💼 Gestión de Riesgo → «Salida escalonada». "
    "Es una regla orientativa, no una recomendación personalizada."
)
