"""🏷️ Alcance «Por sector»: qué activos entran al elegir uno o varios sectores en vez de una lista fija.

Los sectores salen de la caché de 2️⃣ Portafolio (`.ticker_cache.json`) y de los ETF conocidos, sin usar la red:
los que faltan los pide la API en segundo plano. Un activo cuyo sector aún no se conoce entra siempre en los avisos
y en las grabaciones, para no perder una señal por un dato que falta.
Este módulo NO importa streamlit.
"""
from __future__ import annotations

import os

from nucleo import portafolio_sectores as ps
from nucleo import ticker_cache_disco as tc

POR_SECTOR = "Por sector"
# Ajustes de primer nivel con sectores (los de los demás avisos van con el resto de sus claves).
CLAVES_CFG = ("ntfy_sectores", "grabar_vivo_sectores", "grabar_retro_sectores", "filtro_filas_sectores")

_mapa: dict[str, str] = {}
_firma: tuple | None = None


def normalizar(raw) -> list[str]:
    """Nombres de sector limpios y sin repetir. Acepta la lista o el texto separado por comas del CSV."""
    if isinstance(raw, str):
        raw = raw.split(",")
    if not isinstance(raw, (list, tuple, set)):
        return []
    return list(dict.fromkeys(str(s).strip() for s in raw if str(s or "").strip()))


def validar(raw) -> list[str]:
    """Como `normalizar`, pero lanza ValueError si no es una lista de nombres de sector."""
    if not isinstance(raw, (list, tuple)):
        raise ValueError("debe ser una lista de sectores")
    if any(not isinstance(s, str) or "," in s or len(s) > 40 for s in raw) or len(raw) > 40:
        raise ValueError("nombre de sector no válido")
    return normalizar(raw)


def _sectores_en_disco() -> dict[str, str]:
    """{ticker: sector} de la caché; solo se relee cuando el archivo cambia (lo escribe otro proceso)."""
    global _mapa, _firma
    ruta = tc._ruta_archivo_cache()
    try:
        st = os.stat(ruta)
        firma = (ruta, st.st_mtime_ns, st.st_size)
    except OSError:
        _mapa, _firma = {}, None
        return _mapa
    if firma != _firma:
        payload = tc._leer_payload_cache_disco()
        if not payload:  # ilegible en este momento: vale lo último leído de ese archivo
            return _mapa if _firma and _firma[0] == ruta else {}
        cache = payload.get(ps._CLAVE_CACHE)
        cache = cache if isinstance(cache, dict) else {}
        _mapa = {str(t).upper(): str(d.get("sector") or "") for t, d in cache.items() if isinstance(d, dict)}
        _firma = firma
    return _mapa


def sector_de(ticker: str) -> str:
    """Sector del activo; vacío si no se conoce."""
    tk = str(ticker or "").strip().upper()
    sector = ps.SECTOR_ETF.get(tk) or _sectores_en_disco().get(tk, "")
    return "" if sector == ps.SIN_SECTOR else sector


def permitido(ticker: str, sectores) -> bool:
    """Si el activo entra al elegir esos sectores. Sin ninguno elegido no entra nadie."""
    if not sectores:
        return False
    sector = sector_de(ticker)
    return not sector or sector in sectores


def filtrar(tickers, sectores) -> list[str]:
    """Activos de la lista que entran al elegir esos sectores, en su orden."""
    limpios = dict.fromkeys(str(t).strip().upper() for t in (tickers or []) if str(t).strip())
    return [t for t in limpios if permitido(t, sectores)]
