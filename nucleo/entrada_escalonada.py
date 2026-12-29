"""Sugerencia de entrada completa o escalonada (1, 2 o 3 partes) para una señal accionable.

Reglas transparentes, sin Streamlit: se cuentan los motivos de cautela de la señal y se reparte el
tamaño ya calculado por 💼 Gestión de Riesgo. El Stop y el total de acciones no cambian, así que el
riesgo, aunque entren todas las partes, nunca supera el «Riesgo $» de la fila.

- 0 motivos → todo ahora.
- 1 motivo → 2 partes: 50 % ahora y 50 % si el precio retrocede al nivel de mejora.
- 2 o más → 3 partes: 40 % ahora, 30 % en el nivel de mejora y 30 % si la siguiente vela confirma.

Con «Entrar por partes» apagado (💼 Gestión de Riesgo) siempre es todo ahora, con los motivos a la vista.
"""
from __future__ import annotations

import math

import pandas as pd

from nucleo import pares

# Umbrales de los motivos de cautela.
EXT_ATR_ALEJADO = 1.0
PROB_MODESTA_PCT = 55.0
# Reparto por número de partes (en %).
REPARTO_PARTES = {1: (100,), 2: (50, 50), 3: (40, 30, 30)}
# El nivel de mejora debe quedar al menos a esta fracción de R del precio y del Stop.
MIN_DIST_NIVEL_R = 0.15
MIN_DIST_STOP_R = 0.25
# Al contarlo desde tu precio, se conserva aunque quede algo por debajo de esas distancias.
MARGEN_NIVEL = 0.7


def _num(valor) -> float | None:
    try:
        v = float(valor)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def leer_prob_pct(valor) -> float | None:
    """Saca el % de «58% (N=22 · …) · EV +0.16R»; None si no hay probabilidad calculada."""
    txt = str(valor or "").strip()
    if not txt or "%" not in txt:
        return None
    return _num(txt.split("%", 1)[0])


def ultimo_valor(df_marco, columna: str) -> float | None:
    """Último valor numérico de una columna de velas (VWAP, EMA_9…)."""
    if not isinstance(df_marco, pd.DataFrame) or df_marco.empty or columna not in df_marco.columns:
        return None
    serie = pd.to_numeric(df_marco[columna], errors="coerce").dropna()
    return _num(serie.iloc[-1]) if not serie.empty else None


def motivos_cautela(
    *,
    direccion: str,
    veredicto: str = "",
    ext_atr=None,
    espacio: str = "",
    regimen: str = "",
    impulso: str = "",
    prob_pct: float | None = None,
    resultados: str = "",
    contar_probabilidad: bool = True,
    mercado: str = "",
    evento: str = "",
    salto: str = "",
) -> list[str]:
    """Motivos (en lenguaje sencillo) para no entrar con todo de una vez.

    `mercado`: motivo del 🤖 Contexto Macro automático (volatilidad alta o señal contra el día), "" si no hay.
    `evento`: dato o decisión importante de hoy que afecta al activo (`nucleo/eventos_macro.py`).
    `salto`: la sesión acaba de abrir con un salto grande (`nucleo/saltos.py`)."""
    motivos: list[str] = []
    compra = direccion == "COMPRA"
    ext = _num(ext_atr)
    if ext is not None and ((compra and ext >= EXT_ATR_ALEJADO) or (not compra and ext <= -EXT_ATR_ALEJADO)):
        motivos.append(f"precio alejado del VWAP ({ext:+.1f} ATR)")
    if "DESACELERANDO" in str(veredicto).upper() or "frenando" in str(impulso).lower():
        motivos.append("la tendencia pierde fuerza")
    if "cerca" in str(espacio).lower():
        motivos.append("obstáculo cerca del objetivo")
    reg = str(regimen).upper()
    if "LATERAL" in reg:
        motivos.append("mercado lateral")
    elif "TRANSICI" in reg:
        motivos.append("mercado en transición")
    if resultados:
        motivos.append(f"presenta resultados {resultados}")
    if mercado:
        motivos.append(str(mercado))
    if evento:
        motivos.append(str(evento))
    if salto:
        motivos.append(str(salto))
    if not contar_probabilidad:
        pass
    elif prob_pct is None:
        motivos.append("sin probabilidad calibrada")
    elif prob_pct < PROB_MODESTA_PCT:
        motivos.append(f"probabilidad modesta ({prob_pct:.0f}%)")
    return motivos


def nivel_mejora(
    *, direccion: str, precio: float, sl: float, r: float, atr: float | None = None,
    vwap: float | None = None, ema9: float | None = None,
) -> float:
    """Precio de retroceso para la parte 2: VWAP o EMA 9 si están entre el precio y el Stop
    (el más cercano al precio); si no, medio ATR (o medio R) a favor, sin acercarse al Stop."""
    compra = direccion == "COMPRA"
    signo = -1.0 if compra else 1.0  # hacia dónde está el retroceso

    def _valido(nivel: float | None) -> bool:
        if nivel is None:
            return False
        dist_precio = (precio - nivel) if compra else (nivel - precio)
        dist_stop = (nivel - sl) if compra else (sl - nivel)
        return dist_precio >= MIN_DIST_NIVEL_R * r and dist_stop >= MIN_DIST_STOP_R * r

    candidatos = [n for n in (vwap, ema9) if _valido(n)]
    if candidatos:
        return max(candidatos) if compra else min(candidatos)
    paso = 0.5 * min(r, atr) if (atr is not None and atr > 0) else 0.5 * r
    paso = min(paso, (1.0 - MIN_DIST_STOP_R) * r)
    return precio + signo * paso


def _repartir(total: float, pcts: tuple[int, ...], fraccionadas: bool, ticker: str = "") -> list[float]:
    if pares.clase(ticker) == pares.DIVISA:
        return [n * pares.MICRO for n in _repartir(total / pares.MICRO, pcts, False)]
    if pares.clase(ticker):
        return pares.repartir(total, pcts, ticker, resto=0)
    if fraccionadas:
        partes = [round(total * p / 100.0, 4) for p in pcts]
        partes[0] = round(total - sum(partes[1:]), 4)
        return partes
    entero = int(round(total))
    partes = [int(math.floor(entero * p / 100.0)) for p in pcts]
    partes[0] += entero - sum(partes)
    for i, p in enumerate(partes):  # Con 3 acciones en 3 partes, el 30 % se queda en 0: una en cada parte.
        if p == 0 and partes[0] > 1:
            partes[i], partes[0] = 1, partes[0] - 1
    return [float(p) for p in partes]


def _fmt_acc(v: float, fraccionadas: bool) -> str:
    if fraccionadas:
        return f"{v:.2f}" if v >= 1.0 else f"{v:.4f}"
    return str(int(round(v)))


def _acc(v: float, fraccionadas: bool, ticker: str) -> str:
    return pares.acciones_texto(v, ticker, _fmt_acc(v, fraccionadas))


def sugerir_entrada(
    *,
    direccion: str,
    precio: float,
    sl: float,
    r: float,
    acciones: float,
    fraccionadas: bool = False,
    veredicto: str = "",
    ext_atr=None,
    espacio: str = "",
    regimen: str = "",
    impulso: str = "",
    prob_pct: float | None = None,
    resultados: str = "",
    contar_probabilidad: bool = True,
    mercado: str = "",
    evento: str = "",
    salto: str = "",
    atr: float | None = None,
    vwap: float | None = None,
    ema9: float | None = None,
    por_partes: bool = True,
    ticker: str = "",
) -> dict | None:
    """Plan de entrada para una fila con tamaño calculado; None si faltan datos.

    `por_partes`: el ajuste «Entrar por partes»; apagado, todo ahora aunque haya motivos de cautela."""
    if direccion not in ("COMPRA", "VENTA"):
        return None
    precio_v, sl_v, r_v, acc_v = _num(precio), _num(sl), _num(r), _num(acciones)
    if not precio_v or not sl_v or not r_v or r_v <= 0 or not acc_v or acc_v <= 0:
        return None
    compra = direccion == "COMPRA"
    fraccionadas = pares.con_fracciones(ticker, fraccionadas)

    motivos = motivos_cautela(
        direccion=direccion, veredicto=veredicto, ext_atr=ext_atr, espacio=espacio,
        regimen=regimen, impulso=impulso, prob_pct=prob_pct, resultados=resultados,
        contar_probabilidad=contar_probabilidad, mercado=mercado, evento=evento, salto=salto,
    )
    partes = 1 if not motivos or not por_partes else (2 if len(motivos) == 1 else 3)
    # Sin acciones suficientes para repartir (sin fraccionadas) se reduce el número de partes.
    if not fraccionadas:
        partes = max(1, min(partes, int(round(pares.unidades(acc_v, ticker)))))
    pcts = REPARTO_PARTES[partes]
    cantidades = _repartir(acc_v, pcts, fraccionadas, ticker)

    nivel = nivel_mejora(
        direccion=direccion, precio=precio_v, sl=sl_v, r=r_v,
        atr=_num(atr), vwap=_num(vwap), ema9=_num(ema9),
    )
    lado = "por encima" if compra else "por debajo"
    px_txt, nivel_txt = pares.texto(precio_v, ticker), pares.texto(nivel, ticker)
    plantillas = [
        ("ahora", precio_v, "Ahora, al precio actual"),
        ("retroceso", nivel, f"Si retrocede a {nivel_txt}"),
        ("confirmacion", precio_v, f"Si la siguiente vela cierra {lado} de {px_txt}"),
    ]
    tramos = []
    for i, (pct, cant) in enumerate(zip(pcts, cantidades)):
        tipo, precio_ref, cuando = plantillas[i]
        tramos.append({
            "parte": i + 1,
            "tipo": tipo,
            "pct": pct,
            "acciones": cant,
            "precio": pares.redondear(precio_ref, ticker),
            "cuando": cuando,
        })
    riesgo_max = round(sum(t["acciones"] * abs(t["precio"] - sl_v) for t in tramos) * (pares.cambio(ticker, precio_v) or 1.0), 2)

    # Texto completo para la columna «Entrada» del Cuadro (el detalle va aquí; la tarjeta básica usa `tramos`).
    textos_tramo = {
        "ahora": lambda t: f"{_acc(t['acciones'], fraccionadas, ticker)} ({t['pct']}%) ahora a ~{px_txt}",
        "retroceso": lambda t: (
            f"{_acc(t['acciones'], fraccionadas, ticker)} ({t['pct']}%) si retrocede a {nivel_txt}"
        ),
        "confirmacion": lambda t: (
            f"{_acc(t['acciones'], fraccionadas, ticker)} ({t['pct']}%) si la siguiente vela cierra "
            f"{lado} de {px_txt}"
        ),
    }
    if partes == 1:
        resumen = f"Todo ahora: {_acc(acc_v, fraccionadas, ticker)} a ~{px_txt}"
    else:
        numeros = ("①", "②", "③")
        resumen = f"{partes} partes: " + " · ".join(
            f"{numeros[i]} {textos_tramo[t['tipo']](t)}" for i, t in enumerate(tramos)
        )
    resumen += (
        f" — Motivos{'' if por_partes else ' de cautela'}: {', '.join(motivos)}" if motivos else " — Sin motivos de cautela"
    )

    return {
        "partes": partes,
        "motivos": motivos,
        "tramos": tramos,
        "nivel_mejora": pares.redondear(nivel, ticker),
        "riesgo_max_usd": riesgo_max,
        "stop": pares.redondear(sl_v, ticker),
        "resumen": resumen,
        "por_partes": bool(por_partes),
    }


def reajustar_plan(plan: dict | None, precio, sl, compra: bool, ticker: str = "") -> dict | None:
    """El mismo plan contado desde el precio al que entras tú, con tu Stop.

    La confirmación pasa a ser «cierra a favor de tu precio». El nivel de mejora se conserva si sigue mejorando ese
    precio y no queda pegado al Stop (o detrás); si no, pasa a medio R de tu precio. La web hace lo mismo al escribir
    el precio (`ajustarPlanEntrada`, web/src/posiciones/planEntrada.ts): si cambia aquí, cambia allí."""
    px, sl_v = _num(precio), _num(sl)
    tramos = (plan or {}).get("tramos") or []
    if not tramos or not px or px <= 0:
        return plan
    signo = -1.0 if compra else 1.0  # hacia dónde está el retroceso
    r = (px - sl_v) * -signo if sl_v and sl_v > 0 else None
    if r is not None and r <= 0:  # El Stop ya no está en contra: no hay R con el que medir.
        return plan
    lado = "por encima" if compra else "por debajo"
    salida = []
    for t in tramos:
        t = dict(t)
        if t.get("desde"):  # De una operación sumada después: se cuenta desde su propia compra, no desde esta.
            salida.append(t)
            continue
        if t.get("tipo") == "retroceso" and _num(t.get("precio")):
            nivel = float(t["precio"])
            mejora = (nivel - px) * signo
            if r is None:
                antes = _num(next((x.get("precio") for x in tramos if x.get("tipo") == "ahora"), None))
                if mejora <= 0 and antes:
                    nivel = px + (nivel - antes)
            elif mejora < MARGEN_NIVEL * MIN_DIST_NIVEL_R * r or r - mejora < MARGEN_NIVEL * MIN_DIST_STOP_R * r:
                nivel = px + signo * 0.5 * r
            if abs(nivel - float(t["precio"])) >= pares.paso_precio(px, ticker) / 2:
                t["precio"] = pares.redondear(nivel, ticker)
                t["cuando"] = f"Si retrocede a {pares.texto(t['precio'], ticker)}"
        elif t.get("tipo") in ("ahora", "confirmacion"):
            t["precio"] = pares.redondear(px, ticker)
            if t["tipo"] == "confirmacion":
                t["cuando"] = f"Si la siguiente vela cierra {lado} de {pares.texto(t['precio'], ticker)}"
        salida.append(t)
    return {**plan, "tramos": salida}


def reescalar_plan(plan: dict | None, acciones, fraccionadas: bool = False, ticker: str = "") -> dict | None:
    """Mismo plan (partes, condiciones y motivos) repartido sobre otro total de acciones: el del formulario de alta."""
    acc = _num(acciones)
    tramos = (plan or {}).get("tramos") or []
    if not tramos or not acc or acc <= 0:
        return None
    partes = len(tramos)
    fraccionadas = pares.con_fracciones(ticker, fraccionadas)
    if not fraccionadas:
        partes = max(1, min(partes, int(round(pares.unidades(acc, ticker)))))
    pcts = REPARTO_PARTES[partes]
    cantidades = _repartir(acc, pcts, fraccionadas, ticker)
    return {
        "partes": partes,
        "motivos": list(plan.get("motivos") or []),
        "por_partes": bool(plan.get("por_partes", True)),
        "tramos": [{**t, "pct": p, "acciones": c} for t, p, c in zip(tramos, pcts, cantidades)],
    }


AYUDA_ENTRADA = (
    "Cómo entrar con las **Acciones** sugeridas: todo de una vez o escalonado. Se cuentan los motivos de cautela:\n"
    f"- **Precio alejado**: a ≥ {EXT_ATR_ALEJADO:.0f} ATR del VWAP a favor de la señal.\n"
    "- **La tendencia pierde fuerza**: veredicto DESACELERANDO o Impulso «Frenando».\n"
    "- **Obstáculo cerca** del objetivo (columna Espacio).\n"
    "- **Mercado lateral o en transición** (Régimen).\n"
    "- **Resultados (earnings)** hoy o el próximo día hábil.\n"
    "- **Mercado** (solo con la escena «Automático» de 🌐 Contexto Macro): volatilidad alta, o señal en contra "
    "de un día de tendencia de SPY/QQQ.\n"
    "- **Salto grande al abrir** (solo en 5m, 15m y 1h, y durante la primera hora): la sesión abrió a 0.75 ATR diario o más "
    "del cierre anterior.\n"
    f"- **Probabilidad modesta** (< {PROB_MODESTA_PCT:.0f}%) o sin calibrar (se puede desactivar en "
    "💼 Gestión de Riesgo → «Contar la probabilidad al escalonar»).\n\n"
    "**0 motivos** → todo ahora · **1** → 2 partes (50 % ahora y 50 % si retrocede al nivel de mejora) · "
    "**2 o más** → 3 partes (40 % ahora, 30 % en el nivel de mejora y 30 % si la siguiente vela cierra a favor).\n\n"
    "El **nivel de mejora** es el VWAP o la EMA 9 si están entre el precio y el Stop; si no, medio ATR a favor. "
    "El Stop y el total de acciones no cambian: aunque entren todas las partes, el riesgo nunca supera **Riesgo $**. "
    "Con «Entrar por partes» apagado en 💼 Gestión de Riesgo, siempre es todo ahora. "
    "Es una regla orientativa, no una recomendación personalizada."
)
