"""🔗 Riesgo correlacionado entre posiciones abiertas, sin Streamlit.

Tres compras en NVDA, AMD y SMH son casi la misma apuesta: si el sector cae, caen las tres. Aquí se agrupa el
riesgo abierto de las posiciones por **sector y dirección** y se avisa cuando un grupo de 2 o más posiciones
concentra al menos el % configurado (`pct_riesgo_correlacionado`) del riesgo abierto total. Solo avisa.

Los sectores salen de la misma caché que 2️⃣ Portafolio (`nucleo/portafolio_sectores.py`). Leerlos no usa la
red; los que faltan se piden a Yahoo en segundo plano solo en la app real (mismo interruptor que el calendario
de resultados), nunca en las pruebas.
"""
from __future__ import annotations

import threading
import time

from nucleo import calendario_resultados as _cr
from nucleo import portafolio_sectores as ps

_LOCK = threading.Lock()
_EN_CURSO: set[str] = set()


def sectores_conocidos(tickers) -> dict[str, str]:
    """Sector de cada ticker según los ETF conocidos y la caché en disco (sin consultar a Yahoo)."""
    payload = ps.ticker_cache._leer_payload_cache_disco()
    cache = payload.get(ps._CLAVE_CACHE) if isinstance(payload, dict) else None
    cache = cache if isinstance(cache, dict) else {}
    salida: dict[str, str] = {}
    for tk in dict.fromkeys(str(t).strip().upper() for t in tickers if str(t).strip()):
        if tk in ps.SECTOR_ETF:
            salida[tk] = ps.SECTOR_ETF[tk]
            continue
        item = cache.get(tk)
        sector = str(item.get("sector") or "") if isinstance(item, dict) else ""
        salida[tk] = sector or ps.SIN_SECTOR
    return salida


def pedir_sectores_en_fondo(tickers) -> None:
    """Pide a Yahoo, en un hilo, el sector de los tickers que faltan o están viejos en la caché (solo en la app real)."""
    if not getattr(_cr, "_descarga_habilitada", False):
        return
    payload = ps.ticker_cache._leer_payload_cache_disco()
    cache = payload.get(ps._CLAVE_CACHE) if isinstance(payload, dict) else None
    cache = cache if isinstance(cache, dict) else {}
    ahora = time.time()
    faltan = [
        tk
        for tk in dict.fromkeys(str(t).strip().upper() for t in tickers if str(t).strip())
        if tk not in ps.SECTOR_ETF and ps.hay_que_pedir(cache.get(tk), ahora)
    ]
    with _LOCK:
        faltan = [tk for tk in faltan if tk not in _EN_CURSO]
        if not faltan:
            return
        _EN_CURSO.update(faltan)

    def _tarea() -> None:
        try:
            ps.obtener_sectores(faltan)
        except Exception:
            pass
        finally:
            with _LOCK:
                _EN_CURSO.difference_update(faltan)

    threading.Thread(target=_tarea, name="sectores-posiciones", daemon=True).start()


def descargando(tickers) -> bool:
    """Si aún se está pidiendo a Yahoo el sector de alguno de estos activos."""
    with _LOCK:
        return any(str(t).strip().upper() in _EN_CURSO for t in tickers)


def evaluar_concentracion(evaluaciones: list[dict] | None, sectores: dict[str, str], umbral_pct: float) -> dict | None:
    """Grupo (sector + dirección) con más riesgo abierto si supera `umbral_pct` del total; None si no hay aviso.

    Cada posición pesa su `riesgo_abierto_usd` (0 si el Stop ya está en breakeven o asegurando ganancia).
    Las de sector desconocido no se agrupan entre sí."""
    try:
        umbral = float(umbral_pct)
    except (TypeError, ValueError):
        return None
    if umbral <= 0 or not evaluaciones:
        return None
    grupos: dict[tuple[str, str], dict] = {}
    total = 0.0
    for ev in evaluaciones:
        if not isinstance(ev, dict):
            continue
        try:
            riesgo = float(ev.get("riesgo_abierto_usd") or 0.0)
        except (TypeError, ValueError):
            riesgo = 0.0
        if riesgo <= 0:
            continue
        tk = str(ev.get("ticker", "")).strip().upper()
        direccion = "LONG" if str(ev.get("direccion", "LONG")).upper() == "LONG" else "SHORT"
        total += riesgo
        sector = sectores.get(tk) or ps.SIN_SECTOR
        clave = (sector if sector != ps.SIN_SECTOR else f"{ps.SIN_SECTOR}:{tk}", direccion)
        g = grupos.setdefault(clave, {"sector": sector, "direccion": direccion, "riesgo": 0.0, "tickers": [], "n": 0})
        g["riesgo"] += riesgo
        g["n"] += 1
        if tk not in g["tickers"]:
            g["tickers"].append(tk)
    if total <= 0:
        return None
    candidatos = [g for g in grupos.values() if g["n"] >= 2]
    if not candidatos:
        return None
    peor = max(candidatos, key=lambda g: g["riesgo"])
    pct = peor["riesgo"] / total * 100.0
    if pct + 1e-9 < umbral:
        return None
    lado = "compras" if peor["direccion"] == "LONG" else "ventas en corto"
    texto = (
        f"🔗 Riesgo concentrado: el {pct:.0f}% de tu riesgo abierto (${peor['riesgo']:,.2f} de ${total:,.2f}) "
        f"está en {peor['sector']}, todo en {lado} ({', '.join(peor['tickers'])}). Se mueven casi a la vez: "
        "es como una sola apuesta grande. Valora no abrir más en ese sector o reducir alguna."
    )
    return {
        "sector": peor["sector"],
        "direccion": peor["direccion"],
        "pct": round(pct, 1),
        "riesgo_usd": round(peor["riesgo"], 2),
        "riesgo_total_usd": round(total, 2),
        "tickers": list(peor["tickers"]),
        "n_posiciones": int(peor["n"]),
        "texto": texto,
    }
