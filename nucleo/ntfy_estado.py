"""Persistencia atómica de historiales JSON de notificaciones y regla de los 20 minutos.

Este módulo NO importa streamlit.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import threading

from escritura_atomica import escribir_texto_atomico


_NTFY_HIST_LOCK = threading.Lock()

# Clave del historial de señales con el último marco vigilado y cuándo se vio cada marco.
_CLAVE_MARCOS_VISTOS = "__marcos_vistos__"
# Al volver a un marco que no se vigila desde hace más de esto, lo guardado de ese marco
# está viejo: se avisa de las señales vigentes como si fueran nuevas.
_SEG_MARCO_RETOMADO = 20 * 60
# Clave del historial de señales con la última señal avisada por activo y marco: "VEREDICTO|vela".
_CLAVE_AVISADAS = "__avisadas__"
# Ajustes de evaluación con los que se registraron esas señales: si cambian, se pueden volver a avisar.
_CLAVE_FIRMA_AVISADAS = "__firma_avisadas__"
# Marca de que «Alertar señales» estuvo apagado: al volver a encenderlo se envía el resumen.
_CLAVE_SENALES_PAUSADAS = "__senales_pausadas__"
# Día (NY) del último resumen de apertura enviado.
_CLAVE_APERTURA = "__resumen_apertura__"
# Resumen que no se pudo enviar (ntfy falló): se reintenta en el siguiente ciclo.
_CLAVE_RESUMEN_PENDIENTE = "__resumen_pendiente__"
# Vela en que cada activo entró en su veredicto actual, por marco ({ticker: {veredicto, vela, conocido}}).
# «conocido» es False si ya estaba así cuando se empezó a vigilar (no se vio el cambio).
_CLAVE_DESDE = "__desde__"
# A quién y qué se avisa de las señales (alcance, tipo, activos), por marco: si cambia, va el resumen.
_CLAVE_ALCANCE_SENALES = "__alcance_senales__"


def _clave_de_marco(base: str, marco: str) -> str:
    """Clave de estado propia de un marco: cada marco vigilado lleva su propio estado."""
    return f"{base}{marco}"


def _marco_retomado(
    historial: dict, marco: str, ahora: float, vigilados: list[str] | None = None
) -> tuple[bool, bool]:
    """(retomado, hay_que_guardar). Registra que `marco` se está vigilando ahora. `vigilados`: todos los
    marcos que se vigilan a la vez (None: solo este)."""
    info = historial.get(_CLAVE_MARCOS_VISTOS)
    info = dict(info) if isinstance(info, dict) else {}
    vistos = dict(info.get("visto") or {}) if isinstance(info.get("visto"), dict) else {}
    ultimo = info.get("ultimo")
    activos = info.get("activos")
    if not isinstance(activos, list):
        activos = [ultimo] if ultimo else []
    try:
        visto = float(vistos.get(marco)) if vistos.get(marco) is not None else None
    except (TypeError, ValueError):
        visto = None
    # Solo al empezar a vigilar el marco: si se vuelve rápido a uno anterior, sus señales ya estaban avisadas.
    retomado = bool(activos) and marco not in activos and (visto is None or ahora - visto > _SEG_MARCO_RETOMADO)
    vigilados_set = set(vigilados) if vigilados else {marco}
    nuevos_activos = [m for m in activos if m in vigilados_set and m != marco] + [marco]
    guardar = (
        ultimo != marco
        or sorted(nuevos_activos) != sorted(activos)
        or visto is None
        or ahora - visto >= 60
    )
    if guardar:
        vistos[marco] = ahora
        historial[_CLAVE_MARCOS_VISTOS] = {"ultimo": marco, "visto": vistos, "activos": nuevos_activos}
    return retomado, guardar


def ruta_historial_alertas_precio(ruta: str | Path = ".ntfy_alertas_precio_historial.json") -> Path:
    """Historial de alertas de precio disparadas, compartido por la interfaz y el motor."""
    pr = Path(ruta)
    dir_ntfy = os.environ.get("TRADING_NTFY_DIR", "").strip()
    return Path(dir_ntfy) / pr.name if (dir_ntfy and not pr.is_absolute()) else pr


def leer_historial_alertas_precio(ruta: Path | None = None) -> dict:
    ruta = Path(ruta) if ruta is not None else ruta_historial_alertas_precio()
    with _NTFY_HIST_LOCK:
        try:
            raw = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
        except Exception:
            raw = {}
    return raw if isinstance(raw, dict) else {}


def olvidar_alerta_precio(aid: str, *, sesion: dict | None = None) -> None:
    """Al reactivar o borrar una alerta: se olvida que se disparó, en memoria y en disco (el motor
    lee el disco), para que pueda volver a dispararse."""
    aid = str(aid or "").strip()
    if not aid:
        return
    claves = (aid, f"{aid}|hasta", f"{aid}|info")
    if sesion is not None:
        hist = sesion.get("ntfy_historial_alertas_precio")
        if isinstance(hist, dict):
            for k in claves:
                hist.pop(k, None)
    ruta = ruta_historial_alertas_precio()
    with _NTFY_HIST_LOCK:
        try:
            raw = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
            if isinstance(raw, dict) and any(k in raw for k in claves):
                for k in claves:
                    raw.pop(k, None)
                escribir_texto_atomico(ruta, json.dumps(raw, ensure_ascii=False, indent=2))
        except Exception:
            pass


class NtfyEstadoMixin:
    def _persistir_entrada_historial_hilo(self, ruta: Path, clave: str, valor) -> None:
        with _NTFY_HIST_LOCK:
            data = {}
            if ruta.exists():
                try:
                    raw = json.loads(ruta.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        data = raw
                except Exception:
                    data = {}
            data[clave] = valor
            try:
                escribir_texto_atomico(ruta, json.dumps(data, ensure_ascii=False, indent=2))
            except Exception:
                pass

    def _cargar_historial_archivo(self, ruta: Path, estado_key: str) -> dict:
        data_disco = {}
        with _NTFY_HIST_LOCK:
            if ruta.exists():
                try:
                    raw = json.loads(ruta.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        data_disco = raw
                except Exception:
                    data_disco = {}

        if estado_key in self._sesion() and isinstance(
            self._sesion()[estado_key], dict
        ):
            if self.modo_async and data_disco:
                mem = self._sesion()[estado_key]
                for k_d, v_d in data_disco.items():
                    if k_d not in mem:
                        mem[k_d] = v_d
                    elif isinstance(v_d, dict) and isinstance(mem.get(k_d), dict):
                        vela_d = str(v_d.get("ultima_vela", "") or "")
                        vela_m = str(mem[k_d].get("ultima_vela", "") or "")
                        if vela_d and (not vela_m or vela_d > vela_m):
                            mem[k_d] = v_d
            return self._sesion()[estado_key]

        self._sesion()[estado_key] = data_disco
        return data_disco

    def _guardar_historial_archivo(self, ruta: Path, historial: dict) -> None:
        with _NTFY_HIST_LOCK:
            try:
                escribir_texto_atomico(ruta, json.dumps(historial, ensure_ascii=False, indent=2))
            except Exception:
                pass

    def _cargar_historial(self, estado_key: str) -> dict:
        return self._cargar_historial_archivo(self.ruta_historial, estado_key)

    def _guardar_historial(self, historial: dict) -> None:
        self._guardar_historial_archivo(self.ruta_historial, historial)

