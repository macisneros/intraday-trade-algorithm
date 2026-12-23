"""Orquestador `NtfyNotifierBase` sin dependencia de Streamlit.

Componible por el motor en segundo plano (con un `dict` propio de sesión) y por el adaptador
de interfaz `ui/notifications_ntfy.py` (conectado a `st.session_state` y `BrowserNotifier`).
Este módulo NO importa streamlit.
"""
from __future__ import annotations

import os
from pathlib import Path

from nucleo import alcance_sector, alcances_avisos as alcances_avisos_mod
from nucleo.ntfy_estado import NtfyEstadoMixin
from nucleo.ntfy_eventos import NtfyEventosMixin
from nucleo.ntfy_formato import NtfyAlcanceMixin
from nucleo.ntfy_senales import NtfySenalesMixin
from nucleo.ntfy_transporte import NtfyTransporteMixin, reiniciar_estado_red as _reiniciar_estado_red


class NtfyNotifierBase(
    NtfyTransporteMixin,
    NtfyEstadoMixin,
    NtfyAlcanceMixin,
    NtfySenalesMixin,
    NtfyEventosMixin,
):
    """Envía alertas de señales y alertas de precio (1x) a un tema de ntfy evitando duplicados."""

    ALCANCES_VALIDOS = alcances_avisos_mod.ALCANCES
    TIPOS_SENAL_VALIDOS = ("Ambas", "Solo COMPRA", "Solo VENTA")

    def __init__(
        self,
        tema: str,
        base_url: str = "https://ntfy.sh",
        alcance: str = "General",
        favoritos: set[str] | list[str] | None = None,
        tickers_especificos: set[str] | list[str] | None = None,
        tipo_senal: str = "Ambas",
        reglas_tickers: dict[str, str] | None = None,
        sectores: list[str] | None = None,
        alertar_desaceleracion: bool = True,
        alertar_posiciones: bool = True,
        aviso_divergencia: bool = False,
        alertar_senales: bool = True,
        alertar_resumen: bool = True,
        alcances_avisos: dict | None = None,
        registrar_historial: bool = False,
        modo_async: bool = False,
        ntfy_movil_senales: bool = True,
        ntfy_movil_alertas: bool = True,
        browser_senales: bool = False,
        browser_sonido_senales: bool = True,
        browser_alertas: bool = False,
        browser_sonido_alertas: bool = True,
        navegador_en_historial: bool = False,
        ruta_historial: str = ".ntfy_historial.json",
        ruta_historial_alertas: str = ".ntfy_alertas_precio_historial.json",
        ruta_historial_posiciones: str = ".ntfy_posiciones_historial.json",
        sesion: dict | None = None,
    ):
        self._sesion_dict: dict = sesion if sesion is not None else {}
        self.tema = (tema or "").strip()
        self.base_url = base_url.rstrip("/")
        alcance_limpio = (alcance or "General").strip()
        self.alcance = (
            alcance_limpio if alcance_limpio in self.ALCANCES_VALIDOS else "General"
        )
        self.favoritos = {
            str(t).strip().upper() for t in (favoritos or []) if str(t).strip()
        }
        self.tickers_especificos = {
            str(t).strip().upper()
            for t in (tickers_especificos or [])
            if str(t).strip()
        }
        tipo_limpio = (tipo_senal or "Ambas").strip()
        self.tipo_senal = (
            tipo_limpio if tipo_limpio in self.TIPOS_SENAL_VALIDOS else "Ambas"
        )
        self.reglas_tickers: dict[str, str] = {}
        if isinstance(reglas_tickers, dict):
            for k, v in reglas_tickers.items():
                tk = str(k).strip().upper()
                reg = str(v).strip()
                if tk and reg in self.TIPOS_SENAL_VALIDOS:
                    self.reglas_tickers[tk] = reg
                    self.tickers_especificos.add(tk)
        self.sectores = alcance_sector.normalizar(sectores)
        # Señales nuevas de COMPRA/VENTA (desaceleración, divergencia y posiciones tienen su propia casilla).
        self.alertar_senales = bool(alertar_senales)
        self.alertar_resumen = bool(alertar_resumen)
        self.alertar_desaceleracion = bool(alertar_desaceleracion)
        # Activos y tipo propios de desaceleración, divergencia y posiciones (sin ellos, heredan los de las señales).
        self.alcances_avisos = alcances_avisos_mod.normalizar_config(
            {
                "ntfy_alcance": self.alcance,
                "ntfy_tipo_senal": self.tipo_senal,
                "ntfy_tickers_especificos": sorted(self.tickers_especificos),
                "ntfy_reglas_tickers": self.reglas_tickers,
                "ntfy_sectores": self.sectores,
                **{
                    k: v
                    for k, v in (alcances_avisos or {}).items()
                    if k in alcances_avisos_mod.CLAVES_CFG
                },
            }
        )
        self.alertar_posiciones = bool(alertar_posiciones)
        # Aviso 🔀 de posible divergencia de la pestaña 4 (los de quiebre y desaceleración ya los cubre alertar_desaceleracion).
        self.aviso_divergencia = bool(aviso_divergencia)
        # Guarda cada notificación enviada en el panel derecho «Notificaciones» (lo piden la app y el motor).
        self.registrar_historial = bool(registrar_historial)
        # Fuera del horario que ve el usuario: se evalúa y se anota el estado como si se hubiera avisado,
        # pero no se envía nada (ni web ni móvil) ni se guarda en el historial.
        self.silencioso = False
        self.modo_async = bool(modo_async)
        self.ntfy_movil_senales = bool(ntfy_movil_senales)
        self.ntfy_movil_alertas = bool(ntfy_movil_alertas)
        self.browser_senales = bool(browser_senales)
        self.browser_sonido_senales = bool(browser_sonido_senales)
        self.browser_alertas = bool(browser_alertas)
        self.browser_sonido_alertas = bool(browser_sonido_alertas)
        # Solo el motor: «enviar al navegador» es dejar el aviso en el historial con el canal 🌐, de donde la
        # app web lo toma (aviso flotante y sonido). La interfaz Streamlit lo muestra ella misma.
        self.navegador_en_historial = bool(navegador_en_historial)
        # TRADING_NTFY_DIR permite aislar los historiales de ntfy (p. ej. en las pruebas).
        dir_ntfy = os.environ.get("TRADING_NTFY_DIR", "").strip()

        def _ruta(r: str) -> Path:
            pr = Path(r)
            return Path(dir_ntfy) / pr.name if (dir_ntfy and not pr.is_absolute()) else pr

        self.ruta_historial = _ruta(ruta_historial)
        self.ruta_historial_alertas = _ruta(ruta_historial_alertas)
        self.ruta_historial_posiciones = _ruta(ruta_historial_posiciones)
        # Historial propio de los avisos de la pestaña 4, junto al de señales (p. ej. el del motor).
        self.ruta_historial_avisos = self.ruta_historial.with_name(
            f"{self.ruta_historial.stem}_avisos.json"
        )
        # Historial de los avisos de movimientos fuertes de precio.
        self.ruta_historial_movimientos = self.ruta_historial.with_name(
            f"{self.ruta_historial.stem}_movimientos.json"
        )

    def _sesion(self) -> dict:
        return self._sesion_dict

    def _limpiar_bloqueo_browser_clave(self, clave_estado: str) -> None:
        return None

    def _notificar_navegador(
        self,
        *,
        titulo: str,
        mensaje: str,
        tags: str | None = None,
        es_alerta_precio: bool = False,
        tag_id: str = "",
        firma_dedup: str = "",
    ) -> bool:
        if self.silencioso:
            return True
        if not self.navegador_en_historial:
            return False
        if not (self.browser_alertas if es_alerta_precio else self.browser_senales):
            return False
        self._registrar_en_historial(titulo, mensaje, "navegador")
        return True

    @classmethod
    def reiniciar_estado_red(cls) -> None:
        """Limpia cooldowns y tokens en curso (útil en pruebas unitarias)."""
        _reiniciar_estado_red()

    @property
    def esta_configurado(self) -> bool:
        return bool(self.tema)

    @property
    def ntfy_senales_activo(self) -> bool:
        return bool(self.esta_configurado and self.ntfy_movil_senales)

    @property
    def ntfy_alertas_activo(self) -> bool:
        return bool(self.esta_configurado and self.ntfy_movil_alertas)

    @property
    def puede_entregar_senales(self) -> bool:
        return bool(self.ntfy_senales_activo or self.browser_senales)

    @property
    def puede_entregar_alertas(self) -> bool:
        return bool(self.ntfy_alertas_activo or self.browser_alertas)

