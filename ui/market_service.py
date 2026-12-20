"""Fachada Streamlit sobre `nucleo/market_service.py`.

Conserva los decoradores `@st.cache_data` y la integración con `st.session_state`
(`obtener_datos_mtf_con_meta`) manteniendo compatibilidad total con toda la UI y las pruebas.
"""
from __future__ import annotations

from datetime import datetime
import time
import pandas as pd
import streamlit as st
import config
from market_data import YFinanceMultiTimeframeHandler
from sync_scheduler import (
    TZ_NY,
    calcular_slot_sincronizacion,
    evaluar_frescura_datos,
    proximo_cierre_epoch,
)
from nucleo.market_service import (
    MarketDataService as _MarketDataServiceBase,
    _CACHE_PAQUETE_MOTOR,
    _DESCARGAS_FONDO,
    _MARKET_SERVICE_REV,
    _MOTOR_ESPERA_MAX_SEG,
    _REGEX_TICKER_VALIDO,
    _TTL_DIARIO_DEFAULT,
    _datos_motor_para,
    _descargar_diario_ref_yf_puro,
    _iniciar_descarga_intradia_fondo,
    _motor_estado_mod,
    _paquete_motor,
    _tomar_descarga_intradia_fondo,
    _verificar_ticker_en_yf_puro,
    cuadros_motor_si_coinciden,
    estado_descarga_intradia_fondo,
)


@st.cache_data(ttl=1800, show_spinner=False)
def _descargar_diario_ref_yf(ticker_norm: str) -> pd.DataFrame:
    """Descarga y cachea velas 1D para validar precios de referencia de tickers fuera del radar."""
    return _descargar_diario_ref_yf_puro(ticker_norm)


@st.cache_data(ttl=3600, show_spinner=False)
def _verificar_ticker_en_yf(ticker_norm: str) -> bool:
    """Comprueba rápidamente en Yahoo Finance si un ticker tiene velas recientes válidas."""
    return _verificar_ticker_en_yf_puro(ticker_norm)


# max_entries: cada entrada son ~70 MB de velas; sin límite se acumulaban durante el TTL.
@st.cache_data(ttl=300, max_entries=3, show_spinner="Descargando velas intradía...")
def cargar_intradia_cacheado(
    tickers_tuple: tuple[str, ...],
    periodo: str,
    slot_sync: int,
    horario_extendido: bool,
    solo_velas_cerradas: bool,
    intento_sync: int = 0,
    nonce_manual: int = 0,
) -> tuple[dict[str, dict[str, pd.DataFrame]], float]:
    """Descarga y cachea solo velas intradía (5m -> 15m/1h/4h) alineadas al bloque de cierre."""
    provider = YFinanceMultiTimeframeHandler()
    datos = provider.descargar_intradia_mtf(
        list(tickers_tuple),
        periodo=periodo,
        incluir_extendido=horario_extendido,
        solo_velas_cerradas=solo_velas_cerradas,
        ahora_ny=datetime.now(TZ_NY),
        usar_threads=True,
        incluir_spy=False,
    )
    return datos, time.time()


@st.cache_data(ttl=_TTL_DIARIO_DEFAULT, show_spinner=False)
def cargar_diario_semanal_cacheado(
    tickers_tuple: tuple[str, ...],
    bloque_diario: int,
    nonce_manual: int = 0,
) -> tuple[dict[str, dict[str, pd.DataFrame]], float]:
    """Descarga y cachea por separado velas 1D y 1W con TTL extendido."""
    provider = YFinanceMultiTimeframeHandler()
    datos = provider.descargar_diario_semanal(
        list(tickers_tuple),
        usar_threads=True,
        incluir_spy=False,
    )
    return datos, time.time()


@st.cache_data(ttl=290, max_entries=3, show_spinner="Descargando velas...")
def cargar_datos_cacheados(
    tickers_tuple: tuple[str, ...],
    periodo: str,
    bloque_5m: int,
    horario_extendido: bool,
    solo_velas_cerradas: bool = False,
):
    """Compatibilidad con llamadas directas: descarga MTF completo alineado a bloque_5m."""
    provider = YFinanceMultiTimeframeHandler()
    return provider.descargar_watchlist_mtf(
        list(tickers_tuple),
        periodo=periodo,
        incluir_extendido=horario_extendido,
        solo_velas_cerradas=solo_velas_cerradas,
        ahora_ny=datetime.now(TZ_NY),
        usar_threads=True,
    )


@st.cache_data(ttl=150, show_spinner="Escaneando Pre-Market (04:00–09:29 NY)...")
def cargar_datos_premarket_cacheado(
    tickers_tuple: tuple[str, ...],
    nonce: int = 0,
    periodo_5m: str = "5d",
    periodo_1d: str = "1mo",
) -> dict[str, dict[str, pd.DataFrame]]:
    """Descarga en lote velas 5m (prepost=True) y 1D para el escáner de gappers pre-market."""
    tks = list(dict.fromkeys(str(t).strip().upper() for t in tickers_tuple if str(t).strip()))
    if not tks:
        return {}
    provider = YFinanceMultiTimeframeHandler()
    raw_5m = provider._descargar_lote_yf(
        tks,
        periodo=str(periodo_5m or "5d"),
        intervalo="5m",
        usar_prepost=True,
        usar_threads=True,
    )
    raw_1d = provider._descargar_lote_yf(
        tks,
        periodo=str(periodo_1d or "1mo"),
        intervalo="1d",
        usar_prepost=False,
        usar_threads=True,
    )
    unico = len(tks) == 1
    salida: dict[str, dict[str, pd.DataFrame]] = {}
    for tk in tks:
        df_5m_raw = provider._extraer_df_ticker(raw_5m, tk, unico=unico)
        df_5m = provider._preparar_intradia(df_5m_raw, usar_prepost=True)
        if df_5m.empty:
            continue
        df_1d_raw = provider._extraer_df_ticker(raw_1d, tk, unico=unico)
        df_1d = provider._preparar_diario_o_semanal(df_1d_raw)
        salida[tk] = {"5m": df_5m, "1D": df_1d}
    return salida


class MarketDataService(_MarketDataServiceBase):
    """Gestiona caché Streamlit, recorte de sesión regular, respaldo 1D y evaluación de señales."""

    @classmethod
    def validar_ticker(cls, ticker: str) -> tuple[bool, str]:
        return super().validar_ticker(
            ticker,
            session_state=st.session_state,
            verificar_yf_fn=_verificar_ticker_en_yf,
        )

    @classmethod
    def obtener_referencia_precio_fecha(
        cls,
        ticker: str,
        fecha_o_ts=None,
        datos_mtf_raw: dict | None = None,
    ) -> dict | None:
        return super().obtener_referencia_precio_fecha(
            ticker,
            fecha_o_ts=fecha_o_ts,
            datos_mtf_raw=datos_mtf_raw,
            verificar_yf_fn=_verificar_ticker_en_yf,
            descargar_diario_fn=_descargar_diario_ref_yf,
        )

    @classmethod
    def construir_advisor_y_tableros(
        cls,
        params: dict,
        datos_mtf: dict,
        estado_ui: dict | None = None,
    ):
        ss = st.session_state if estado_ui is None else estado_ui
        return super().construir_advisor_y_tableros(
            params=params,
            datos_mtf=datos_mtf,
            estado_ui=ss,
        )

    @classmethod
    def obtener_datos_mtf_con_meta(
        cls,
        params: dict,
        extra_tickers: list[str] | tuple[str, ...] | set[str] | None = None,
    ) -> tuple[dict, dict]:
        tickers_sel = params["tickers"]
        auto_activo = bool(params.get("auto_refresh", True))
        modo_replay = bool(params.get("modo_replay", False))
        horario_extendido = bool(params.get("horario_extendido", False))
        solo_velas_cerradas = bool(
            params.get(
                "solo_velas_cerradas",
                getattr(config, "EVALUAR_SOLO_VELAS_CERRADAS", True),
            )
        )
        intervalo_seg = int(getattr(config, "SYNC_INTERVALO_SEG", 300))
        buffer_seg = int(
            params.get(
                "sync_buffer_seg",
                getattr(config, "SYNC_BUFFER_CIERRE_SEG", 15),
            )
        )
        buffer_seg = max(0, min(buffer_seg, max(0, intervalo_seg - 1)))
        reintento_seg = int(getattr(config, "SYNC_REINTENTO_SEG", 15))
        max_reintentos = int(getattr(config, "SYNC_MAX_REINTENTOS", 3))
        ttl_diario_seg = max(60, int(getattr(config, "TTL_HISTORICO_DIARIO_SEG", 1800)))

        ahora_epoch = time.time()
        ahora_ny = datetime.now(TZ_NY)

        prev_ext = st.session_state.get("_prev_horario_extendido", horario_extendido)
        forzar_por_toggle = bool(
            st.session_state.pop("_forzar_recarga_horario_ext", False)
        )
        if horario_extendido != prev_ext or forzar_por_toggle:
            st.session_state.pop("_mtf_intradia_cache", None)
            st.session_state.pop("_mtf_cache_por_ticker", None)
            st.session_state["_sync_reintentos_slot"] = 0
            st.session_state["_sync_proximo_reintento_ts"] = None
        st.session_state["_prev_horario_extendido"] = horario_extendido

        prev_cerradas = st.session_state.get(
            "_prev_solo_velas_cerradas", solo_velas_cerradas
        )
        if solo_velas_cerradas != prev_cerradas:
            st.session_state.pop("_mtf_intradia_cache", None)
            st.session_state.pop("_mtf_cache_por_ticker", None)
            st.session_state["_sync_reintentos_slot"] = 0
            st.session_state["_sync_proximo_reintento_ts"] = None
        st.session_state["_prev_solo_velas_cerradas"] = solo_velas_cerradas

        slot_actual = calcular_slot_sincronizacion(
            ahora_epoch, intervalo_seg=intervalo_seg, buffer_seg=buffer_seg
        )

        forzar_manual = bool(st.session_state.pop("_forzar_recarga_manual", False))
        if forzar_manual or params.get("forzar_recarga", False):
            params["forzar_recarga"] = False
            st.cache_data.clear()
            st.session_state.pop("_mtf_intradia_cache", None)
            st.session_state.pop("_mtf_diario_cache", None)
            st.session_state.pop("_mtf_cache_por_ticker", None)
            st.session_state["_sync_nonce_manual"] = (
                int(st.session_state.get("_sync_nonce_manual", 0)) + 1
            )
            st.session_state["_sync_reintentos_slot"] = 0
            st.session_state["_sync_proximo_reintento_ts"] = None
            st.session_state["_sync_slot_pausado"] = slot_actual
            # Recarga manual: en este bloque se descarga de Yahoo, sin usar las velas del motor
            st.session_state["_sync_forzado_slot"] = slot_actual

        if auto_activo and not modo_replay:
            slot_sync = slot_actual
            st.session_state["_sync_slot_pausado"] = slot_sync
        else:
            slot_sync = int(st.session_state.get("_sync_slot_pausado", slot_actual))
            st.session_state["_sync_slot_pausado"] = slot_sync

        if st.session_state.get("_sync_slot_reintentos_ref") != slot_sync:
            st.session_state["_sync_slot_reintentos_ref"] = slot_sync
            st.session_state["_sync_reintentos_slot"] = 0
            st.session_state["_sync_proximo_reintento_ts"] = None

        forzar_reintento = bool(st.session_state.pop("_sync_forzar_reintento", False))
        if forzar_reintento and auto_activo and not modo_replay:
            siguiente_intento = min(
                max_reintentos,
                int(st.session_state.get("_sync_reintentos_slot", 0)) + 1,
            )
            st.session_state["_sync_reintentos_slot"] = siguiente_intento
            st.session_state["_sync_proximo_reintento_ts"] = None
            st.session_state.pop("_mtf_intradia_cache", None)

        intento_sync = int(st.session_state.get("_sync_reintentos_slot", 0))
        nonce_manual = int(st.session_state.get("_sync_nonce_manual", 0))

        tickers_tuple = tuple(
            sorted({str(t).strip().upper() for t in tickers_sel if str(t).strip()})
        )
        extras_limpios = [
            str(t).strip().upper() for t in (extra_tickers or []) if str(t).strip()
        ]
        requeridos = list(dict.fromkeys(list(tickers_tuple) + extras_limpios + ["SPY"]))

        # Nivel 1: Caché intradía (5m -> 15m/1h/4h) alineado al slot de cierre
        meta_intradia = (
            str(params["periodo"]),
            slot_sync,
            horario_extendido,
            solo_velas_cerradas,
            intento_sync,
            nonce_manual,
        )
        # Nivel 0: velas que el motor en segundo plano ya descargó para este mismo bloque
        #          (misma configuración y todos los activos): se leen del disco en vez de ir a Yahoo.
        config_desc = [str(params["periodo"]), horario_extendido, solo_velas_cerradas]
        bloque_diario_m = int(ahora_epoch // ttl_diario_seg)
        meta_diario_m = (bloque_diario_m, nonce_manual)
        esperar_motor = False
        if (
            auto_activo
            and not modo_replay
            and intento_sync == 0
            and st.session_state.get("_sync_forzado_slot") != slot_sync
        ):
            paquete_m, esperar_motor = _datos_motor_para(
                slot_sync, config_desc, requeridos, ahora_epoch, intervalo_seg, buffer_seg
            )
            if isinstance(paquete_m, dict):
                cache_prev_i = st.session_state.get("_mtf_intradia_cache")
                if not (isinstance(cache_prev_i, dict) and cache_prev_i.get("meta") == meta_intradia):
                    intra_m = {tk: m for tk, m in (paquete_m.get("intra") or {}).items() if m}
                    st.session_state["_mtf_intradia_cache"] = {
                        "meta": meta_intradia,
                        "data": intra_m,
                        "fallidos": {t for t in paquete_m.get("tickers", []) if t not in intra_m},
                        "descargado_en": float(paquete_m.get("descargado_en") or ahora_epoch),
                        "motor_id": paquete_m.get("id"),
                    }
                cache_prev_d = st.session_state.get("_mtf_diario_cache")
                if paquete_m.get("bloque_diario") == bloque_diario_m and not (
                    isinstance(cache_prev_d, dict) and cache_prev_d.get("meta") == meta_diario_m
                ):
                    diario_m = {tk: m for tk, m in (paquete_m.get("diario") or {}).items() if m}
                    st.session_state["_mtf_diario_cache"] = {
                        "meta": meta_diario_m,
                        "data": diario_m,
                        "fallidos": {t for t in paquete_m.get("tickers", []) if t not in diario_m},
                        "motor_id": paquete_m.get("id"),
                    }

        cache_intra = st.session_state.get("_mtf_intradia_cache")
        if isinstance(cache_intra, dict) and cache_intra.get("meta") == meta_intradia:
            intra_data = dict(cache_intra.get("data", {}))
            intra_fallidos = set(cache_intra.get("fallidos", set()))
            descargado_en_epoch = float(cache_intra.get("descargado_en", ahora_epoch))
        else:
            intra_data = {}
            intra_fallidos = set()
            descargado_en_epoch = ahora_epoch

        faltantes_intra = tuple(
            sorted(
                t for t in requeridos if t not in intra_data and t not in intra_fallidos
            )
        )
        # Descarga en segundo plano: si cambió el bloque (nueva vela) y tenemos los datos del
        # bloque anterior para todos los activos, se siguen mostrando mientras llega la descarga.
        descarga_fondo_pendiente = False
        st.session_state.pop("_descarga_fondo_clave", None)
        if (
            faltantes_intra
            and auto_activo
            and not modo_replay
            and isinstance(cache_intra, dict)
            and isinstance(cache_intra.get("meta"), tuple)
            and len(cache_intra["meta"]) == len(meta_intradia)
        ):
            meta_prev = cache_intra["meta"]
            misma_config = (
                meta_prev[0] == meta_intradia[0]
                and meta_prev[2] == meta_intradia[2]
                and meta_prev[3] == meta_intradia[3]
                and meta_prev[5] == meta_intradia[5]
            )
            datos_prev = cache_intra.get("data", {}) or {}
            fallidos_prev = set(cache_intra.get("fallidos", set()))
            cubre_todo = all((t in datos_prev) or (t in fallidos_prev) for t in requeridos)
            if misma_config and cubre_todo and esperar_motor:
                # El motor está descargando esta vela: se muestra el bloque anterior mientras tanto
                # (sin descargar lo mismo dos veces). Si tarda demasiado, se descarga aquí.
                intra_data = dict(datos_prev)
                intra_fallidos = set(fallidos_prev)
                descargado_en_epoch = float(cache_intra.get("descargado_en", ahora_epoch))
                faltantes_intra = ()
                descarga_fondo_pendiente = True
                st.session_state["_descarga_fondo_clave"] = (
                    "motor",
                    int(slot_sync),
                    tuple(config_desc),
                    tuple(sorted(requeridos)),
                    int(buffer_seg),
                )
            elif misma_config and cubre_todo:
                clave_fondo = (tuple(sorted(requeridos)), meta_intradia)
                listo = _tomar_descarga_intradia_fondo(clave_fondo)
                if isinstance(listo, dict) and listo.get("estado") == "listo":
                    nuevos_fondo = listo.get("data", {}) or {}
                    intra_data = {tk: m for tk, m in nuevos_fondo.items() if m}
                    intra_fallidos = {t for t in requeridos if t not in intra_data}
                    descargado_en_epoch = float(listo.get("ts", ahora_epoch))
                    st.session_state["_mtf_intradia_cache"] = {
                        "meta": meta_intradia,
                        "data": intra_data,
                        "fallidos": intra_fallidos,
                        "descargado_en": descargado_en_epoch,
                    }
                    faltantes_intra = ()
                elif listo is None:
                    # En curso (o recién lanzada): mostrar el bloque anterior mientras tanto
                    _iniciar_descarga_intradia_fondo(
                        clave_fondo,
                        tuple(requeridos),
                        str(params["periodo"]),
                        horario_extendido,
                        solo_velas_cerradas,
                    )
                    intra_data = dict(datos_prev)
                    intra_fallidos = set(fallidos_prev)
                    descargado_en_epoch = float(cache_intra.get("descargado_en", ahora_epoch))
                    faltantes_intra = ()
                    descarga_fondo_pendiente = True
                    st.session_state["_descarga_fondo_clave"] = clave_fondo
                # estado "error": se cae a la descarga normal (bloqueante) de abajo
        if faltantes_intra:
            nuevos_intra, ts_descarga_intra = cargar_intradia_cacheado(
                tickers_tuple=faltantes_intra,
                periodo=params["periodo"],
                slot_sync=slot_sync,
                horario_extendido=horario_extendido,
                solo_velas_cerradas=solo_velas_cerradas,
                intento_sync=intento_sync,
                nonce_manual=nonce_manual,
            )
            descargado_en_epoch = float(ts_descarga_intra)
            if isinstance(nuevos_intra, dict):
                for tk_n, marcos_n in nuevos_intra.items():
                    if marcos_n:
                        intra_data[tk_n] = marcos_n
            for tk_f in faltantes_intra:
                if tk_f not in intra_data or not intra_data[tk_f]:
                    intra_fallidos.add(tk_f)
            st.session_state["_mtf_intradia_cache"] = {
                "meta": meta_intradia,
                "data": intra_data,
                "fallidos": intra_fallidos,
                "descargado_en": descargado_en_epoch,
            }

        # Nivel 2: Caché diario/semanal (1D/1W) separado con TTL extendido
        bloque_diario = int(ahora_epoch // ttl_diario_seg)
        meta_diario = (bloque_diario, nonce_manual)
        cache_diario = st.session_state.get("_mtf_diario_cache")
        if isinstance(cache_diario, dict) and cache_diario.get("meta") == meta_diario:
            diario_data = dict(cache_diario.get("data", {}))
            diario_fallidos = set(cache_diario.get("fallidos", set()))
        else:
            diario_data = {}
            diario_fallidos = set()

        def _sin_1d(tk: str) -> bool:
            return "1D" not in (diario_data.get(tk) or {})

        # Un activo que llegó con 1W pero sin 1D (fallo parcial de Yahoo) también cuenta como faltante:
        # sin 1D no hay niveles de ayer/semana/mes ni análisis en 1D.
        faltantes_diario = tuple(
            sorted(t for t in requeridos if _sin_1d(t) and t not in diario_fallidos)
        )
        if faltantes_diario:
            pedir = faltantes_diario
            for _intento in range(2):  # el 2º intento solo con los que siguen sin 1D (otra clave de caché)
                nuevos_diario, _ = cargar_diario_semanal_cacheado(
                    tickers_tuple=pedir,
                    bloque_diario=bloque_diario,
                    nonce_manual=nonce_manual,
                )
                if isinstance(nuevos_diario, dict):
                    for tk_n, marcos_n in nuevos_diario.items():
                        if marcos_n:
                            diario_data[tk_n] = {**(diario_data.get(tk_n) or {}), **marcos_n}
                pedir = tuple(t for t in pedir if _sin_1d(t))
                # Si no faltaba ninguno o faltan todos (la misma petición daría el mismo resultado en caché).
                if not pedir or pedir == faltantes_diario:
                    break
            for tk_f in faltantes_diario:
                if _sin_1d(tk_f):
                    diario_fallidos.add(tk_f)
            st.session_state["_mtf_diario_cache"] = {
                "meta": meta_diario,
                "data": diario_data,
                "fallidos": diario_fallidos,
            }

        datos_mtf: dict[str, dict[str, pd.DataFrame]] = {}
        for tk in requeridos:
            combinado: dict[str, pd.DataFrame] = {}
            if tk in intra_data and isinstance(intra_data[tk], dict):
                combinado.update(intra_data[tk])
            if tk in diario_data and isinstance(diario_data[tk], dict):
                combinado.update(diario_data[tk])
            if combinado:
                datos_mtf[tk] = combinado

        marco_activo = params["marco"]
        frescura = evaluar_frescura_datos(
            datos_mtf=datos_mtf,
            marco_activo=marco_activo,
            ahora_ny=ahora_ny,
            incluir_extendido=horario_extendido,
            buffer_seg=buffer_seg,
        )

        prox_cierre_ts = proximo_cierre_epoch(
            ahora_epoch, intervalo_seg=intervalo_seg, buffer_seg=buffer_seg
        )
        requiere_reintento = (
            auto_activo
            and not modo_replay
            and not descarga_fondo_pendiente
            and (frescura["datos_retrasados"] or not datos_mtf)
            and intento_sync < max_reintentos
        )
        if requiere_reintento:
            prox_reint_actual = st.session_state.get("_sync_proximo_reintento_ts")
            if prox_reint_actual is None or float(prox_reint_actual) <= ahora_epoch:
                candidato_reint = ahora_epoch + reintento_seg
                if candidato_reint < (prox_cierre_ts - 2.0):
                    st.session_state["_sync_proximo_reintento_ts"] = candidato_reint
                else:
                    st.session_state["_sync_proximo_reintento_ts"] = None
        else:
            st.session_state["_sync_proximo_reintento_ts"] = None

        # Velas idénticas a las que usó el motor (permite reutilizar su Cuadro ya evaluado)
        motor_datos_id = None
        c_i = st.session_state.get("_mtf_intradia_cache")
        c_d = st.session_state.get("_mtf_diario_cache")
        if (
            not descarga_fondo_pendiente
            and isinstance(c_i, dict)
            and isinstance(c_d, dict)
            and c_i.get("meta") == meta_intradia
            and c_i.get("motor_id")
            and c_i.get("motor_id") == c_d.get("motor_id")
        ):
            paq_ok = _paquete_motor(str(c_i["motor_id"]))
            if isinstance(paq_ok, dict) and sorted(paq_ok.get("tickers") or []) == sorted(requeridos):
                motor_datos_id = c_i["motor_id"]

        sync_meta = {
            "motor_datos_id": motor_datos_id,
            "ultima_vela_spy": frescura["etiqueta_ultima_vela"],
            "descargado_en_epoch": descargado_en_epoch,
            "slot_sync": slot_sync,
            "intervalo_seg": intervalo_seg,
            "buffer_seg": buffer_seg,
            "intento_sync": intento_sync,
            "max_reintentos": max_reintentos,
            "proximo_reintento_ts": st.session_state.get("_sync_proximo_reintento_ts"),
            "proximo_cierre_ts": prox_cierre_ts,
            "frescura": frescura,
            "solo_velas_cerradas": solo_velas_cerradas,
            "descarga_fondo_pendiente": descarga_fondo_pendiente,
        }
        return datos_mtf, sync_meta

    @classmethod
    def obtener_datos_mtf(cls, params: dict) -> tuple[dict, str]:
        datos_mtf, sync_meta = cls.obtener_datos_mtf_con_meta(params)
        return datos_mtf, str(sync_meta.get("ultima_vela_spy", "-"))
