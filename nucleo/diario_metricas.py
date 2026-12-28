"""📊 Estadísticas del Diario de operaciones cerradas (pestaña 6️⃣), sin Streamlit.

Funciones puras sobre las posiciones cerradas ya filtradas (mismos filtros del Diario):

- Totales: expectativa por operación ($ y R), ganancia/pérdida media y su relación (payoff), máximo
  drawdown de la curva, rachas, duración media de ganadoras y perdedoras y % de operaciones con Stop.
- Grupos: hora de entrada (NY), día de la semana, dirección, marco, activo y motivo de cierre.
- Señal frente a resultado: la Prob. Éxito que daba la app al registrar (`contexto_entrada`) frente a lo
  que pasó de verdad.
- ¿Ventaja o suerte?: resultado medio por operación con su margen de error (95 %).
- MFE/MAE: cuánto fue a favor y en contra cada operación mientras estuvo abierta, con las velas de 5m
  que publica el motor (solo operaciones dentro de las velas disponibles, unos 60 días).

Una posición vendida en varias partes cuenta como una sola operación (`unir_parciales`).
Ganadora = PnL > 0; perdedora = PnL < 0 (las de PnL 0 no cuentan como ninguna de las dos).
"""

from __future__ import annotations

import math
import re
from typing import Callable

import pandas as pd

from nucleo import pares

ZONA_NY = "America/New_York"

# Por debajo de esto las cifras son solo orientativas.
MIN_OPERACIONES_FIABLES = 20

DIAS_SEMANA = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")

# Tramos de la sesión regular por hora de ENTRADA (NY).
TRAMOS_HORA = (
    ("09:30–10:30 · Apertura", (9, 30), (10, 30)),
    ("10:30–12:00 · Mañana", (10, 30), (12, 0)),
    ("12:00–14:00 · Mediodía", (12, 0), (14, 0)),
    ("14:00–15:00 · Tarde", (14, 0), (15, 0)),
    ("15:00–16:00 · Última hora", (15, 0), (16, 0)),
)
FUERA_DE_HORARIO = "Fuera de horario regular"

# Prob. Éxito al registrar (en %), para comparar con lo que pasó.
TRAMOS_PROB = ((0, 40, "< 40 %"), (40, 50, "40–50 %"), (50, 60, "50–60 %"), (60, 101, "≥ 60 %"))


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _ts(valor) -> pd.Timestamp | None:
    if valor is None or str(valor).strip() == "":
        return None
    try:
        t = pd.Timestamp(valor)
    except (TypeError, ValueError):
        return None
    if pd.isna(t):
        return None
    if t.tzinfo is None:
        t = t.tz_localize(ZONA_NY)
    return t.tz_convert(ZONA_NY)


def _fiabilidad(n: int) -> str:
    from nucleo.cuadro_ejecucion import fiabilidad_por_n

    return fiabilidad_por_n(n)


def _r_de(p: dict) -> float | None:
    """R realizada: la guardada, o la calculada con el Stop inicial si falta."""
    r = _num(p.get("r_realizado"))
    if r is not None:
        return r
    ent, sal, sl = _num(p.get("precio_entrada")), _num(p.get("precio_salida")), _num(p.get("sl_inicial"))
    if ent is None or sal is None or sl is None or abs(ent - sl) < 1e-12:
        return None
    signo = 1.0 if str(p.get("direccion", "LONG")).upper() == "LONG" else -1.0
    return (sal - ent) * signo / abs(ent - sl)


def _t95(gl: int) -> float:
    """Valor de la t de Student al 95 % (dos colas); aproximación buena desde 4 operaciones."""
    if gl < 3:
        return (12.706, 4.303)[gl - 1]
    z = 1.959964
    return (
        z
        + (z**3 + z) / (4 * gl)
        + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * gl**2)
        + (3 * z**7 + 19 * z**5 + 17 * z**3 - 15 * z) / (384 * gl**3)
    )


def ventaja(ops: list[dict]) -> dict | None:
    """🎲 ¿Ventaja o suerte?: media por operación y su margen de error. None si ninguna se puede medir.

    En R si todas tenían Stop; si no, en % de lo invertido en cada una. Todas pesan igual."""
    unidad, xs = "R", [r for r in (_r_de(p) for p in ops) if r is not None]
    if not xs or len(xs) < len(ops):
        unidad, xs = "%", [x for x in (pnl_pct_invertido([p]) for p in ops) if x is not None]
    n = len(xs)
    if not n:
        return None
    media = sum(xs) / n
    margen = _t95(n - 1) * math.sqrt(sum((x - media) ** 2 for x in xs) / (n - 1) / n) if n > 1 else None
    if n < MIN_OPERACIONES_FIABLES:
        estado = "faltan"
    elif abs(media) <= margen:
        estado = "suerte"
    else:
        estado = "ventaja" if media > 0 else "pierde"
    return {
        "unidad": unidad,
        "media": round(media, 2),
        "margen": round(margen, 2) if margen is not None else None,
        "estado": estado,
        "faltan": max(0, MIN_OPERACIONES_FIABLES - n),
    }


# Los cierres parciales de posiciones abiertas antes de esta fecha pueden no decir de qué posición salieron.
_PARCIALES_SIN_ORIGEN_HASTA = "2026-12-23"


def unir_parciales(ops: list[dict] | None) -> list[dict]:
    """Una operación por posición: junta los cierres por partes de cada una (los que no tienen partes quedan igual).

    La operación unida lleva las acciones y la ganancia sumadas, los precios medios, la R media según las acciones de
    cada parte, y la hora, el motivo y la nota del último cierre."""

    def clave(p: dict) -> tuple:
        entrada = str(p.get("entrada_ts") or "")
        if entrada and entrada[:10] < _PARCIALES_SIN_ORIGEN_HASTA:
            return (str(p.get("ticker") or "").upper(), str(p.get("direccion") or "").upper(), entrada, bool(p.get("ficticia")))
        return (str(p.get("posicion_origen_id") or p.get("id") or id(p)),)

    juntas: dict[tuple, list[dict]] = {}
    for p in ops or []:
        juntas.setdefault(clave(p), []).append(p)
    salida = []
    for partes in juntas.values():
        if len(partes) == 1:
            salida.append(partes[0])
            continue
        ultima = _ordenadas(partes)[-1]
        cants = [_num(p.get("cantidad")) or 0.0 for p in partes]
        total = sum(cants)

        def media(valores: list[float | None], partes_cant: list[float] = cants) -> float | None:
            juntos = [(v, c) for v, c in zip(valores, partes_cant) if v is not None and c > 0]
            peso = sum(c for _, c in juntos)
            return sum(v * c for v, c in juntos) / peso if peso > 0 else None

        pnls = [x for x in (_num(p.get("pnl_usd_realizado")) for p in partes) if x is not None]
        r = media([_r_de(p) for p in partes])
        entrada, salida_px = (media([_num(p.get(k)) for p in partes]) for k in ("precio_entrada", "precio_salida"))
        pct = media([_num(p.get("pnl_pct_realizado")) for p in partes])
        unida = {
            **ultima,
            "cantidad": pares.redondear_cantidad(total, ultima.get("ticker")),
            "precio_entrada": entrada if entrada is not None else ultima.get("precio_entrada"),
            "precio_salida": salida_px if salida_px is not None else ultima.get("precio_salida"),
            "pnl_usd_realizado": round(sum(pnls), 2) if pnls else None,
            "pnl_pct_realizado": round(pct, 2) if pct is not None else None,
            "r_realizado": round(r, 2) if r is not None else None,
        }
        salida.append(unida)
    return salida


def pnl_pct_invertido(ops: list[dict] | None, sobre: list[dict] | None = None) -> float | None:
    """Ganancia de esas operaciones entre el dinero invertido en ellas (precio de entrada × acciones), en %.

    `sobre`: operaciones cuyo dinero invertido se usa de base, si no son las mismas."""

    def suma(lista: list[dict] | None) -> tuple[float, float]:
        ganado = invertido = 0.0
        for p in lista or []:
            pnl, precio, cant = (_num(p.get(k)) for k in ("pnl_usd_realizado", "precio_entrada", "cantidad"))
            if pnl is None or not precio or not cant:
                continue
            ganado += pnl
            invertido += abs(pares.ocupa_posicion(p))
        return ganado, invertido

    base = suma(ops if sobre is None else sobre)[1]
    return suma(ops)[0] / base * 100.0 if base > 0 else None


def pct_ganancias_y_perdidas(ops: list[dict] | None) -> tuple[float | None, float | None]:
    """% de lo ganado y de lo perdido sobre el dinero invertido en todas: su suma es el % de la Ganancia Neta."""
    unidas = unir_parciales(ops)
    ganadoras = [p for p in unidas if (_num(p.get("pnl_usd_realizado")) or 0.0) > 0]
    perdedoras = [p for p in unidas if (_num(p.get("pnl_usd_realizado")) or 0.0) < 0]
    return pnl_pct_invertido(ganadoras, unidas), pnl_pct_invertido(perdedoras, unidas)


def _tramo_hora(t: pd.Timestamp | None) -> str:
    if t is None:
        return "Sin hora"
    hm = (t.hour, t.minute)
    for etiqueta, ini, fin in TRAMOS_HORA:
        if ini <= hm < fin:
            return etiqueta
    return FUERA_DE_HORARIO


def _resumen_grupo(nombre: str, ops: list[dict]) -> dict:
    pnls = [_num(p.get("pnl_usd_realizado")) or 0.0 for p in ops]
    rs = [r for r in (_r_de(p) for p in ops) if r is not None]
    n = len(ops)
    gan = sum(1 for x in pnls if x > 0)
    per = sum(1 for x in pnls if x < 0)
    return {
        "grupo": nombre,
        "n": n,
        "ganadoras": gan,
        "perdedoras": per,
        "win_rate": round(100.0 * gan / n, 1) if n else None,
        "pnl_total": round(sum(pnls), 2),
        "expectativa_usd": round(sum(pnls) / n, 2) if n else None,
        "expectativa_r": round(sum(rs) / len(rs), 2) if rs else None,
        "n_con_r": len(rs),
        "fiabilidad": _fiabilidad(n),
        "ventaja": ventaja(ops),
    }


def _agrupar(ops: list[dict], clave: Callable[[dict], str], orden: list[str] | None = None) -> list[dict]:
    grupos: dict[str, list[dict]] = {}
    for p in ops:
        grupos.setdefault(clave(p), []).append(p)
    nombres = list(grupos)
    if orden:
        nombres = [g for g in orden if g in grupos] + sorted(g for g in grupos if g not in orden)
    else:
        nombres.sort(key=lambda g: (-len(grupos[g]), g))
    return [_resumen_grupo(g, grupos[g]) for g in nombres]


def _ordenadas(ops: list[dict]) -> list[dict]:
    return sorted(ops, key=lambda p: str(p.get("salida_ts") or p.get("entrada_ts") or ""))


def _drawdown(ops: list[dict], capital: float | None) -> dict:
    """Mayor caída de la curva de ganancia acumulada desde un máximo anterior."""
    acum = pico = 0.0
    peor = 0.0
    fecha_peor = ""
    base_pct = None
    for p in _ordenadas(ops):
        acum += _num(p.get("pnl_usd_realizado")) or 0.0
        pico = max(pico, acum)
        caida = pico - acum
        if caida > peor + 1e-9:
            peor = caida
            fecha_peor = str(p.get("salida_ts") or "")
            base_pct = (capital + pico) if capital and capital > 0 else None
    return {
        "usd": round(peor, 2),
        "pct": round(100.0 * peor / base_pct, 2) if base_pct and base_pct > 0 else None,
        "fecha": fecha_peor[:16].replace("T", " "),
    }


def _rachas(ops: list[dict]) -> dict:
    mejor = peor = act_g = act_p = 0
    for p in _ordenadas(ops):
        x = _num(p.get("pnl_usd_realizado")) or 0.0
        if x > 0:
            act_g, act_p = act_g + 1, 0
        elif x < 0:
            act_p, act_g = act_p + 1, 0
        else:
            act_g = act_p = 0
        mejor, peor = max(mejor, act_g), max(peor, act_p)
    return {"ganadoras": mejor, "perdedoras": peor}


def _duracion_min(p: dict) -> float | None:
    a, b = _ts(p.get("entrada_ts")), _ts(p.get("salida_ts"))
    if a is None or b is None or b < a:
        return None
    return (b - a).total_seconds() / 60.0


def _media(xs: list[float]) -> float | None:
    return round(sum(xs) / len(xs), 2) if xs else None


def totales(ops: list[dict], capital: float | None = None) -> dict:
    pnls = [_num(p.get("pnl_usd_realizado")) or 0.0 for p in ops]
    ganancias = [x for x in pnls if x > 0]
    perdidas = [x for x in pnls if x < 0]
    rs = [r for r in (_r_de(p) for p in ops) if r is not None]
    dur_g = [d for p in ops if (_num(p.get("pnl_usd_realizado")) or 0) > 0 and (d := _duracion_min(p)) is not None]
    dur_p = [d for p in ops if (_num(p.get("pnl_usd_realizado")) or 0) < 0 and (d := _duracion_min(p)) is not None]
    g_media = _media(ganancias)
    p_media = _media(perdidas)
    con_sl = sum(1 for p in ops if (_num(p.get("sl_inicial")) or 0) > 0)
    n = len(ops)
    return {
        "n": n,
        "pocas_operaciones": n < MIN_OPERACIONES_FIABLES,
        "expectativa_usd": round(sum(pnls) / n, 2) if n else None,
        # % sobre el dinero invertido: de todas, de las ganadoras y de las perdedoras.
        "expectativa_pct": pnl_pct_invertido(ops),
        "ganancia_media_pct": pnl_pct_invertido([p for p, x in zip(ops, pnls) if x > 0]),
        "perdida_media_pct": pnl_pct_invertido([p for p, x in zip(ops, pnls) if x < 0]),
        "expectativa_r": _media(rs),
        "n_con_r": len(rs),
        "ganancia_media": g_media,
        "perdida_media": p_media,
        "payoff": round(g_media / abs(p_media), 2) if g_media and p_media else None,
        "drawdown": _drawdown(ops, capital),
        "rachas": _rachas(ops),
        "duracion_ganadoras_min": _media(dur_g),
        "duracion_perdedoras_min": _media(dur_p),
        "pct_con_sl": round(100.0 * con_sl / n, 1) if n else None,
        "n_con_sl": con_sl,
        "ventaja": ventaja(ops),
    }


def grupos(ops: list[dict]) -> dict[str, list[dict]]:
    def dia(p):
        t = _ts(p.get("entrada_ts"))
        return DIAS_SEMANA[t.weekday()] if t is not None else "Sin fecha"

    return {
        "hora": _agrupar(
            ops,
            lambda p: _tramo_hora(_ts(p.get("entrada_ts"))),
            [t[0] for t in TRAMOS_HORA] + [FUERA_DE_HORARIO],
        ),
        "dia": _agrupar(ops, dia, list(DIAS_SEMANA)),
        "direccion": _agrupar(
            ops,
            lambda p: "Compra (LONG)" if str(p.get("direccion", "LONG")).upper() == "LONG" else "Venta (SHORT)",
            ["Compra (LONG)", "Venta (SHORT)"],
        ),
        "marco": _agrupar(ops, lambda p: str(p.get("marco") or "-"), ["5m", "15m", "1h", "4h", "1D", "1W"]),
        "activo": _agrupar(ops, lambda p: str(p.get("ticker") or "-").upper()),
        "cierre": _agrupar(ops, lambda p: str(p.get("motivo_cierre") or "Manual")),
        "stop": _agrupar(
            ops,
            lambda p: "Con Stop" if (_num(p.get("sl_inicial")) or 0) > 0 else "Sin Stop",
            ["Con Stop", "Sin Stop"],
        ),
    }


# ── Señal frente a resultado ────────────────────────────────────────────────


def leer_prob_exito(texto) -> tuple[float | None, float | None]:
    """(% de éxito, EV en R) de una etiqueta de Prob. Éxito «42% (N=… ) · EV +0.26R»."""
    t = str(texto or "").strip()
    if not t or t.startswith(("⚪", "⏳")):
        return None, None
    m = re.match(r"\s*([0-9]+(?:[.,][0-9]+)?)\s*%", t)
    pct = float(m.group(1).replace(",", ".")) if m else None
    ev = None
    if "EV " in t:
        m_ev = re.match(r"\s*([+\-−]?[0-9]+(?:[.,][0-9]+)?)", t.split("EV ")[-1])
        if m_ev:
            ev = float(m_ev.group(1).replace("−", "-").replace(",", "."))
    return pct, ev


def contexto_desde_fila_radar(fila: dict | None) -> dict:
    """Lo que la app decía del activo al registrar (para «Señal frente a resultado»)."""
    if not isinstance(fila, dict):
        return {}
    pct, ev = leer_prob_exito(fila.get("Prob_1R"))
    ctx = {
        "prob_exito_txt": str(fila.get("Prob_1R") or ""),
        "prob_exito_pct": pct,
        "ev_r": ev,
        "veredicto": str(fila.get("Veredicto") or ""),
        "confluencia": _num(fila.get("Confluencia")),
    }
    return {k: v for k, v in ctx.items() if v not in (None, "")}


def senal_vs_resultado(ops: list[dict]) -> dict:
    con = []
    for p in ops:
        ctx = p.get("contexto_entrada") if isinstance(p.get("contexto_entrada"), dict) else {}
        pct = _num(ctx.get("prob_exito_pct"))
        if pct is not None:
            con.append((p, pct, _num(ctx.get("ev_r"))))
    filas = []
    for desde, hasta, etiqueta in TRAMOS_PROB:
        sel = [(p, pct, ev) for p, pct, ev in con if desde <= pct < hasta]
        if not sel:
            continue
        base = _resumen_grupo(etiqueta, [p for p, _, _ in sel])
        rs = [(_r_de(p), p) for p, _, _ in sel]
        con_r = [r for r, _ in rs if r is not None]
        base["prob_media"] = round(sum(pct for _, pct, _ in sel) / len(sel), 1)
        base["pct_llego_1r"] = round(100.0 * sum(1 for r in con_r if r >= 1.0) / len(con_r), 1) if con_r else None
        evs = [ev for _, _, ev in sel if ev is not None]
        base["ev_medio"] = round(sum(evs) / len(evs), 2) if evs else None
        filas.append(base)
    ev_pos = [p for p, _, ev in con if ev is not None and ev > 0]
    ev_neg = [p for p, _, ev in con if ev is not None and ev <= 0]
    return {
        "n_con_dato": len(con),
        "n_sin_dato": len(ops) - len(con),
        "por_prob": filas,
        "por_ev": [g for g in (_resumen_grupo("EV positivo (🟢/🟡)", ev_pos) if ev_pos else None,
                               _resumen_grupo("EV cero o negativo (🔴)", ev_neg) if ev_neg else None) if g],
    }


# ── MFE / MAE ───────────────────────────────────────────────────────────────


def excursion(p: dict, velas: pd.DataFrame | None) -> dict | None:
    """Máximo a favor (MFE) y en contra (MAE) mientras la operación estuvo abierta, por acción, en % y en R."""
    if velas is None or getattr(velas, "empty", True) or not {"High", "Low"}.issubset(velas.columns):
        return None
    ent, sal = _num(p.get("precio_entrada")), _num(p.get("precio_salida"))
    a, b = _ts(p.get("entrada_ts")), _ts(p.get("salida_ts"))
    if ent is None or ent <= 0 or a is None or b is None or b < a:
        return None
    idx = velas.index
    if not isinstance(idx, pd.DatetimeIndex):
        return None
    idx = idx.tz_localize(ZONA_NY) if idx.tz is None else idx.tz_convert(ZONA_NY)
    if a < idx.min() or b > idx.max() + pd.Timedelta(minutes=5):
        return None
    # Velas de 5m que se solapan con [entrada, salida].
    inicio = a.floor("5min")
    dentro = (idx >= inicio) & (idx <= b)
    sel = velas[dentro]
    if sel.empty:
        return None
    alto, bajo = float(sel["High"].max()), float(sel["Low"].min())
    largo = str(p.get("direccion", "LONG")).upper() == "LONG"
    # Lo mejor a favor, desde la última compra: antes de promediar, el precio medio era otro.
    compras = [t for t in (_ts(h.get("ts")) for h in (p.get("historial_scale_in") or []) if isinstance(h, dict)) if t]
    favor = velas[dentro & (idx >= max(compras).floor("5min"))] if compras else sel
    mfe = 0.0
    if not favor.empty:
        mfe = (float(favor["High"].max()) - ent) if largo else (ent - float(favor["Low"].min()))
    mae = (ent - bajo) if largo else (alto - ent)
    mfe, mae = max(mfe, 0.0), max(mae, 0.0)
    if sal is not None:
        # La salida está dentro del rango por definición; protege de velas incompletas.
        movido = (sal - ent) if largo else (ent - sal)
        mfe = max(mfe, movido)
        mae = max(mae, -movido)
    else:
        movido = None
    sl = _num(p.get("sl_inicial"))
    riesgo = abs(ent - sl) if sl and sl > 0 and abs(ent - sl) > 1e-12 else None
    tk = str(p.get("ticker") or "")
    qty = (_num(p.get("cantidad")) or 0.0) * (pares.cambio(tk, ent) or 1.0)
    return {
        "id": p.get("id"),
        "ticker": str(p.get("ticker") or "").upper(),
        "salida": str(p.get("salida_ts") or "")[:16].replace("T", " "),
        "mfe_usd_accion": pares.exacto(mfe, tk),
        "mae_usd_accion": pares.exacto(mae, tk),
        "mfe_pct": round(100.0 * mfe / ent, 2),
        "mae_pct": round(100.0 * mae / ent, 2),
        "mfe_r": round(mfe / riesgo, 2) if riesgo else None,
        "mae_r": round(mae / riesgo, 2) if riesgo else None,
        "resultado_r": round(movido / riesgo, 2) if riesgo and movido is not None else None,
        "dejado_usd": round(max(mfe - movido, 0.0) * qty, 2) if movido is not None else None,
        "pnl_usd": _num(p.get("pnl_usd_realizado")),
    }


def mfe_mae(ops: list[dict], velas_de: Callable[[str], pd.DataFrame | None]) -> dict:
    filas = []
    cache: dict[str, pd.DataFrame | None] = {}
    for p in _ordenadas(ops):
        tk = str(p.get("ticker") or "").upper()
        if tk not in cache:
            try:
                cache[tk] = velas_de(tk)
            except Exception:
                cache[tk] = None
        e = excursion(p, cache[tk])
        if e is not None:
            filas.append(e)
    mfe_r = [f["mfe_r"] for f in filas if f["mfe_r"] is not None]
    mae_r = [f["mae_r"] for f in filas if f["mae_r"] is not None]
    devueltas = [f for f in filas if f["mfe_r"] is not None and f["mfe_r"] >= 1.0 and (f["pnl_usd"] or 0) < 0]
    con_r = [f for f in filas if f["mfe_r"] is not None]
    return {
        "n_con_velas": len(filas),
        "n_sin_velas": len(ops) - len(filas),
        "mfe_pct_medio": _media([f["mfe_pct"] for f in filas]),
        "mae_pct_medio": _media([f["mae_pct"] for f in filas]),
        "mfe_r_medio": _media(mfe_r),
        "mae_r_medio": _media(mae_r),
        "dejado_usd_total": round(sum(f["dejado_usd"] or 0.0 for f in filas), 2),
        "pct_devueltas": round(100.0 * len(devueltas) / len(con_r), 1) if con_r else None,
        "n_devueltas": len(devueltas),
        "filas": list(reversed(filas)),
    }


def estadisticas(
    ops: list[dict],
    capital: float | None = None,
    velas_de: Callable[[str], pd.DataFrame | None] | None = None,
) -> dict:
    """Todo el bloque `diario.estadisticas` de la API."""
    cierres = [p for p in ops if _num(p.get("pnl_usd_realizado")) is not None]
    cerradas = unir_parciales(cierres)
    return {
        # La caída máxima sigue la curva del Diario, que avanza con cada cierre (también los parciales).
        "totales": {**totales(cerradas, capital), "drawdown": _drawdown(cierres, capital)},
        "grupos": grupos(cerradas),
        "senal": senal_vs_resultado(cerradas),
        "mfe_mae": mfe_mae(cerradas, velas_de) if velas_de else {"n_con_velas": 0, "n_sin_velas": len(cerradas), "filas": []},
        "min_fiables": MIN_OPERACIONES_FIABLES,
    }
