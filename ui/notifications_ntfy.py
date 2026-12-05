from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo
import base64
import pandas as pd
import requests
import streamlit as st


def _codificar_header_ntfy(valor: str) -> str:
    """Codifica títulos con emojis/Unicode en RFC 2047 UTF-8 para evitar UnicodeEncodeError en latin-1."""
    texto = str(valor or "")
    try:
        texto.encode("latin-1")
        return texto
    except UnicodeEncodeError:
        b64 = base64.b64encode(texto.encode("utf-8")).decode("ascii")
        return f"=?utf-8?B?{b64}?="


class NtfyNotifier:
    """Envía alertas de señales y alertas de precio (1x) a un tema de ntfy evitando duplicados."""

    ALCANCES_VALIDOS = ("General", "Solo favoritos", "Activos específicos")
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
        alertar_desaceleracion: bool = True,
        ruta_historial: str = ".ntfy_historial.json",
        ruta_historial_alertas: str = ".ntfy_alertas_precio_historial.json",
    ):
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
        self.alertar_desaceleracion = bool(alertar_desaceleracion)
        self.ruta_historial = Path(ruta_historial)
        self.ruta_historial_alertas = Path(ruta_historial_alertas)

    @property
    def esta_configurado(self) -> bool:
        return bool(self.tema)

    def _cargar_historial_archivo(self, ruta: Path, estado_key: str) -> dict:
        if estado_key in st.session_state and isinstance(
            st.session_state[estado_key], dict
        ):
            return st.session_state[estado_key]

        data = {}
        if ruta.exists():
            try:
                raw = json.loads(ruta.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    data = raw
            except Exception:
                data = {}

        st.session_state[estado_key] = data
        return data

    def _guardar_historial_archivo(self, ruta: Path, historial: dict) -> None:
        try:
            ruta.write_text(
                json.dumps(historial, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _cargar_historial(self, estado_key: str) -> dict:
        return self._cargar_historial_archivo(self.ruta_historial, estado_key)

    def _guardar_historial(self, historial: dict) -> None:
        self._guardar_historial_archivo(self.ruta_historial, historial)

    def _permitido_por_alcance(self, ticker: str) -> bool:
        if self.alcance == "Solo favoritos":
            return ticker in self.favoritos
        if self.alcance == "Activos específicos":
            return ticker in self.tickers_especificos
        return True

    def _tipo_senal_permitido_para_ticker(self, ticker: str) -> str:
        if self.alcance == "Activos específicos":
            return self.reglas_tickers.get(ticker, "Ambas")
        return self.tipo_senal

    def _senal_permitida(self, ticker: str, veredicto: str) -> bool:
        regla = self._tipo_senal_permitido_para_ticker(ticker)
        if regla == "Solo COMPRA":
            return veredicto == "COMPRA"
        if regla == "Solo VENTA":
            return veredicto == "VENTA"
        return veredicto in ("COMPRA", "VENTA")

    def enviar(
        self,
        mensaje: str,
        titulo: str = "Alerta Trading",
        prioridad: str = "default",
        tags: str | None = None,
    ) -> bool:
        if not mensaje:
            st.session_state["ntfy_ultimo_diagnostico"] = "Mensaje vacío"
            return False

        if not self.esta_configurado:
            st.session_state["ntfy_ultimo_diagnostico"] = (
                "Sin tema configurado (revisa ntfy_tema o NTFY_TOPIC)"
            )
            return False

        url = f"{self.base_url}/{self.tema}"
        headers = {
            "Title": _codificar_header_ntfy(titulo),
            "Priority": prioridad,
        }
        if tags:
            headers["Tags"] = _codificar_header_ntfy(tags)
        try:
            resp = requests.post(
                url,
                data=mensaje.encode("utf-8"),
                headers=headers,
                timeout=8,
            )
            ok = 200 <= resp.status_code < 300
            st.session_state["ntfy_ultimo_diagnostico"] = (
                f"HTTP {resp.status_code} -> {url}"
            )
            return ok
        except Exception as exc:
            st.session_state["ntfy_ultimo_diagnostico"] = f"Error red ntfy: {exc}"
            return False

    @staticmethod
    def _obtener_precio_actual(
        ticker: str,
        marco: str,
        datos_mtf: dict | None = None,
        cuadro_ind: pd.DataFrame | None = None,
    ) -> float | None:
        if isinstance(cuadro_ind, pd.DataFrame) and not cuadro_ind.empty:
            if "Ticker" in cuadro_ind.columns and "Precio" in cuadro_ind.columns:
                sub = cuadro_ind[
                    cuadro_ind["Ticker"].astype(str).str.strip().str.upper() == ticker
                ]
                if not sub.empty:
                    try:
                        val = float(sub.iloc[-1]["Precio"])
                        if pd.notna(val) and val > 0:
                            return val
                    except (TypeError, ValueError):
                        pass

        if isinstance(datos_mtf, dict):
            info_tk = datos_mtf.get(ticker)
            if isinstance(info_tk, dict):
                orden_marcos = [marco, "5m", "15m", "1h", "4h", "1D", "1W"]
                for m in orden_marcos:
                    df_m = info_tk.get(m)
                    if (
                        isinstance(df_m, pd.DataFrame)
                        and not df_m.empty
                        and "Close" in df_m.columns
                    ):
                        try:
                            val = float(df_m["Close"].dropna().iloc[-1])
                            if pd.notna(val) and val > 0:
                                return val
                        except (TypeError, ValueError, IndexError):
                            pass

        return None

    @staticmethod
    def _persistir_estado_alertas(
        aun_activas: list[dict],
        disparadas: list[dict],
        params_guardar: dict | None = None,
    ) -> None:
        st.session_state["alertas_precio_activas"] = aun_activas
        st.session_state["alertas_precio_disparadas"] = disparadas
        if not isinstance(params_guardar, dict):
            return

        actualizado = dict(params_guardar)
        actualizado["alertas_precio_activas"] = list(aun_activas)
        actualizado["alertas_precio_disparadas"] = list(disparadas)
        st.session_state["cfg_inicial"] = dict(actualizado)

        try:
            from ui.state_manager import IntradayStateManager

            IntradayStateManager.guardar_configuracion(actualizado)
        except Exception as exc:
            st.session_state["ntfy_ultimo_diagnostico"] = (
                f"Aviso al guardar estado: {exc}"
            )

    def procesar_alertas_precio(
        self,
        marco: str,
        datos_mtf: dict | None = None,
        cuadro_ind: pd.DataFrame | None = None,
        params_guardar: dict | None = None,
    ) -> int:
        activas = list(st.session_state.get("alertas_precio_activas", []))
        if not activas:
            return 0

        editando_id = st.session_state.get("alerta_editando_id")
        pausadas_ids = set(st.session_state.get("alertas_pausadas_ids", []))
        disparadas = list(st.session_state.get("alertas_precio_disparadas", []))
        historial_alertas = self._cargar_historial_archivo(
            self.ruta_historial_alertas, "ntfy_historial_alertas_precio"
        )

        aun_activas: list[dict] = []
        hubo_cambios_estado = False
        hubo_cambios_hist = False
        enviados = 0
        ahora_ny = datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M NY")

        for alerta in activas:
            aid = str(alerta.get("id", "")).strip()
            ticker = str(alerta.get("ticker", "")).strip().upper()
            condicion = str(alerta.get("condicion", ">=")).strip()
            try:
                precio_obj = float(alerta.get("precio_objetivo", 0.0))
            except (TypeError, ValueError):
                continue

            if not ticker or precio_obj <= 0 or condicion not in (">=", "<="):
                continue

            if (editando_id and aid == editando_id) or (aid in pausadas_ids):
                aun_activas.append(alerta)
                continue

            precio_actual = self._obtener_precio_actual(
                ticker=ticker,
                marco=marco,
                datos_mtf=datos_mtf,
                cuadro_ind=cuadro_ind,
            )
            if precio_actual is None:
                aun_activas.append(alerta)
                continue

            cumplida = (
                (precio_actual >= precio_obj)
                if condicion == ">="
                else (precio_actual <= precio_obj)
            )

            firma_disparo = f"{aid}:{ticker}:{condicion}:{precio_obj:.4f}"
            ya_notificada_esta_firma = historial_alertas.get(aid) == firma_disparo

            if cumplida and not ya_notificada_esta_firma:
                if self.esta_configurado:
                    mensaje_alerta = (
                        f"🎯 PRECIO OBJETIVO ALCANZADO ({ticker})\n"
                        f"Condición: {condicion} ${precio_obj:,.2f}\n"
                        f"Precio actual: ${precio_actual:,.2f} [{marco}]\n"
                        f"Hora NY: {ahora_ny}"
                    )
                    notifico_ok = self.enviar(
                        mensaje=mensaje_alerta,
                        titulo=f"⚡ Alerta Precio · {ticker}",
                        prioridad="high",
                        tags="bell,dart",
                    )
                    if notifico_ok:
                        enviados += 1
                        historial_alertas[aid] = firma_disparo
                        hubo_cambios_hist = True
                        disparadas.append(
                            {
                                **alerta,
                                "disparada_en": ahora_ny,
                                "precio_disparo": round(float(precio_actual), 4),
                            }
                        )
                        hubo_cambios_estado = True
                    else:
                        aun_activas.append(alerta)
                else:
                    st.session_state["ntfy_ultimo_diagnostico"] = (
                        "Sin tema configurado: alerta no enviada a ntfy"
                    )
                    aun_activas.append(alerta)
            else:
                aun_activas.append(alerta)

        if hubo_cambios_hist:
            st.session_state["ntfy_historial_alertas_precio"] = historial_alertas
            self._guardar_historial_archivo(self.ruta_historial_alertas, historial_alertas)

        if hubo_cambios_estado:
            self._persistir_estado_alertas(
                aun_activas=aun_activas,
                disparadas=disparadas,
                params_guardar=params_guardar,
            )

        return enviados

    def procesar_cuadro(
        self,
        cuadro_est,
        marco: str,
        datos_mtf: dict | None = None,
        estado_key: str = "ntfy_ultimo_veredicto",
    ) -> int:
        if not self.esta_configurado or cuadro_est is None or cuadro_est.empty:
            return 0

        historial = self._cargar_historial(estado_key)
        enviados = 0
        hubo_cambios = False

        for _, fila in cuadro_est.iterrows():
            ticker = str(fila.get("Ticker", "")).strip().upper()
            veredicto = str(fila.get("Veredicto", "")).strip().upper()
            if not ticker:
                continue

            clave_estado = f"{marco}:{ticker}"
            registro_previo = historial.get(clave_estado, {})
            if isinstance(registro_previo, str):
                registro_previo = {"veredicto": registro_previo, "ultima_vela": ""}

            previo_veredicto = str(registro_previo.get("veredicto", "")).strip().upper()
            previa_vela = str(registro_previo.get("ultima_vela", "")).strip()

            vela_actual = ""
            if isinstance(datos_mtf, dict):
                df_m = datos_mtf.get(ticker, {}).get(marco)
                if isinstance(df_m, pd.DataFrame) and not df_m.empty:
                    vela_actual = str(df_m.index[-1])

            if not self._permitido_por_alcance(ticker):
                if previo_veredicto != veredicto or (
                    vela_actual and vela_actual != previa_vela
                ):
                    historial[clave_estado] = {
                        "veredicto": veredicto,
                        "ultima_vela": vela_actual,
                    }
                    hubo_cambios = True
                continue

            misma_vela_misma_senal = (
                veredicto
                in ("COMPRA", "VENTA", "COMPRA DESACELERANDO", "VENTA DESACELERANDO")
                and veredicto == previo_veredicto
                and bool(vela_actual)
                and vela_actual == previa_vela
            )

            def _formatear_metricas_fila(row) -> tuple[str, str, str]:
                conf_raw = row.get("Score_Total", row.get("Confluencia", "-"))
                try:
                    conf_txt = (
                        f"{float(conf_raw):+.2f}" if pd.notna(conf_raw) else "-"
                    )
                except (TypeError, ValueError):
                    conf_txt = str(conf_raw)

                rvol_raw_v = row.get("RVOL", "-")
                try:
                    rvol_txt_v = (
                        f"{float(rvol_raw_v):.2f}x"
                        if pd.notna(rvol_raw_v)
                        else "-"
                    )
                except (TypeError, ValueError):
                    rvol_txt_v = str(rvol_raw_v)

                impulso_v = str(row.get("Impulso", "") or "").strip()
                if not impulso_v or impulso_v == "-":
                    motivos_v = str(row.get("Motivos_Desac", "") or "").strip()
                    impulso_v = motivos_v or "-"
                return conf_txt, rvol_txt_v, impulso_v

            es_desaceleracion = (
                self.alertar_desaceleracion
                and not misma_vela_misma_senal
                and (
                    (
                        veredicto == "COMPRA DESACELERANDO"
                        and previo_veredicto == "COMPRA"
                    )
                    or (
                        veredicto == "VENTA DESACELERANDO"
                        and previo_veredicto == "VENTA"
                    )
                )
            )
            es_quiebre_brusco = (
                self.alertar_desaceleracion
                and previo_veredicto in ("COMPRA", "VENTA")
                and veredicto
                not in (
                    "COMPRA",
                    "VENTA",
                    "COMPRA DESACELERANDO",
                    "VENTA DESACELERANDO",
                )
            )

            if (
                veredicto in ("COMPRA", "VENTA")
                and veredicto != previo_veredicto
                and not misma_vela_misma_senal
            ):
                if not self._senal_permitida(ticker, veredicto):
                    historial[clave_estado] = {
                        "veredicto": veredicto,
                        "ultima_vela": vela_actual,
                    }
                    hubo_cambios = True
                    continue

                confluencia_txt, rvol_txt, _ = _formatear_metricas_fila(fila)
                texto = (
                    f"{veredicto} en {ticker} ({marco})\n"
                    f"Confluencia: {confluencia_txt} | RVOL: {rvol_txt}"
                )
                if self.enviar(
                    mensaje=texto,
                    titulo=f"Warren Strategy · {ticker}",
                    tags=(
                        "chart_with_downwards_trend"
                        if veredicto == "VENTA"
                        else "rocket"
                    ),
                ):
                    enviados += 1
                    historial[clave_estado] = {
                        "veredicto": veredicto,
                        "ultima_vela": vela_actual,
                    }
                    hubo_cambios = True
            elif es_desaceleracion:
                dir_base = "COMPRA" if veredicto.startswith("COMPRA") else "VENTA"
                if not self._senal_permitida(ticker, dir_base):
                    historial[clave_estado] = {
                        "veredicto": veredicto,
                        "ultima_vela": vela_actual,
                    }
                    hubo_cambios = True
                    continue

                confluencia_txt, _, impulso_txt = _formatear_metricas_fila(fila)
                texto = (
                    f"⚠️ {veredicto} en {ticker} ({marco})\n"
                    f"Confluencia: {confluencia_txt} | Impulso: {impulso_txt}\n"
                    f"Revisar salida / ajustar SL"
                )
                if self.enviar(
                    mensaje=texto,
                    titulo=f"⚠️ Desaceleración · {ticker}",
                    tags=(
                        "warning,chart_with_downwards_trend"
                        if dir_base == "COMPRA"
                        else "warning,chart_with_upwards_trend"
                    ),
                ):
                    enviados += 1
                    historial[clave_estado] = {
                        "veredicto": veredicto,
                        "ultima_vela": vela_actual,
                    }
                    hubo_cambios = True
            elif es_quiebre_brusco:
                if not self._senal_permitida(ticker, previo_veredicto):
                    historial[clave_estado] = {
                        "veredicto": veredicto,
                        "ultima_vela": vela_actual,
                    }
                    hubo_cambios = True
                    continue

                confluencia_txt, rvol_txt, _ = _formatear_metricas_fila(fila)
                texto = (
                    f"🚨 QUIEBRE {previo_veredicto} → {veredicto} en {ticker} ({marco})\n"
                    f"Confluencia: {confluencia_txt} | RVOL: {rvol_txt}\n"
                    f"Cambio brusco sin desaceleración previa — revisar salida inmediata"
                )
                if self.enviar(
                    mensaje=texto,
                    titulo=f"🚨 Quiebre de Tendencia · {ticker}",
                    prioridad="high",
                    tags="rotating_light",
                ):
                    enviados += 1
                    historial[clave_estado] = {
                        "veredicto": veredicto,
                        "ultima_vela": vela_actual,
                    }
                    hubo_cambios = True
            elif previo_veredicto != veredicto or (
                vela_actual and vela_actual != previa_vela
            ):
                historial[clave_estado] = {
                    "veredicto": veredicto,
                    "ultima_vela": vela_actual,
                }
                hubo_cambios = True

        if hubo_cambios:
            st.session_state[estado_key] = historial
            self._guardar_historial(historial)

        return enviados