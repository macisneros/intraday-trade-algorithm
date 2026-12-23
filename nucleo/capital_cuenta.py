"""💰 Capital de la cuenta: cada cierre real guarda el que había en 💼 Gestión de Riesgo y le suma su resultado.

En la operación cerrada queda `capital_cierre = {"antes": capital al cerrar, "ts": cuándo se anotó}`. Con eso se sabe cuánto
creció la cuenta operando: si el capital de un cierre no es el que dejó el anterior, la diferencia la metiste, la sacaste o
la ajustaste tú (comisiones, por ejemplo) y no cuenta como ganancia. Las ficticias nunca tocan el capital, y borrar una
operación del Diario tampoco.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from nucleo.diario_metricas import unir_parciales
from positions_manager import TZ_NY, PositionManager

CLAVE = "capital_cierre"
CENTAVO = 0.005


def _pnl(p: dict) -> float:
    return float(p.get("pnl_usd_realizado") or 0.0)


def despues(p: dict) -> float:
    return round(p[CLAVE]["antes"] + _pnl(p), 2)


def _cuenta(p: dict) -> bool:
    """Cierre real con resultado: los únicos que mueven el capital."""
    return (
        str(p.get("estado", "")).upper() == "CERRADA" and not p.get("ficticia") and p.get("pnl_usd_realizado") is not None
    )


def _instante(texto) -> pd.Timestamp:
    ts = pd.Timestamp(str(texto or "") or "1970-01-01")
    return ts.tz_localize(TZ_NY) if ts.tzinfo is None else ts.tz_convert(TZ_NY)


def anotados(ops: list[dict] | None) -> list[dict]:
    """Cierres reales con su capital guardado, en el orden en que se anotaron."""
    return sorted((p for p in ops or [] if _cuenta(p) and p.get(CLAVE)), key=lambda p: _instante(p[CLAVE]["ts"]))


def sin_anotar(ops: list[dict] | None) -> list[dict]:
    """Cierres reales anteriores a esta función, por hora de salida."""
    return sorted((p for p in ops or [] if _cuenta(p) and not p.get(CLAVE)), key=lambda p: _instante(p.get("salida_ts")))


def _capital_config() -> float:
    from nucleo import config_persistencia

    return float((config_persistencia.cargar_configuracion() or {}).get("capital") or 0.0)


def _sumar_a_config(delta: float) -> tuple[float, float]:
    from nucleo import config_escritura

    return config_escritura.sumar_al_capital(delta)


def al_cerrar(cerradas: list[dict] | None) -> float | None:
    """Anota el capital en esos cierres y les suma el resultado. Devuelve el capital que queda; None si no cambia nada."""
    with PositionManager.bloqueo_posiciones():
        ids = [str(c.get("id")) for c in cerradas or []]
        posiciones = PositionManager.cargar_posiciones()
        por_id = {p["id"]: p for p in posiciones}
        reales = [por_id[i] for i in ids if i in por_id and _cuenta(por_id[i]) and not por_id[i].get(CLAVE)]
        if not reales:
            return None
        antes, final = _sumar_a_config(sum(_pnl(p) for p in reales))
        ahora = datetime.now(TZ_NY)
        for i, p in enumerate(reales):
            p[CLAVE] = {"antes": round(antes, 2), "ts": (ahora + timedelta(microseconds=i)).isoformat(timespec="microseconds")}
            antes = max(1.0, antes + _pnl(p))
        PositionManager.guardar_posiciones(posiciones)
        return final


def al_corregir_resultado(pos_id: str, pnl_anterior: float | None) -> float | None:
    """Tras corregir el precio de salida: pasa la diferencia a los cierres siguientes y al capital."""
    with PositionManager.bloqueo_posiciones():
        posiciones = PositionManager.cargar_posiciones()
        lista = anotados(posiciones)
        i = next((n for n, p in enumerate(lista) if p["id"] == pos_id), None)
        if i is None:
            return None
        delta = round(_pnl(lista[i]) - float(pnl_anterior or 0.0), 2)
        if abs(delta) < CENTAVO:
            return None
        for p in lista[i + 1 :]:
            p[CLAVE] = {**p[CLAVE], "antes": round(p[CLAVE]["antes"] + delta, 2)}
        PositionManager.guardar_posiciones(posiciones)
        return _sumar_a_config(delta)[1]


def corregir_capital(pos_id: str, valor: float) -> float | None:
    """✏️ Corrige el capital que había en un cierre.

    El mismo error lo arrastran los cierres siguientes que partían de él, y el capital actual si también viene de ahí: se
    corrigen juntos. Un cierre posterior con otro capital puesto a mano corta la cadena. Devuelve el capital actual si cambió."""
    valor = round(float(valor), 2)
    if not 1.0 <= valor <= 50_000_000.0:
        raise ValueError("El capital al cerrar debe estar entre $1 y $50,000,000.")
    with PositionManager.bloqueo_posiciones():
        posiciones = PositionManager.cargar_posiciones()
        p = next((x for x in posiciones if x["id"] == pos_id), None)
        if p is None or not _cuenta(p):
            raise ValueError("Solo las operaciones reales cerradas guardan el capital.")
        if not p.get(CLAVE):
            p[CLAVE] = {"antes": valor, "ts": _instante(p.get("salida_ts")).isoformat()}
            PositionManager.guardar_posiciones(posiciones)
            return None
        delta = round(valor - p[CLAVE]["antes"], 2)
        if abs(delta) < CENTAVO:
            return None
        lista = anotados(posiciones)
        esperado = despues(p)
        p[CLAVE] = {**p[CLAVE], "antes": valor}
        for q in lista[next(n for n, x in enumerate(lista) if x is p) + 1 :]:
            if abs(q[CLAVE]["antes"] - esperado) >= CENTAVO:
                esperado = None
                break
            esperado = despues(q)
            q[CLAVE] = {**q[CLAVE], "antes": round(q[CLAVE]["antes"] + delta, 2)}
        PositionManager.guardar_posiciones(posiciones)
        if esperado is None or abs(_capital_config() - esperado) >= CENTAVO:
            return None
        return _sumar_a_config(delta)[1]


def pendiente_de_rellenar(ops: list[dict] | None, capital: float) -> dict | None:
    """Datos para preguntar una sola vez por los cierres anteriores a esta función; None si no hay."""
    faltan = sin_anotar(ops)
    if not faltan:
        return None
    ultima = max(unir_parciales(faltan), key=lambda p: _instante(p.get("salida_ts")))
    con = anotados(ops)
    return {
        "n": len(faltan),
        "capital": round(con[0][CLAVE]["antes"] if con else float(capital), 2),
        "ticker": str(ultima.get("ticker", "")).upper(),
        "pnl": round(_pnl(ultima), 2),
    }


def rellenar(incluye_ultimo: bool) -> tuple[int, float]:
    """Deduce hacia atrás el capital de los cierres anteriores a esta función. Devuelve (cuántos, capital actual).

    `incluye_ultimo`: si tu capital ya cuenta el resultado de la última de esas operaciones; si no, se le suma ahora."""
    with PositionManager.bloqueo_posiciones():
        posiciones = PositionManager.cargar_posiciones()
        capital = _capital_config()
        datos = pendiente_de_rellenar(posiciones, capital)
        if datos is None:
            raise ValueError("Todos tus cierres ya tienen su capital guardado.")
        extra = 0.0 if incluye_ultimo else datos["pnl"]
        queda = datos["capital"] + extra
        faltan = sin_anotar(posiciones)
        if any(queda - sum(_pnl(p) for p in faltan[n:]) < 1.0 for n in range(len(faltan))):
            raise ValueError("Con ese capital las cuentas no cuadran: corrige primero tu capital en Gestión de Riesgo.")
        for p in anotados(posiciones):
            p[CLAVE] = {**p[CLAVE], "antes": round(p[CLAVE]["antes"] + extra, 2)}
        for n in range(len(faltan) - 1, -1, -1):
            p = faltan[n]
            antes = round(queda - _pnl(p), 2)
            ts = _instante(p.get("salida_ts")) + pd.Timedelta(microseconds=n)
            p[CLAVE] = {"antes": antes, "ts": ts.isoformat(timespec="microseconds")}
            queda = antes
        PositionManager.guardar_posiciones(posiciones)
        if abs(extra) >= CENTAVO:
            capital = _sumar_a_config(extra)[1]
        return len(faltan), capital


def crecimiento(ops: list[dict] | None, periodo: list[dict] | None, capital_actual: float | None = None) -> dict | None:
    """Cómo creció la cuenta con los cierres de `periodo` (parte de `ops`); None si ninguno guarda su capital.

    {inicio, fin, pct, movimientos, puntos}: `movimientos` es el dinero que metiste, sacaste o ajustaste, y `puntos`, cada
    cierre con lo que moviste desde el anterior de la lista. `capital_actual`: el de ahora, si el periodo llega hasta hoy."""
    ids = {p["id"] for p in periodo or []}
    puntos, factor, previo, movido = [], 1.0, None, 0.0
    for p in anotados(ops):
        antes = p[CLAVE]["antes"]
        if puntos:
            movido += antes - previo
        if p["id"] in ids:
            puntos.append((p, round(movido, 2)))
            movido = 0.0
            factor *= 1.0 + _pnl(p) / antes
        previo = despues(p)
    if not puntos:
        return None
    movimientos = sum(m for _, m in puntos)
    fin = despues(puntos[-1][0])
    if capital_actual is not None:
        fin = round(float(capital_actual), 2)
        movimientos += fin - previo
    return {
        "inicio": puntos[0][0][CLAVE]["antes"],
        "fin": fin,
        "pct": (factor - 1.0) * 100.0,
        "movimientos": round(movimientos, 2),
        "puntos": puntos,
    }
