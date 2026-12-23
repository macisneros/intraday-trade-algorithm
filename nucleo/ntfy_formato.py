"""Formateo de textos, recorte móvil, orden de importancia y reglas de alcance para ntfy.

Este módulo NO importa streamlit.
"""
from __future__ import annotations

import pandas as pd

from nucleo import alcance_sector, historial_notificaciones


# Desde cuántas señales nuevas en un mismo ciclo se juntan en un solo mensaje (solo cerca del límite).
_MIN_AGRUPAR = 3
# ntfy.sh gratis admite 250 mensajes al día por IP. Desde este número de envíos al móvil en el día se
# empiezan a agrupar las señales nuevas, para no llegar al límite.
_AGRUPAR_DESDE = 200
# Tamaño máximo de un mensaje agrupado (ntfy admite 4096 bytes; se deja margen).
_MAX_BYTES_MENSAJE = 3500
_DIAS_CORTOS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")


def _cerca_limite_ntfy() -> bool:
    try:
                return historial_notificaciones.enviadas_movil_hoy() >= _AGRUPAR_DESDE
    except Exception:
        return False


def _orden_importancia(fila) -> tuple:
    """Clave para ordenar señales: primero la confluencia más fuerte (en valor absoluto), luego el RVOL."""
    def _num(v) -> float:
        try:
            x = float(v)
            return x if pd.notna(x) else 0.0
        except (TypeError, ValueError):
            return 0.0

    return (-abs(_num(fila.get("Score_Total", fila.get("Confluencia", 0.0)))), -_num(fila.get("RVOL", 0.0)))


def texto_vela(marco: str, vela) -> str:
    """Línea con la vela en que ocurrió el evento (no la hora en que llega el aviso). "" si no se sabe."""
    if vela is None or str(vela).strip() == "":
        return ""
    try:
        ts = pd.Timestamp(vela)
        if ts.tzinfo is not None:
            ts = ts.tz_convert("America/New_York")
    except (TypeError, ValueError):
        return ""
    dia = _DIAS_CORTOS[ts.weekday()]
    if str(marco) == "1W":
        return f"Vela 1W: semana del {dia} {ts.strftime('%d/%m/%Y')}"
    if str(marco) == "1D":
        return f"Vela 1D: {dia} {ts.strftime('%d/%m/%Y')}"
    return f"Vela {marco}: {dia} {ts.strftime('%d/%m/%Y %H:%M')} NY"


def _recortar_resumen_movil(lineas_senales: list[str], resto: list[str]) -> str:
    """Resumen para ntfy (máx. 4096 bytes): las señales que quepan, «… y N más» y el resto entero."""
    def _bytes(ls: list[str]) -> int:
        return len("\n".join(ls).encode("utf-8"))

    if _bytes(lineas_senales + resto) <= _MAX_BYTES_MENSAJE:
        return "\n".join(lineas_senales + resto)
    n = len(lineas_senales)
    while n > 0 and _bytes(lineas_senales[:n] + [f"… y {len(lineas_senales) - n} más (verlas en la web)"] + resto) > _MAX_BYTES_MENSAJE:
        n -= 1
    texto = "\n".join(lineas_senales[:n] + [f"… y {len(lineas_senales) - n} más (verlas en la web)"] + resto)
    return texto.encode("utf-8")[:_MAX_BYTES_MENSAJE].decode("utf-8", "ignore")


def texto_desde(marco: str, vela, conocido: bool = True) -> str:
    """«desde vie 18/12 15:55» (o «ya vigente el …» si no se vio cuándo empezó). "" si no se sabe."""
    linea = texto_vela(marco, vela)
    if not linea:
        return ""
    ts = pd.Timestamp(vela)
    if ts.tzinfo is not None:
        ts = ts.tz_convert("America/New_York")
    dia = _DIAS_CORTOS[ts.weekday()]
    if str(marco) == "1W":
        cuando = f"sem. del {ts.strftime('%d/%m')}"
    elif str(marco) == "1D":
        cuando = f"{dia} {ts.strftime('%d/%m')}"
    else:
        cuando = f"{dia} {ts.strftime('%d/%m %H:%M')}"
    return f"desde {cuando}" if conocido else f"ya vigente el {cuando}"


def _con_vela(texto: str, marco: str, vela) -> str:
    linea = texto_vela(marco, vela)
    return f"{texto}\n{linea}" if linea else texto


def _es_estado_neutro_senal(veredicto: str) -> bool:
    """Devuelve True si el veredicto representa estado neutro (habilita una nueva notificación)."""
    ver_u = str(veredicto or "").strip().upper()
    return ver_u not in (
        "COMPRA",
        "VENTA",
        "COMPRA DESACELERANDO",
        "VENTA DESACELERANDO",
    )


class NtfyAlcanceMixin:
    @staticmethod
    def _lista_corta(items: list[str], maximo: int = 30) -> str:
        texto = ", ".join(items[:maximo])
        return texto + (f" … y {len(items) - maximo} más" if len(items) > maximo else "")

    def _permitido_por_alcance(self, ticker: str) -> bool:
        if self.alcance == "Solo favoritos":
            return ticker in self.favoritos
        if self.alcance == "Activos específicos":
            return ticker in self.tickers_especificos
        if self.alcance == alcance_sector.POR_SECTOR:
            return alcance_sector.permitido(ticker, self.sectores)
        return True

    def _permitido_para_aviso(self, aviso: str, ticker: str) -> bool:
        """Si el ticker está entre los activos propios de ese aviso ('desac', 'diverg' o 'pos')."""
        alcance = self.alcances_avisos[f"ntfy_{aviso}_alcance"]
        if alcance == "Solo favoritos":
            return ticker in self.favoritos
        if alcance == "Activos específicos":
            return ticker in self.alcances_avisos[f"ntfy_{aviso}_tickers"]
        if alcance == alcance_sector.POR_SECTOR:
            return alcance_sector.permitido(ticker, self.alcances_avisos[f"ntfy_{aviso}_sectores"])
        return True

    def _tipo_permitido_para_aviso(self, aviso: str, direccion: str) -> bool:
        tipo = self.alcances_avisos[f"ntfy_{aviso}_tipo"]
        return tipo == "Ambas" or tipo == f"Solo {direccion}"

    def _tipo_senal_permitido_para_ticker(self, ticker: str) -> str:
        if self.alcance == "Activos específicos":
            return self.reglas_tickers.get(ticker, "Ambas")
        return self.tipo_senal

    def _alcance_senales(self) -> dict:
        """Lo que decide de qué señales se avisa: alcance, tipo y, según el alcance, sus activos."""
        d = {"alcance": self.alcance, "tipo": self.tipo_senal}
        if self.alcance == "Solo favoritos":
            d["favoritos"] = sorted(self.favoritos)
        elif self.alcance == "Activos específicos":
            d["reglas"] = {t: self.reglas_tickers.get(t, "Ambas") for t in sorted(self.tickers_especificos)}
        elif self.alcance == alcance_sector.POR_SECTOR:
            d["sectores"] = sorted(self.sectores)
        return d

    @staticmethod
    def _alcance_permite(alc: dict, ticker: str, direccion: str) -> bool:
        """Como `_permitido_por_alcance` + `_senal_permitida`, pero con un alcance guardado."""
        tipo = str(alc.get("tipo", "Ambas"))
        if alc.get("alcance") == "Solo favoritos" and ticker not in (alc.get("favoritos") or []):
            return False
        if alc.get("alcance") == alcance_sector.POR_SECTOR and not alcance_sector.permitido(ticker, alc.get("sectores")):
            return False
        if alc.get("alcance") == "Activos específicos":
            reglas = alc.get("reglas") or {}
            if ticker not in reglas:
                return False
            tipo = str(reglas.get(ticker, "Ambas"))
        return tipo == "Ambas" or tipo == f"Solo {direccion}"

    def _senal_permitida(self, ticker: str, veredicto: str) -> bool:
        regla = self._tipo_senal_permitido_para_ticker(ticker)
        if regla == "Solo COMPRA":
            return veredicto == "COMPRA"
        if regla == "Solo VENTA":
            return veredicto == "VENTA"
        return veredicto in ("COMPRA", "VENTA")

