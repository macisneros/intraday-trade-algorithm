from datetime import datetime
import json
from pathlib import Path
import time
from zoneinfo import ZoneInfo
import numpy as np
import base64
import pandas as pd
import requests
import streamlit as st
from market_data import YFinanceMultiTimeframeHandler
from scanner import IntradayScanner
from intraday_advisor import MultiTimeframeIntradayAdvisor
from ui.sidebar_helpers import (
    filtrar_df_por_ticker,
    filtrar_heatmaps_conjuntos_por_estados,
    normalizar_subconjuntos_hm,
)
from ui.state_manager import IntradayStateManager
from ui.sidebar_view import IntradaySidebarView
from ui.charts_view import IntradayChartsView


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
                veredicto in ("COMPRA", "VENTA")
                and veredicto == previo_veredicto
                and bool(vela_actual)
                and vela_actual == previa_vela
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

                confluencia_raw = fila.get("Score_Total", fila.get("Confluencia", "-"))
                try:
                    confluencia_txt = (
                        f"{float(confluencia_raw):+.2f}"
                        if pd.notna(confluencia_raw)
                        else "-"
                    )
                except (TypeError, ValueError):
                    confluencia_txt = str(confluencia_raw)

                rvol_raw = fila.get("RVOL", "-")
                try:
                    rvol_txt = (
                        f"{float(rvol_raw):.2f}x" if pd.notna(rvol_raw) else "-"
                    )
                except (TypeError, ValueError):
                    rvol_txt = str(rvol_raw)

                texto = (
                    f"{veredicto} en {ticker} ({marco})\n"
                    f"Confluencia: {confluencia_txt} | RVOL: {rvol_txt}"
                )
                if self.enviar(
                    mensaje=texto,
                    titulo=f"Warren Strategy · {ticker}",
                    tags="chart_with_downwards_trend" if veredicto == "VENTA" else "rocket",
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


def _obtener_df_1d(datos_mtf: dict, ticker: str) -> pd.DataFrame | None:
    """Obtiene el DataFrame diario (1D) del ticker desde datos_mtf o lo descarga de yfinance."""
    info_ticker = datos_mtf.get(ticker) if isinstance(datos_mtf, dict) else None
    if isinstance(info_ticker, dict):
        for clave in ("1D", "1d", "D", "daily"):
            df_d = info_ticker.get(clave)
            if isinstance(df_d, pd.DataFrame) and not df_d.empty:
                return df_d

    try:
        import yfinance as yf

        df_yf = yf.download(
            ticker, period="3mo", interval="1d", progress=False, auto_adjust=False
        )
        if isinstance(df_yf, pd.DataFrame) and not df_yf.empty:
            if isinstance(df_yf.columns, pd.MultiIndex):
                df_yf.columns = df_yf.columns.get_level_values(0)
            cols_ok = {"Open", "High", "Low", "Close", "Volume"}
            if cols_ok.issubset(df_yf.columns):
                return df_yf[["Open", "High", "Low", "Close", "Volume"]].dropna(how="all")
    except Exception:
        pass

    return None


@st.cache_data(ttl=290, show_spinner="Descargando velas...")
def cargar_datos_cacheados(
    tickers_tuple: tuple[str, ...],
    periodo: str,
    bloque_5m: int,
    horario_extendido: bool,
):
    """bloque_5m cambia automáticamente cada 300 segundos para obligar a yfinance a descargar velas nuevas."""
    provider = YFinanceMultiTimeframeHandler()
    return provider.descargar_watchlist_mtf(
        list(tickers_tuple),
        periodo=periodo,
        incluir_extendido=horario_extendido,
    )


class IntradayDashboardApp:
    """Controlador principal de la interfaz web Streamlit para Day Trading y Swing Trading."""

    MARCOS_SWING = {"4h", "1D", "1W"}

    def __init__(self):
        st.set_page_config(
            page_title="Warren Strategy",
            page_icon="📈",
            layout="wide",
            initial_sidebar_state="expanded",
            menu_items={
                "Get Help": None,
                "Report a bug": None,
                "About": None,
            },
        )
        st.markdown(
            """
            <style>
            [data-testid="stDeployButton"],
            .stDeployButton,
            [data-testid="stToolbarActionButton"],
            [data-testid="stMainMenu"] {
                display: none !important;
                visibility: hidden !important;
            }
            </style>
            """,
            unsafe_allow_html=True,
        )
        IntradayStateManager.inicializar()
        self.sidebar = IntradaySidebarView()

    @classmethod
    def _estilo_de_marco(cls, marco: str) -> str:
        return "Swing Trading" if str(marco) in cls.MARCOS_SWING else "Day Trading"

    @staticmethod
    def _estilizar_veredicto(val: str) -> str:
        txt = str(val).strip().upper()
        if txt == "COMPRA":
            return "background-color: #00c853; color: #000000; font-weight: 800;"
        if txt == "VENTA":
            return "background-color: #ff1744; color: #ffffff; font-weight: 800;"
        return "background-color: #2f3542; color: #ced6e0; font-weight: 500;"

    @staticmethod
    def _estilizar_macro_mult(val) -> str:
        if pd.isna(val):
            return ""
        try:
            num = float(val)
        except (TypeError, ValueError):
            return ""
        if num > 1.00:
            return "color: #2e7d32; font-weight: 700;"
        if num < 1.00:
            return "color: #c62828; font-weight: 700;"
        return ""

    @staticmethod
    def _obtener_columnas_visibles(vistas: dict) -> list[str]:
        cols: list[str] = []
        if vistas.get("ticker", True):
            cols.append("Ticker")
        if vistas.get("metricas", True):
            cols.extend(["Est_Neto", "Ind_Neto", "Flujo_Inst", "Sesgo"])
        if vistas.get("mtf", True):
            cols.extend(["MTF_Corto", "MTF_Largo"])
        if vistas.get("contexto", True):
            cols.append("Contexto")
        if vistas.get("volumen", True):
            cols.extend(["RVOL", "Rango_ORB_%"])
        if vistas.get("veredicto", True):
            cols.append("Confluencia")
        if vistas.get("gestion_riesgo", True):
            cols.extend(["Acciones", "SL", "TP", "Riesgo_$"])
        if vistas.get("veredicto", True):
            cols.append("Veredicto")
        return cols

    def _render_tabla_estilizada(
        self,
        df: pd.DataFrame,
        columnas_visibles: list[str],
        config_num: dict,
    ):
        cols_presentes = [c for c in columnas_visibles if c in df.columns]
        df_filtrado = df[cols_presentes].copy()
        estilo = df_filtrado.style
        if "Contexto" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_macro_mult, subset=["Contexto"])
        if "Veredicto" in df_filtrado.columns:
            estilo = estilo.map(self._estilizar_veredicto, subset=["Veredicto"])

        st.dataframe(
            estilo,
            column_config=config_num,
            width="stretch",
            hide_index=True,
        )

    def _render_contenido_datos(self, params: dict):
        marco_activo = params["marco"]
        estilo_activo = self._estilo_de_marco(marco_activo)
        es_swing = estilo_activo == "Swing Trading"
        tickers_sel = params["tickers"]
        auto_activo = params.get("auto_refresh", True)

        if params.get("forzar_recarga", False):
            st.cache_data.clear()

        horario_extendido = bool(params.get("horario_extendido", False))
        bloque_5m = int(time.time() // 300) if auto_activo else 0
        tickers_tuple = tuple(sorted({t.strip().upper() for t in tickers_sel if t.strip()}))

        datos_mtf = cargar_datos_cacheados(
            tickers_tuple=tickers_tuple,
            periodo=params["periodo"],
            bloque_5m=bloque_5m,
            horario_extendido=horario_extendido,
        )

        if not datos_mtf:
            st.error("No se pudieron descargar datos. Intenta nuevamente en unos segundos.")
            return

        hora_ny = datetime.now(ZoneInfo("America/New_York")).strftime("%H:%M:%S EST")
        if (
            "SPY" in datos_mtf
            and marco_activo in datos_mtf["SPY"]
            and not datos_mtf["SPY"][marco_activo].empty
        ):
            idx_spy = datos_mtf["SPY"][marco_activo].index[-1]
            ultima_vela_spy = (
                idx_spy.strftime("%Y-%m-%d")
                if marco_activo in ("1D", "1W")
                else idx_spy.strftime("%H:%M NY")
            )
        else:
            ultima_vela_spy = "-"

        estado_auto = "Activo (cada 5m)" if auto_activo else "Pausado"
        st.caption(
            f"🕒 Descarga: **{hora_ny}** | Última vela: **{ultima_vela_spy}** | "
            f"Auto-refresco: **{estado_auto}** | Macro: **{params.get('modo_macro', 'NORMAL')} / {params.get('sesgo_macro', 'NEUTRAL')}**"
        )

        scanner_df = IntradayScanner.generar_ranking_actividad(datos_mtf)

        ponderacion_activa = bool(
            st.session_state.get(
                "chk_ponderacion_score",
                params.get("ponderacion_personalizada_activa", False),
            )
        )
        peso_est = float(
            st.session_state.get("slider_peso_est", params.get("peso_estrategias", 0.50))
        )
        peso_ind = float(
            st.session_state.get("slider_peso_ind", params.get("peso_indicadores", 0.30))
        )
        peso_flujo = float(
            st.session_state.get("slider_peso_flujo", params.get("peso_flujo", 0.20))
        )

        busqueda_1d_activa = bool(
            st.session_state.get(
                "busqueda_direccional_1d_cb",
                params.get("busqueda_direccional_1d", False),
            )
        )
        modo_1d_sel = str(
            st.session_state.get(
                "modo_busqueda_1d_radio",
                params.get("modo_busqueda_1d", "Solo compras"),
            )
        )

        advisor = MultiTimeframeIntradayAdvisor(
            capital=params["capital"],
            riesgo_pct=params["riesgo_pct"],
            ratio_rr=params["ratio_rr"],
            umbral_veredicto=params["umbral_veredicto"],
            filtros_combustible_activos=params.get("filtros_combustible_activos", False),
            rvol_min_senal=params["rvol_min_senal"],
            rvol_min_ruptura=params["rvol_min_ruptura"],
            rango_orb_min_pct=params["rango_orb_min_pct"],
            exigir_alineacion_mtf=params["exigir_alineacion_mtf"],
            marcos_consenso_mtf=params.get("marcos_consenso_mtf", ["5m", "15m", "1h"]),
            consenso_mtf_estricto=params.get("consenso_mtf_estricto", True),
            ponderacion_personalizada_activa=ponderacion_activa,
            peso_estrategias=peso_est,
            peso_indicadores=peso_ind,
            peso_flujo=peso_flujo,
            modo_macro=params.get("modo_macro", "NORMAL"),
            sesgo_macro=params.get("sesgo_macro", "NEUTRAL"),
            bloquear_evento_macro=params.get("bloquear_evento_macro", False),
            ventana_macro_min=params.get("ventana_macro_min", 15),
            mult_evento_macro=params.get("mult_evento_macro", 0.65),
            eventos_macro=params.get("eventos_macro"),
            pausa_inmediata_noticia=params.get("pausa_inmediata_noticia", False),
            alcance_pausa_noticia=params.get("alcance_pausa_noticia", "Todos los activos"),
            tickers_pausa_noticia=params.get("tickers_pausa_noticia", ""),
            busqueda_direccional_1d=busqueda_1d_activa,
            modo_busqueda_1d=modo_1d_sel,
        )

        cuadro_ind, cuadro_est = advisor.generar_tableros(
            datos_mtf, tickers_sel, marco=marco_activo
        )

        st.session_state["ultimo_datos_mtf"] = datos_mtf
        st.session_state["ultimo_cuadro_ind"] = cuadro_ind

        if cuadro_est.empty:
            st.warning(
                "No hay suficientes velas para evaluar los activos seleccionados en este marco temporal."
            )
            return

        if "Ticker" in cuadro_est.columns and "Veredicto" in cuadro_est.columns:
            for idx, fila in cuadro_est.iterrows():
                ticker_act = fila["Ticker"]
                ver_actual = str(fila["Veredicto"]).strip().upper()
                df_1d = _obtener_df_1d(datos_mtf, ticker_act)

                senal_filtrada = fila["Veredicto"]
                if hasattr(advisor, "aplicar_filtro_1d_a_senal"):
                    senal_filtrada, _ = advisor.aplicar_filtro_1d_a_senal(
                        fila["Veredicto"], df_1d
                    )

                dir_1d_actual = advisor._direccion_clara_1d(df_1d)
                if busqueda_1d_activa:
                    if modo_1d_sel == "Solo compras":
                        if ver_actual in ("VENTA", "SHORT", "SELL") or (
                            ver_actual in ("COMPRA", "LONG", "BUY") and dir_1d_actual != 1
                        ):
                            senal_filtrada = "NEUTRAL"
                    elif modo_1d_sel == "Solo ventas":
                        if ver_actual in ("COMPRA", "LONG", "BUY") or (
                            ver_actual in ("VENTA", "SHORT", "SELL") and dir_1d_actual != -1
                        ):
                            senal_filtrada = "NEUTRAL"

                if str(senal_filtrada) != str(fila["Veredicto"]):
                    cuadro_est.at[idx, "Veredicto"] = senal_filtrada
                    if "Acciones" in cuadro_est.columns:
                        cuadro_est.at[idx, "Acciones"] = 0
                    if "SL" in cuadro_est.columns:
                        cuadro_est.at[idx, "SL"] = np.nan
                    if "TP" in cuadro_est.columns:
                        cuadro_est.at[idx, "TP"] = np.nan

        ntfy_activo = bool(params.get("ntfy_activo", True))
        tema_ntfy = str(
            params.get("ntfy_tema") or st.secrets.get("NTFY_TOPIC", "")
        ).strip()
        ntfy_alcance = str(params.get("ntfy_alcance", "General"))
        ntfy_tipo_senal = str(params.get("ntfy_tipo_senal", "Ambas"))
        ntfy_tickers_esp = params.get("ntfy_tickers_especificos", [])
        ntfy_reglas_tickers = params.get("ntfy_reglas_tickers", {})
        favoritos_actuales = list(
            dict.fromkeys(
                str(t).strip().upper()
                for t in st.session_state.get(
                    "multiselect_favoritos_ejecucion",
                    st.session_state.get("favoritos_ejecucion", []),
                )
                if str(t).strip()
            )
        )

        notificador = NtfyNotifier(
            tema=tema_ntfy,
            alcance=ntfy_alcance,
            favoritos=favoritos_actuales,
            tickers_especificos=ntfy_tickers_esp,
            tipo_senal=ntfy_tipo_senal,
            reglas_tickers=ntfy_reglas_tickers,
        )

        alertas_disparadas_ahora = notificador.procesar_alertas_precio(
            marco=marco_activo,
            datos_mtf=datos_mtf,
            cuadro_ind=cuadro_ind,
            params_guardar=params,
        )

        if alertas_disparadas_ahora > 0:
            try:
                st.rerun(scope="app")
            except TypeError:
                st.rerun()

        if ntfy_activo:
            notificador.procesar_cuadro(
                cuadro_est,
                marco=marco_activo,
                datos_mtf=datos_mtf,
            )

        veredictos_norm = (
            cuadro_est["Veredicto"].astype(str).str.strip().str.upper()
            if "Veredicto" in cuadro_est.columns
            else pd.Series(dtype=str)
        )
        compras_accionables = cuadro_est[veredictos_norm.isin({"COMPRA", "LONG", "BUY"})]
        ventas_accionables = cuadro_est[veredictos_norm.isin({"VENTA", "SHORT", "SELL"})]

        lider_rvol = scanner_df.iloc[0]["Ticker"] if not scanner_df.empty else "-"
        rvol_top = scanner_df.iloc[0]["RVOL_Apertura"] if not scanner_df.empty else 0.0

        col1, col2, col3, col4, col5 = st.columns(5)
        col1.metric("Marco Temporal", marco_activo)
        col2.metric("Compras Accionables", f"{len(compras_accionables)}")
        col3.metric("Ventas Accionables", f"{len(ventas_accionables)}")
        col4.metric("Líder Actividad (RVOL)", f"{lider_rvol} ({rvol_top:.2f}x)")
        col5.metric(
            "Riesgo por Operación", f"${params['capital'] * params['riesgo_pct']:,.2f}"
        )

        tab1, tab2, tab3 = st.tabs([
            "1️⃣ Tablero de Decisión",
            "2️⃣ Escáner RVOL & Diagnóstico",
            "3️⃣ Gráfico de Velas",
        ])

        with tab1:
            cols_base = [
                "Ticker",
                "Est_Neto",
                "Ind_Neto",
                "Flujo_Inst",
                "MTF_Corto",
                "MTF_Largo",
                "RVOL",
                "Rango_ORB_%",
                "Score_Total",
                "Acciones",
                "SL",
                "TP",
            ]
            df_ejecucion = cuadro_est[cols_base].copy()

            pares_aporte = [
                ("Est_Neto", "Pct_Est", False),
                ("Ind_Neto", "Pct_Ind", False),
                ("Flujo_Inst", "Pct_Flujo", False),
            ]
            for col_val, col_pct, es_decimal in pares_aporte:
                pcts = (
                    cuadro_est[col_pct]
                    if col_pct in cuadro_est.columns
                    else pd.Series(0.0, index=cuadro_est.index)
                )
                df_ejecucion[col_val] = [
                    (
                        f"{float(val):.2f} ({float(pct):.1f}%)"
                        if es_decimal
                        else f"{int(round(float(val)))} ({float(pct):.1f}%)"
                    )
                    for val, pct in zip(df_ejecucion[col_val], pcts)
                ]

            idx_contexto = df_ejecucion.columns.get_loc("MTF_Corto")
            df_ejecucion.insert(idx_contexto, "Contexto", cuadro_est["Mult_Macro"].values)
            df_ejecucion = df_ejecucion.rename(columns={"Score_Total": "Confluencia"})

            for col in ("SL", "TP"):
                df_ejecucion[col] = df_ejecucion[col].apply(
                    lambda v: f"${float(v):,.2f}" if pd.notna(v) else "-"
                )

            df_ejecucion["Riesgo_$"] = df_ejecucion["Acciones"].apply(
                lambda a: (
                    f"${params['capital'] * params['riesgo_pct']:,.2f}" if a > 0 else "-"
                )
            )
            df_ejecucion["Veredicto"] = cuadro_est["Veredicto"]
            df_ejecucion["Sesgo"] = (
                cuadro_est["Sesgo"]
                if "Sesgo" in cuadro_est.columns
                else pd.Series("0.0%", index=cuadro_est.index)
            )

            config_num_ejecucion = {
                "Est_Neto": st.column_config.TextColumn("Est_Neto"),
                "Ind_Neto": st.column_config.TextColumn("Ind_Neto"),
                "Flujo_Inst": st.column_config.TextColumn("Flujo_Inst"),
                "MTF_Corto": st.column_config.TextColumn("MTF Corto"),
                "MTF_Largo": st.column_config.TextColumn("MTF Largo"),
                "Contexto": st.column_config.NumberColumn(format="%.2f"),
                "RVOL": st.column_config.NumberColumn(format="%.2f"),
                "Rango_ORB_%": st.column_config.NumberColumn(format="%.2f"),
                "Confluencia": st.column_config.NumberColumn(format="%.2f"),
                "Sesgo": st.column_config.TextColumn("Sesgo"),
            }

            vistas_activas = params.get(
                "vistas",
                {
                    "ticker": bool(st.session_state.get("vista_col_ticker", True)),
                    "contexto": bool(st.session_state.get("vista_col_contexto", True)),
                    "mtf": bool(st.session_state.get("vista_col_mtf", True)),
                    "gestion_riesgo": bool(
                        st.session_state.get("vista_col_gestion_riesgo", True)
                    ),
                    "volumen": bool(st.session_state.get("vista_col_volumen", True)),
                    "veredicto": bool(st.session_state.get("vista_col_veredicto", True)),
                    "metricas": bool(st.session_state.get("vista_col_metricas", True)),
                    "ocultar_cuadro_ejecucion": bool(
                        st.session_state.get("vista_ocultar_cuadro_ejecucion", False)
                    ),
                    "ocultar_favoritos": bool(
                        st.session_state.get("vista_ocultar_favoritos", False)
                    ),
                },
            )
            columnas_visibles = self._obtener_columnas_visibles(vistas_activas)
            ocultar_ejecucion = bool(
                vistas_activas.get("ocultar_cuadro_ejecucion", False)
            )
            ocultar_favoritos = bool(
                st.session_state.get(
                    "vista_ocultar_favoritos",
                    vistas_activas.get("ocultar_favoritos", False),
                )
            )

            tickers_disponibles = df_ejecucion["Ticker"].tolist()

            contenedor_heatmaps = st.container()

            if not ocultar_favoritos:
                if "favoritos_ejecucion" not in st.session_state:
                    st.session_state["favoritos_ejecucion"] = []

                base_favs = st.session_state.get(
                    "multiselect_favoritos_ejecucion",
                    st.session_state["favoritos_ejecucion"],
                )
                favoritos_validos = list(
                    dict.fromkeys(
                        str(t).strip().upper()
                        for t in base_favs
                        if str(t).strip().upper() in tickers_disponibles
                    )
                )
                st.session_state["favoritos_ejecucion"] = favoritos_validos
                st.session_state["multiselect_favoritos_ejecucion"] = favoritos_validos

                st.markdown("#### ⭐ Favoritos")
                favoritos_sel = st.multiselect(
                    "Selecciona activos para fijar en Favoritos:",
                    options=tickers_disponibles,
                    key="multiselect_favoritos_ejecucion",
                )
                favoritos_sel = list(
                    dict.fromkeys(str(t).strip().upper() for t in favoritos_sel)
                )
                st.session_state["favoritos_ejecucion"] = favoritos_sel
            else:
                favoritos_sel = list(
                    dict.fromkeys(
                        str(t).strip().upper()
                        for t in st.session_state.get("favoritos_ejecucion", [])
                        if str(t).strip().upper() in tickers_disponibles
                    )
                )

            modo_filtro = str(
                st.session_state.get(
                    "filtro_filas_modo",
                    params.get("filtro_filas", {}).get("modo", "Todos los activos"),
                )
            ).strip()
            tickers_filtro_esp = list(
                dict.fromkeys(
                    str(t).strip().upper()
                    for t in (
                        st.session_state.get("filtro_filas_especificos")
                        if "filtro_filas_especificos" in st.session_state
                        else params.get("filtro_filas", {}).get("tickers", [])
                    )
                    if str(t).strip()
                )
            )

            habilitar_filtro_estados = bool(
                st.session_state.get(
                    "hm_filtro_estados_activo",
                    params.get("hm_filtro_estados_activo", False),
                )
            )
            chk_long_alcista = bool(
                st.session_state.get(
                    "hm_chk_long_alcista",
                    params.get("hm_chk_long_alcista", True),
                )
            )
            chk_short_bajista = bool(
                st.session_state.get(
                    "hm_chk_short_bajista",
                    params.get("hm_chk_short_bajista", True),
                )
            )
            chk_neutral = bool(
                st.session_state.get(
                    "hm_chk_neutral",
                    params.get("hm_chk_neutral", True),
                )
            )
            subconjuntos_activos = normalizar_subconjuntos_hm(
                st.session_state.get(
                    "hm_subconjuntos_estados",
                    params.get("hm_subconjuntos_estados", []),
                )
            )

            aviso_heatmap = ""
            if modo_filtro == "Solo favoritos" and not favoritos_sel:
                aviso_heatmap = (
                    "Todavia no hay favoritos marcados para mostrar en los mapas de calor."
                )
            elif modo_filtro == "Activos en específico" and not tickers_filtro_esp:
                aviso_heatmap = (
                    "Selecciona al menos un activo en 'Ajustes Avanzados -> Filtrar filas de tablas' para los mapas de calor."
                )

            cuadro_est_heatmap = filtrar_df_por_ticker(
                cuadro_est, modo_filtro, favoritos_sel, tickers_filtro_esp
            )
            cuadro_ind_heatmap = filtrar_df_por_ticker(
                cuadro_ind, modo_filtro, favoritos_sel, tickers_filtro_esp
            )

            est_hm_final, ind_hm_final = filtrar_heatmaps_conjuntos_por_estados(
                df_est=cuadro_est_heatmap,
                df_ind=cuadro_ind_heatmap,
                activo=habilitar_filtro_estados,
                long_alcista=chk_long_alcista,
                short_bajista=chk_short_bajista,
                neutral=chk_neutral,
                subconjuntos=subconjuntos_activos,
            )

            if not aviso_heatmap and (est_hm_final.empty or ind_hm_final.empty):
                if habilitar_filtro_estados and not subconjuntos_activos:
                    aviso_heatmap = (
                        "Agrega al menos un subconjunto de estados en el sidebar para mostrar filas."
                    )
                else:
                    aviso_heatmap = (
                        "No hay filas que coincidan con los filtros seleccionados en los mapas de calor."
                    )

            with contenedor_heatmaps:
                if aviso_heatmap or est_hm_final.empty or ind_hm_final.empty:
                    st.info(
                        aviso_heatmap
                        or "Sin filas para mostrar en los mapas de calor con el filtro actual."
                    )
                else:
                    col_hm1, col_hm2 = st.columns(2)
                    with col_hm1:
                        fig_heatmap_est = IntradayChartsView.graficar_matriz_consenso(
                            est_hm_final, marco=marco_activo
                        )
                        st.plotly_chart(fig_heatmap_est, width="stretch")
                    with col_hm2:
                        fig_heatmap_ind = IntradayChartsView.graficar_matriz_indicadores(
                            ind_hm_final, marco=marco_activo
                        )
                        st.plotly_chart(fig_heatmap_ind, width="stretch")

            if not ocultar_favoritos:
                if not columnas_visibles:
                    st.info("Todavía no se han añadido vistas")
                elif not favoritos_sel:
                    st.info("Todavia no hay favoritos")
                else:
                    df_favoritos = (
                        df_ejecucion[df_ejecucion["Ticker"].isin(favoritos_sel)]
                        .set_index("Ticker")
                        .loc[favoritos_sel]
                        .reset_index()
                    )
                    self._render_tabla_estilizada(
                        df=df_favoritos,
                        columnas_visibles=columnas_visibles,
                        config_num=config_num_ejecucion,
                    )

            if not ocultar_ejecucion:
                st.markdown(
                    f"#### Cuadro Detallado de Ejecución y Sizing"
                )
                if not columnas_visibles:
                    st.info("Todavía no se han añadido vistas")
                else:
                    self._render_tabla_estilizada(
                        df=df_ejecucion,
                        columnas_visibles=columnas_visibles,
                        config_num=config_num_ejecucion,
                    )

        with tab2:
            st.subheader("1. Escáner de Volúmenes y Flujo Institucional (Apertura y RVOL)")
            config_num_scanner = {
                "Precio": st.column_config.NumberColumn(format="%.2f"),
                "Var_Dia_%": st.column_config.NumberColumn(format="%.2f"),
                "RVOL_Apertura": st.column_config.NumberColumn(format="%.2f"),
                "RVOL_Actual": st.column_config.NumberColumn(format="%.2f"),
                "Rango_ORB_%": st.column_config.NumberColumn(format="%.2f"),
                "Score_Actividad": st.column_config.NumberColumn(format="%.2f"),
            }
            st.dataframe(
                scanner_df,
                column_config=config_num_scanner,
                width="stretch",
                hide_index=True,
            )

            st.divider()

            st.subheader(f"2. Diagnóstico Numérico Puro")
            cols_numericas = [
                "Ticker",
                "Marco",
                "Hora_NY",
                "Precio",
                "Volumen",
                "VWAP",
                "EMA_9",
                "EMA_21",
                "SuperTrend",
                "BB_%B",
                "RSI_Val",
                "ADX_Val",
                "CMF_Val",
                "Alpha_%",
                "Ind_Neto",
            ]
            config_num_diag = {
                "Precio": st.column_config.NumberColumn(format="%.2f"),
                "VWAP": st.column_config.NumberColumn(format="%.2f"),
                "EMA_9": st.column_config.NumberColumn(format="%.2f"),
                "EMA_21": st.column_config.NumberColumn(format="%.2f"),
                "BB_%B": st.column_config.NumberColumn(format="%.2f"),
                "RSI_Val": st.column_config.NumberColumn(format="%.2f"),
                "ADX_Val": st.column_config.NumberColumn(format="%.2f"),
                "CMF_Val": st.column_config.NumberColumn(format="%.2f"),
                "Alpha_%": st.column_config.NumberColumn(format="%.2f"),
            }
            st.dataframe(
                cuadro_ind[cols_numericas],
                column_config=config_num_diag,
                width="stretch",
                hide_index=True,
            )

        with tab3:
            st.subheader(f"Inspección Visual de Estructura")
            opciones_grafico = [
                t
                for t in datos_mtf.keys()
                if marco_activo in datos_mtf[t] and not datos_mtf[t][marco_activo].empty
            ]
            if not opciones_grafico:
                st.info(
                    f"No hay datos disponibles para graficar en el marco {marco_activo}."
                )
            else:
                ticker_chart = st.selectbox(
                    "Selecciona el Activo:",
                    options=opciones_grafico,
                    key="ticker_grafico_activo",
                )

                orb_h = None
                orb_l = None
                if (
                    not es_swing
                    and "5m" in datos_mtf[ticker_chart]
                    and not datos_mtf[ticker_chart]["5m"].empty
                ):
                    df_5m_hoy = datos_mtf[ticker_chart]["5m"]
                    fechas_5m = (
                        df_5m_hoy["Fecha"]
                        if "Fecha" in df_5m_hoy.columns
                        else pd.Series(df_5m_hoy.index.date, index=df_5m_hoy.index)
                    )
                    ultima_fecha = fechas_5m.max()
                    orb_df = df_5m_hoy[fechas_5m == ultima_fecha].between_time(
                        "09:30", "09:44"
                    )
                    if not orb_df.empty:
                        orb_h = float(orb_df["High"].max())
                        orb_l = float(orb_df["Low"].min())

                fig_velas = IntradayChartsView.graficar_velas_mtf(
                    df=datos_mtf[ticker_chart][marco_activo],
                    ticker=ticker_chart,
                    marco=marco_activo,
                    orb_high=orb_h,
                    orb_low=orb_l,
                )
                st.plotly_chart(fig_velas, width="stretch")

    def run(self):
        params = self.sidebar.render()
        st.title(f"⚡ Mesa de Análisis")

        if not params["tickers"]:
            st.warning(
                "⚠️ Selecciona al menos un activo en la barra lateral para iniciar el análisis."
            )
            st.stop()

        intervalo = 300 if params.get("auto_refresh", True) else None

        @st.fragment(run_every=intervalo)
        def panel_en_vivo():
            self._render_contenido_datos(params)

        panel_en_vivo()


if __name__ == "__main__":
    app = IntradayDashboardApp()
    app.run()
