"""Adaptador Streamlit de `NtfyNotifier` sobre `nucleo/notificador_ntfy.py`.

Toda la lógica de negocio (transporte HTTP, circuit breaker, estado JSON, regla de 20 min,
resúmenes web vs móvil, señales, alertas de precio, divergencia, movimientos y posiciones)
vive sin Streamlit en `nucleo/ntfy_*.py` y `nucleo/notificador_ntfy.py`.
"""
from __future__ import annotations

import pandas as pd
import requests
import streamlit as st

from nucleo import historial_notificaciones
from nucleo.notificador_ntfy import NtfyNotifierBase
from nucleo.ntfy_estado import (  # noqa: F401
    _CLAVE_ALCANCE_SENALES,
    _CLAVE_APERTURA,
    _CLAVE_AVISADAS,
    _CLAVE_DESDE,
    _CLAVE_FIRMA_AVISADAS,
    _CLAVE_MARCOS_VISTOS,
    _CLAVE_RESUMEN_PENDIENTE,
    _CLAVE_SENALES_PAUSADAS,
    _NTFY_HIST_LOCK,
    _SEG_MARCO_RETOMADO,
    _clave_de_marco,
    _marco_retomado,
    leer_historial_alertas_precio,
    olvidar_alerta_precio as _olvidar_alerta_precio_nucleo,
    ruta_historial_alertas_precio,
)
from nucleo.ntfy_formato import (  # noqa: F401
    _AGRUPAR_DESDE,
    _MAX_BYTES_MENSAJE,
    _MIN_AGRUPAR,
    _cerca_limite_ntfy,
    _con_vela,
    _es_estado_neutro_senal,
    _orden_importancia,
    _recortar_resumen_movil,
    texto_desde,
    texto_vela,
)
from nucleo.ntfy_transporte import (  # noqa: F401
    _NTFY_COOLDOWN_HASTA,
    _NTFY_COOLDOWN_SEG,
    _NTFY_ENVIOS_EN_CURSO,
    _NTFY_RED_LOCK,
    _NTFY_TIMEOUT,
    _NTFY_ULTIMO_DIAG,
    _codificar_header_ntfy,
)
from ui.browser_notifications import BrowserNotifier


def olvidar_alerta_precio(aid: str) -> None:
    """Al reactivar o borrar una alerta: se olvida que se disparó, en memoria y en disco."""
    _olvidar_alerta_precio_nucleo(aid, sesion=st.session_state)


def _limpiar_bloqueo_browser_clave(clave_estado: str) -> None:
    """Rearma el canal navegador para `clave_estado` cuando el activo vuelve a estado neutro."""
    enviadas_nav = st.session_state.get("_browser_notif_enviadas")
    if isinstance(enviadas_nav, dict):
        enviadas_nav.pop(f"warren-{clave_estado}", None)


class NtfyNotifier(NtfyNotifierBase):
    """Adaptador de `NtfyNotifierBase` conectado a `st.session_state` y `BrowserNotifier`."""

    def _sesion(self) -> dict:
        return st.session_state

    def _obtener_post_fn(self):
        return requests.post

    def _limpiar_bloqueo_browser_clave(self, clave_estado: str) -> None:
        _limpiar_bloqueo_browser_clave(clave_estado)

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
        clave_nav = str(tag_id or f"warren-{'alerta' if es_alerta_precio else 'notif'}-{titulo}").strip()
        firma_nav = str(firma_dedup or f"{titulo}|{mensaje}").strip()
        enviadas_nav = st.session_state.get("_browser_notif_enviadas")
        if not isinstance(enviadas_nav, dict):
            enviadas_nav = {}
            st.session_state["_browser_notif_enviadas"] = enviadas_nav

        if es_alerta_precio:
            if not self.browser_alertas:
                return False
            if enviadas_nav.get(clave_nav) == firma_nav:
                return False
            BrowserNotifier.encolar_evento(
                titulo=titulo,
                cuerpo=mensaje,
                tono="price",
                sonido=self.browser_sonido_alertas,
                tag=clave_nav,
            )
            enviadas_nav[clave_nav] = firma_nav
            self._registrar_en_historial(titulo, mensaje, "navegador")
            return True
        if not self.browser_senales:
            return False
        if enviadas_nav.get(clave_nav) == firma_nav:
            return False
        BrowserNotifier.encolar_evento(
            titulo=titulo,
            cuerpo=mensaje,
            tono=BrowserNotifier.inferir_tono(titulo, mensaje, tags or ""),
            sonido=self.browser_sonido_senales,
            tag=clave_nav,
        )
        enviadas_nav[clave_nav] = firma_nav
        self._registrar_en_historial(titulo, mensaje, "navegador")
        return True

    def emitir_senales_vigentes_browser(
        self,
        cuadro_est,
        marco: str,
        datos_mtf: dict | None = None,
    ) -> int:
        """
        Cuando el usuario recién activa las notificaciones del navegador, emite una tarjeta
        por cada activo que ya tenga una señal vigente permitida por su alcance y tipo.
        """
        if not self.browser_senales or cuadro_est is None or cuadro_est.empty:
            return 0

        emitidos = 0
        for _, fila in cuadro_est.iterrows():
            ticker = str(fila.get("Ticker", "")).strip().upper()
            veredicto = str(fila.get("Veredicto", "")).strip().upper()
            if not ticker:
                continue
            es_accionable = (
                self.alertar_senales
                and veredicto in ("COMPRA", "VENTA")
                and self._permitido_por_alcance(ticker)
            )
            es_desac = (
                self.alertar_desaceleracion
                and veredicto in ("COMPRA DESACELERANDO", "VENTA DESACELERANDO")
                and self._permitido_para_aviso("desac", ticker)
            )
            if not (es_accionable or es_desac):
                continue
            dir_base = "COMPRA" if veredicto.startswith("COMPRA") else "VENTA"
            tipo_ok = (
                self._tipo_permitido_para_aviso("desac", dir_base)
                if es_desac
                else self._senal_permitida(ticker, dir_base)
            )
            if not tipo_ok:
                continue

            vela_actual = ""
            if isinstance(datos_mtf, dict):
                df_m = datos_mtf.get(ticker, {}).get(marco)
                if isinstance(df_m, pd.DataFrame) and not df_m.empty:
                    vela_actual = str(df_m.index[-1])

            conf_raw = fila.get("Score_Total", fila.get("Confluencia", "-"))
            try:
                conf_txt = f"{float(conf_raw):+.2f}" if pd.notna(conf_raw) else "-"
            except (TypeError, ValueError):
                conf_txt = str(conf_raw)
            rvol_raw = fila.get("RVOL", "-")
            try:
                rvol_txt = f"{float(rvol_raw):.2f}x" if pd.notna(rvol_raw) else "-"
            except (TypeError, ValueError):
                rvol_txt = str(rvol_raw)

            texto = _con_vela(
                f"{veredicto} en {ticker} ({marco})\nConfluencia: {conf_txt} | RVOL: {rvol_txt}", marco, vela_actual
            )
            tags_sig = (
                "warning"
                if es_desac
                else ("chart_with_downwards_trend" if dir_base == "VENTA" else "rocket")
            )
            clave_estado = f"{marco}:{ticker}"
            enviado_b = self._notificar_navegador(
                titulo=f"Warren Strategy · {ticker}",
                mensaje=texto,
                tags=tags_sig,
                es_alerta_precio=False,
                tag_id=f"warren-{clave_estado}",
                firma_dedup=f"BLOQUEADO_HASTA_NEUTRAL:{dir_base}",
            )
            if enviado_b:
                emitidos += 1
                hist_vig = self._cargar_historial("ntfy_ultimo_veredicto")
                hist_vig[clave_estado] = {
                    "veredicto": veredicto,
                    "ultima_vela": vela_actual,
                    "habilitado_notificar": False,
                }
                st.session_state["ntfy_ultimo_veredicto"] = hist_vig
                self._guardar_historial(hist_vig)
        return emitidos

