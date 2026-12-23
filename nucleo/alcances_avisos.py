"""Activos (y tipo de señal) propios de cada aviso del menú 🔔 Notificaciones.

Desaceleración, divergencia y posiciones eligen sus activos por separado de las señales de COMPRA/VENTA.
Este módulo NO importa streamlit.
"""

from nucleo.alcance_sector import POR_SECTOR, normalizar as _sectores

ALCANCES = ("General", "Solo favoritos", "Activos específicos", POR_SECTOR)
TIPOS = ("Ambas", "Solo COMPRA", "Solo VENTA")
AVISOS_CON_TIPO = ("desac", "diverg")
AVISOS = (*AVISOS_CON_TIPO, "pos")

CLAVES_TICKERS = tuple(f"ntfy_{a}_tickers" for a in AVISOS)
CLAVES_CFG = (
    *(f"ntfy_{a}_alcance" for a in AVISOS),
    *(f"ntfy_{a}_tipo" for a in AVISOS_CON_TIPO),
    *CLAVES_TICKERS,
    *(f"ntfy_{a}_sectores" for a in AVISOS),
)


def _tickers(raw) -> list[str]:
    if isinstance(raw, str):
        raw = raw.split(",")
    if not isinstance(raw, (list, tuple, set)):
        return []
    return list(dict.fromkeys(str(t).strip().upper() for t in raw if str(t).strip()))


def _heredado(o: dict) -> tuple[str, str, list[str], list[str]]:
    """Lo elegido para las señales: antes también regía la desaceleración y la divergencia."""
    alcance = str(o.get("ntfy_alcance") or "General").strip()
    tipo = str(o.get("ntfy_tipo_senal") or "Ambas").strip()
    reglas = o.get("ntfy_reglas_tickers")
    reglas = reglas if isinstance(reglas, dict) else {}
    tickers = _tickers([*_tickers(o.get("ntfy_tickers_especificos")), *reglas])
    if alcance == "Activos específicos":
        # Cada activo tenía su propio tipo: solo se conserva si todos comparten el mismo.
        tipos = {str(reglas.get(t, "Ambas")) for t in tickers}
        tipo = tipos.pop() if len(tipos) == 1 else "Ambas"
    return alcance, tipo, tickers, _sectores(o.get("ntfy_sectores"))


def normalizar_config(origen: dict | None) -> dict:
    """Configuración completa y válida. Si a un aviso le falta su alcance (configuración anterior), la
    desaceleración y la divergencia heredan el de las señales; las posiciones avisan de todos los activos."""
    o = origen if isinstance(origen, dict) else {}
    her_alcance, her_tipo, her_tickers, her_sectores = _heredado(o)
    cfg: dict = {}
    for a in AVISOS:
        con_tipo = a in AVISOS_CON_TIPO
        if o.get(f"ntfy_{a}_alcance") is None and con_tipo:
            alcance, tipo, tickers, sectores = her_alcance, her_tipo, her_tickers, her_sectores
        else:
            alcance = str(o.get(f"ntfy_{a}_alcance") or "General").strip()
            tipo = str(o.get(f"ntfy_{a}_tipo") or "Ambas").strip()
            tickers = _tickers(o.get(f"ntfy_{a}_tickers"))
            sectores = _sectores(o.get(f"ntfy_{a}_sectores"))
        cfg[f"ntfy_{a}_alcance"] = alcance if alcance in ALCANCES else "General"
        if con_tipo:
            cfg[f"ntfy_{a}_tipo"] = tipo if tipo in TIPOS else "Ambas"
        cfg[f"ntfy_{a}_tickers"] = list(tickers)
        cfg[f"ntfy_{a}_sectores"] = list(sectores)
    return cfg
