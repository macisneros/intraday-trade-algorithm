import json
import time
import numpy as np
import pandas as pd
import streamlit as st
from advisor.calibracion_probabilidad import (
    CalibradorProbabilidad,
    formatear_etiqueta_r,
    formatear_metodo_sl_corto,
    normalizar_multiplo_r,
    normalizar_sl_cfg_calibracion,
    resolver_config_r_calibracion,
)
from stop_loss_calculator import METODOS_SL_VALIDOS, normalizar_metodo_sl
from signal_history import (
    SignalHistoryManager,
    _ETIQUETAS_MODO_MACRO,
    _ETIQUETAS_SESGO_MACRO,
)
from ui.charts_view import IntradayChartsView
from ui.sidebar_helpers import (
    expander_persistente,
    preparar_paginacion,
    render_barra_paginacion,
)
from ui.table_controls import (
    aplicar_orden_tabla,
    contenedor_sin_orden_cabecera,
    evaluar_filtros_tabla,
    render_controles_tabla,
)
from ui import tareas_fondo
from ui.ticker_cache import render_barra_guardar_cache_tabla

_HIST_EDITOR_BASE_FREEZE = True
_TAB_HISTORIAL_REV = 10


def _rerun_app() -> None:
    try:
        st.rerun(scope="app")
    except TypeError:
        st.rerun()


def _fmt_num(val, plantilla: str) -> str:
    try:
        num = float(val)
        if np.isfinite(num):
            return plantilla.format(num)
    except (TypeError, ValueError):
        pass
    return "-"


def _clave_fila(fila: pd.Series) -> tuple[str, str, str, str]:
    return (
        str(fila.get("fecha_ny", "")).strip(),
        str(fila.get("marco", "")).strip(),
        str(fila.get("ticker", "")).strip().upper(),
        str(fila.get("veredicto", "")).strip().upper(),
    )


def _auto_guardar_edicion_cb(editor_key: str) -> None:
    """Persiste al instante cambios de Operada y Nota cuando el usuario edita una celda."""
    estado_ed = st.session_state.get(editor_key)
    ids_mostrados = st.session_state.get(f"_ids_{editor_key}", [])
    if not isinstance(estado_ed, dict) or not ids_mostrados:
        return
    edited_rows = estado_ed.get("edited_rows", {})
    if not isinstance(edited_rows, dict) or not edited_rows:
        return

    cambios_por_id: dict[str, dict] = {}
    for pos_raw, cambios in edited_rows.items():
        if not isinstance(cambios, dict):
            continue
        try:
            pos = int(pos_raw)
        except (TypeError, ValueError):
            continue
        if 0 <= pos < len(ids_mostrados):
            relevantes = {}
            if "operada" in cambios:
                relevantes["operada"] = bool(cambios["operada"])
            if "nota" in cambios:
                relevantes["nota"] = "" if cambios["nota"] is None else str(cambios["nota"])
            if relevantes:
                cambios_por_id[ids_mostrados[pos]] = relevantes

    if not cambios_por_id:
        return

    # Leer-modificar-escribir bajo bloqueo: el motor en segundo plano puede estar grabando a la vez
    bloqueo = getattr(SignalHistoryManager, "bloqueo_historial", None)
    if bloqueo is None:
        _aplicar_cambios_editor_por_id(cambios_por_id)
        return
    with bloqueo():
        _aplicar_cambios_editor_por_id(cambios_por_id)


_MAX_ENTRADAS_CACHE_CAL = 10


def _recortar_cache(mapa: dict, maximo: int = _MAX_ENTRADAS_CACHE_CAL) -> None:
    """Deja solo las `maximo` entradas más recientes (los dict conservan el orden de inserción)."""
    while len(mapa) > maximo:
        mapa.pop(next(iter(mapa)))


def _firma_df(df: pd.DataFrame) -> tuple:
    """Huella del contenido de un DataFrame (cambia si cambia cualquier celda)."""
    return (
        tuple(map(str, df.columns)),
        len(df),
        int(pd.util.hash_pandas_object(df.astype(str), index=True).sum()),
    )


def _firma_velas(datos_mtf, tickers) -> tuple:
    """Huella barata de las velas de esos activos: objeto, nº de velas y última vela de cada marco."""
    partes = []
    for tk in sorted({str(t) for t in tickers}):
        marcos = (datos_mtf or {}).get(tk) or {}
        for marco in sorted(marcos):
            df_m = marcos[marco]
            if isinstance(df_m, pd.DataFrame):
                ult = df_m.index[-1] if len(df_m) else None
                partes.append((tk, marco, id(df_m), len(df_m), str(ult)))
    return tuple(partes)


def _evaluar_historial_cacheado(df_hist: pd.DataFrame, datos_mtf) -> pd.DataFrame:
    """`evaluar_historial_con_datos` reutilizando el resultado si no cambió ni el historial ni las velas
    (se recalcula como mucho cada minuto, por si el resultado depende de la hora)."""
    try:
        clave = (
            _firma_df(df_hist),
            _firma_velas(datos_mtf, df_hist["ticker"].unique() if "ticker" in df_hist.columns else []),
            int(time.time() // 60),
        )
    except Exception:
        clave = None
    previo = st.session_state.get("_cache_eval_historial")
    if clave is not None and isinstance(previo, tuple) and previo[0] == clave:
        return previo[1].copy()
    res = SignalHistoryManager.evaluar_historial_con_datos(df_hist, datos_mtf, persistir_resueltas=True)
    if clave is not None:
        st.session_state["_cache_eval_historial"] = (clave, res)
    return res.copy()


def _entrenar_calibrador_cacheado(df_comb: pd.DataFrame, **kwargs):
    """`CalibradorProbabilidad.entrenar_desde_df` reutilizando el modelo si los datos y ajustes son iguales."""
    try:
        clave = (_firma_df(df_comb), tuple(sorted((k, str(v)) for k, v in kwargs.items())))
    except Exception:
        clave = None
    mapa = st.session_state.setdefault("_cache_modelos_calibrador", {})
    if clave is not None and clave in mapa:
        return mapa[clave]
    modelo = CalibradorProbabilidad.entrenar_desde_df(df_comb, **kwargs)
    if clave is not None:
        mapa[clave] = modelo
        _recortar_cache(mapa, 4)
    return modelo


def _aplicar_cambios_editor_por_id(cambios_por_id: dict) -> None:
    # Leer, modificar y guardar bajo el bloqueo del historial: así no se pisan señales grabadas a la vez.
    with SignalHistoryManager.bloqueo_historial():
        _aplicar_cambios_editor_por_id_sin_lock(cambios_por_id)


def _aplicar_cambios_editor_por_id_sin_lock(cambios_por_id: dict) -> None:
    df_hist = SignalHistoryManager.cargar_historial(estricto=True)
    if df_hist.empty:
        return

    hubo_cambio = False
    for idx_h, fila_h in df_hist.iterrows():
        sid = fila_h["id"]
        if sid in cambios_por_id:
            datos_c = cambios_por_id[sid]
            if "operada" in datos_c and bool(df_hist.at[idx_h, "operada"]) != datos_c["operada"]:
                df_hist.at[idx_h, "operada"] = datos_c["operada"]
                hubo_cambio = True
            if "nota" in datos_c and str(df_hist.at[idx_h, "nota"]) != datos_c["nota"]:
                df_hist.at[idx_h, "nota"] = datos_c["nota"]
                hubo_cambio = True

    if hubo_cambio:
        SignalHistoryManager.guardar_historial(df_hist)


class TabHistorialView:
    """Renderiza la pestaña 4️⃣ Historial de Señales (sin campos de gestión de capital)."""

    @staticmethod
    @st.fragment(run_every=2)
    def _render_espera_calibracion_fondo(clave_bg) -> None:
        """Aviso mientras la muestra de velas se calcula por detrás; refresca la app al terminar."""
        if tareas_fondo.estado(clave_bg) != "en_curso":
            try:
                st.rerun(scope="app")
            except TypeError:
                st.rerun()
            return
        st.caption(
            "⏳ Calculando la muestra de velas en segundo plano… "
            "Mientras tanto se muestra la última muestra disponible; la gráfica se actualizará sola."
        )

    @staticmethod
    def _resumen_por_setup(df_eval: pd.DataFrame) -> pd.DataFrame:
        filas = []
        for setup_val, grp in df_eval.groupby("setup", dropna=False):
            etq = str(setup_val or "-").strip() or "-"
            evaluadas = grp[grp["estado"].isin(["A favor", "En contra", "Plano"])]
            n_eval = len(evaluadas)
            n_fav = int((evaluadas["estado"] == "A favor").sum()) if n_eval > 0 else 0
            pct_fav = (n_fav / n_eval * 100.0) if n_eval > 0 else np.nan
            s_var = pd.to_numeric(evaluadas["var_pct"], errors="coerce").dropna()
            s_mfe = pd.to_numeric(evaluadas["max_favor_pct"], errors="coerce").dropna()
            s_mae = pd.to_numeric(evaluadas["max_contra_pct"], errors="coerce").dropna()
            var_prom = float(s_var.mean()) if not s_var.empty else np.nan
            mfe_prom = float(s_mfe.mean()) if not s_mfe.empty else np.nan
            mae_prom = float(s_mae.mean()) if not s_mae.empty else np.nan
            filas.append(
                {
                    "Setup": etq,
                    "Señales": int(len(grp)),
                    "A favor (%)": _fmt_num(pct_fav, "{:.1f}%"),
                    "Var % prom.": _fmt_num(var_prom, "{:+.2f}%"),
                    "Máx. a favor prom.": _fmt_num(mfe_prom, "+{:.2f}%"),
                    "Máx. en contra prom.": _fmt_num(mae_prom, "-{:.2f}%"),
                }
            )
        return pd.DataFrame(filas).sort_values("Señales", ascending=False).reset_index(drop=True)

    _OPC_CFG_R_PLACEHOLDER = "__elegir__"

    @staticmethod
    def _formatear_cfg_r_grabada(cfg: dict) -> str:
        """Etiqueta legible de una configuración de 1R grabada (solo los parámetros que usa su método)."""
        metodo = str(cfg.get("metodo_sl", "-"))
        if cfg.get("_solo_metodo"):
            return f"{metodo} (parámetros no grabados)"

        def _piso() -> str:
            return f"Piso {float(cfg.get('piso_sl_pct', 0)):g}{cfg.get('tipo_piso_sl', '%')}"

        partes = [metodo]
        if metodo == "ATR + Piso mínimo":
            partes += [f"ATR×{float(cfg.get('mult_atr_sl', 0)):g}", _piso()]
        elif metodo == "Porcentaje fijo del precio":
            partes += [f"SL {float(cfg.get('sl_pct_fijo', 0)):g}%"]
        elif metodo == "Estructura reciente":
            partes += [f"Lookback {int(cfg.get('lookback_estructura_sl', 0))}", _piso()]
        elif metodo == "Rango de velas / canal":
            partes += [
                f"Lookback {int(cfg.get('lookback_estructura_sl', 0))}",
                f"Rango×{float(cfg.get('mult_rango_sl', 0)):g}",
                _piso(),
            ]
        elif metodo == "Rango ORB":
            partes += [f"ORB×{float(cfg.get('mult_rango_sl', 0)):g}", _piso()]
        elif metodo == "Bandas de volatilidad":
            partes += [_piso()]
        partes.append(f"Delta {float(cfg.get('delta_sl_valor', 0)):g}{cfg.get('tipo_delta_sl', '%')}")
        return " · ".join(partes)

    @staticmethod
    def _configs_r_grabadas() -> tuple[dict[str, dict], dict[str, int]]:
        """Configuraciones de 1R distintas encontradas en el historial grabado → ({clave_json: cfg}, {clave_json: n})."""
        # Se recalcula solo si el historial cambió (cada guardado cambia su huella).
        huella = SignalHistoryManager.huella_historial()
        previo = st.session_state.get("_cache_configs_r_grabadas")
        if huella is not None and isinstance(previo, tuple) and previo[0] == huella:
            return dict(previo[1][0]), dict(previo[1][1])
        res = TabHistorialView._configs_r_grabadas_sin_cache()
        if huella is not None:
            st.session_state["_cache_configs_r_grabadas"] = (huella, res)
        return dict(res[0]), dict(res[1])

    @staticmethod
    def _configs_r_grabadas_sin_cache() -> tuple[dict[str, dict], dict[str, int]]:
        cfgs: dict[str, dict] = {}
        conteo: dict[str, int] = {}
        try:
            df_h = SignalHistoryManager.cargar_historial()
        except Exception:
            return cfgs, conteo
        if not isinstance(df_h, pd.DataFrame) or df_h.empty:
            return cfgs, conteo
        for _, fila in df_h.iterrows():
            cfg: dict | None = None
            snap_raw = str(fila.get("config_snapshot", "") or "").strip()
            if snap_raw:
                try:
                    snap_obj = json.loads(snap_raw)
                    cfg_r_raw = snap_obj.get("config_r") if isinstance(snap_obj, dict) else None
                    if isinstance(cfg_r_raw, dict) and cfg_r_raw.get("metodo_sl"):
                        cfg = normalizar_sl_cfg_calibracion(cfg_r_raw)
                        cfg.pop("delta_sl_pct", None)
                except Exception:
                    cfg = None
            if cfg is None:
                metodo_txt = str(fila.get("metodo_r", "") or "").strip()
                if not metodo_txt:
                    continue
                cfg = {"metodo_sl": normalizar_metodo_sl(metodo_txt), "_solo_metodo": True}
            clave = json.dumps(cfg, sort_keys=True, ensure_ascii=False)
            cfgs[clave] = cfg
            conteo[clave] = conteo.get(clave, 0) + 1
        return cfgs, conteo

    @staticmethod
    def _aplicar_cfg_r_grabada(cfgs: dict[str, dict]) -> None:
        """Callback: vuelca la configuración de 1R elegida en los controles del menú."""
        clave = st.session_state.get("cal_cfg_r_grabada_sel")
        cfg = cfgs.get(clave) if isinstance(clave, str) else None
        if isinstance(cfg, dict):
            st.session_state["cal_metodo_sl_select"] = normalizar_metodo_sl(cfg.get("metodo_sl"))
            if not cfg.get("_solo_metodo"):
                st.session_state["cal_slider_mult_atr_sl"] = float(cfg["mult_atr_sl"])
                st.session_state["cal_piso_sl_valor"] = float(cfg["piso_sl_pct"])
                st.session_state["cal_tipo_piso_sl"] = str(cfg["tipo_piso_sl"])
                st.session_state["cal_slider_sl_pct_fijo"] = float(cfg["sl_pct_fijo"])
                st.session_state["cal_slider_lookback_estructura_sl"] = int(cfg["lookback_estructura_sl"])
                st.session_state["cal_slider_mult_rango_sl"] = float(cfg["mult_rango_sl"])
                st.session_state["cal_delta_sl_valor"] = float(cfg["delta_sl_valor"])
                st.session_state["cal_tipo_delta_sl"] = str(cfg["tipo_delta_sl"])
        st.session_state["cal_cfg_r_grabada_sel"] = TabHistorialView._OPC_CFG_R_PLACEHOLDER

    @staticmethod
    def _render_menu_sl_calibracion(
        params: dict | None,
        *,
        gestion_riesgo_activa: bool,
        contenedor_cfg_r=None,
    ) -> dict:
        """Renderiza el menú de Stop Loss (1R) usado cuando Gestión de Riesgo está desactivada."""
        p = params if isinstance(params, dict) else {}
        mem_sl = normalizar_sl_cfg_calibracion(
            st.session_state.get("mem_sl_cfg_calibracion", p.get("sl_cfg_calibracion"))
        )

        # Inicializar claves de widgets desde la memoria persistente si faltan (ej. tras GC de Streamlit)
        if "cal_metodo_sl_select" not in st.session_state:
            st.session_state["cal_metodo_sl_select"] = mem_sl["metodo_sl"]
        else:
            st.session_state["cal_metodo_sl_select"] = normalizar_metodo_sl(
                st.session_state["cal_metodo_sl_select"]
            )
        if "cal_slider_mult_atr_sl" not in st.session_state:
            st.session_state["cal_slider_mult_atr_sl"] = float(mem_sl["mult_atr_sl"])
        if "cal_piso_sl_valor" not in st.session_state:
            st.session_state["cal_piso_sl_valor"] = float(mem_sl["piso_sl_pct"])
        if "cal_tipo_piso_sl" not in st.session_state:
            st.session_state["cal_tipo_piso_sl"] = str(mem_sl["tipo_piso_sl"])
        if "cal_slider_sl_pct_fijo" not in st.session_state:
            st.session_state["cal_slider_sl_pct_fijo"] = float(mem_sl["sl_pct_fijo"])
        if "cal_slider_lookback_estructura_sl" not in st.session_state:
            st.session_state["cal_slider_lookback_estructura_sl"] = int(
                mem_sl["lookback_estructura_sl"]
            )
        if "cal_slider_mult_rango_sl" not in st.session_state:
            st.session_state["cal_slider_mult_rango_sl"] = float(mem_sl["mult_rango_sl"])
        if "cal_delta_sl_valor" not in st.session_state:
            st.session_state["cal_delta_sl_valor"] = float(mem_sl["delta_sl_valor"])
        if "cal_tipo_delta_sl" not in st.session_state:
            st.session_state["cal_tipo_delta_sl"] = str(mem_sl["tipo_delta_sl"])

        deshab = bool(gestion_riesgo_activa)
        cfgs_r_grab, conteo_r_grab = TabHistorialView._configs_r_grabadas()
        cfg_r_actual = normalizar_sl_cfg_calibracion(
            {
                "metodo_sl": st.session_state.get("cal_metodo_sl_select"),
                "mult_atr_sl": st.session_state.get("cal_slider_mult_atr_sl"),
                "piso_sl_pct": st.session_state.get("cal_piso_sl_valor"),
                "tipo_piso_sl": st.session_state.get("cal_tipo_piso_sl"),
                "sl_pct_fijo": st.session_state.get("cal_slider_sl_pct_fijo"),
                "lookback_estructura_sl": st.session_state.get("cal_slider_lookback_estructura_sl"),
                "mult_rango_sl": st.session_state.get("cal_slider_mult_rango_sl"),
                "delta_sl_valor": st.session_state.get("cal_delta_sl_valor"),
                "tipo_delta_sl": st.session_state.get("cal_tipo_delta_sl"),
            }
        )
        cfg_r_actual.pop("delta_sl_pct", None)
        clave_r_actual = json.dumps(cfg_r_actual, sort_keys=True, ensure_ascii=False)
        opciones_cfg_r = [TabHistorialView._OPC_CFG_R_PLACEHOLDER] + sorted(
            cfgs_r_grab, key=lambda k: (-conteo_r_grab.get(k, 0), k)
        )
        if st.session_state.get("cal_cfg_r_grabada_sel") not in opciones_cfg_r:
            st.session_state["cal_cfg_r_grabada_sel"] = TabHistorialView._OPC_CFG_R_PLACEHOLDER

        def _fmt_cfg_r(op: str) -> str:
            if op == TabHistorialView._OPC_CFG_R_PLACEHOLDER:
                return (
                    f"— Elegir una configuración grabada ({len(cfgs_r_grab)} disponible(s)) —"
                    if cfgs_r_grab
                    else "— Aún no hay configuraciones de 1R grabadas —"
                )
            cfg_op = cfgs_r_grab.get(op, {})
            marca = " · ✅ = actual" if op == clave_r_actual else ""
            return (
                f"{TabHistorialView._formatear_cfg_r_grabada(cfg_op)}  —  "
                f"{conteo_r_grab.get(op, 0)} señal(es){marca}"
            )

        (contenedor_cfg_r if contenedor_cfg_r is not None else st).selectbox(
            "Configuración de 1R grabada:",
            options=opciones_cfg_r,
            format_func=_fmt_cfg_r,
            key="cal_cfg_r_grabada_sel",
            disabled=deshab or not cfgs_r_grab,
            on_change=TabHistorialView._aplicar_cfg_r_grabada,
            args=(cfgs_r_grab,),
            help=(
                "Configuraciones de cálculo de 1R (método de Stop Loss y sus parámetros) con las que se grabaron "
                "tus señales. Al elegir una, se cargan en los controles de abajo para que la calibración use "
                "exactamente esa configuración. Las señales grabadas antes de esta versión solo guardaron el "
                "nombre del método (se indica 'parámetros no grabados') y al elegirlas solo se cambia el método."
            ),
        )

        with expander_persistente(
            "📏 Configuración de 1R (Método de Stop Loss sin Gestión de Riesgo)",
            key="exp_cal_config_1r",
            short_id="c1r",
            default_expanded=not deshab,
        ):
            if deshab:
                st.caption(
                    "💼 Gestión de Riesgo está activa: **1R** usa el Stop Loss de la barra lateral. "
                    "Desactívala para personalizar **1R** aquí."
                )

            metodo_sl = st.selectbox(
                "Método de Stop Loss",
                options=list(METODOS_SL_VALIDOS),
                disabled=deshab,
                key="cal_metodo_sl_select",
                help="Fórmula usada para calcular 1R en Prob. Éxito, Calibración y Espacio cuando Gestión de Riesgo está desactivada.",
            )

            mult_atr_sl = float(st.session_state["cal_slider_mult_atr_sl"])
            piso_sl_pct = float(st.session_state["cal_piso_sl_valor"])
            tipo_piso_sl = str(st.session_state["cal_tipo_piso_sl"])
            sl_pct_fijo = float(st.session_state["cal_slider_sl_pct_fijo"])
            lookback_estructura_sl = int(st.session_state["cal_slider_lookback_estructura_sl"])
            mult_rango_sl = float(st.session_state["cal_slider_mult_rango_sl"])

            def _render_piso_cal() -> tuple[float, str]:
                c_num, c_tipo = st.columns([3, 1])
                tipo_act = str(st.session_state.get("cal_tipo_piso_sl", "%"))
                etq_piso = (
                    "Piso Mínimo SL (%)"
                    if tipo_act == "%"
                    else "Piso Mínimo SL ($)"
                )
                with c_num:
                    val_p = st.number_input(
                        etq_piso,
                        min_value=0.0,
                        max_value=10000.0,
                        step=0.05 if tipo_act == "%" else 0.10,
                        format="%.2f",
                        disabled=deshab,
                        key="cal_piso_sl_valor",
                        help="Piso mínimo aplicado a la distancia del Stop Loss (1R) en porcentaje (%) o monto fijo ($).",
                    )
                with c_tipo:
                    tipo_p = st.selectbox(
                        "Tipo",
                        options=["%", "$"],
                        disabled=deshab,
                        key="cal_tipo_piso_sl",
                        label_visibility="visible",
                    )
                return float(val_p), str(tipo_p)

            if metodo_sl == "ATR + Piso mínimo":
                mult_atr_sl = st.slider(
                    "Multiplicador ATR (SL)",
                    min_value=0.25,
                    max_value=6.00,
                    step=0.05,
                    disabled=deshab,
                    key="cal_slider_mult_atr_sl",
                )
                piso_sl_pct, tipo_piso_sl = _render_piso_cal()
            elif metodo_sl == "Porcentaje fijo del precio":
                sl_pct_fijo = st.slider(
                    "Distancia Fija SL (%)",
                    min_value=0.05,
                    max_value=10.00,
                    step=0.05,
                    disabled=deshab,
                    key="cal_slider_sl_pct_fijo",
                )
            elif metodo_sl in ("Estructura reciente", "Rango de velas / canal"):
                lookback_val = st.slider(
                    "Velas de Referencia (Lookback)",
                    min_value=5,
                    max_value=100,
                    step=1,
                    disabled=deshab,
                    key="cal_slider_lookback_estructura_sl",
                )
                lookback_estructura_sl = int(round(float(lookback_val)))
                if metodo_sl == "Rango de velas / canal":
                    mult_rango_sl = st.slider(
                        "Multiplicador de Rango",
                        min_value=0.25,
                        max_value=4.00,
                        step=0.05,
                        disabled=deshab,
                        key="cal_slider_mult_rango_sl",
                    )
                piso_sl_pct, tipo_piso_sl = _render_piso_cal()
            elif metodo_sl == "Rango ORB":
                mult_rango_sl = st.slider(
                    "Multiplicador Rango ORB",
                    min_value=0.25,
                    max_value=4.00,
                    step=0.05,
                    disabled=deshab,
                    key="cal_slider_mult_rango_sl",
                )
                piso_sl_pct, tipo_piso_sl = _render_piso_cal()
            elif metodo_sl == "Bandas de volatilidad":
                piso_sl_pct, tipo_piso_sl = _render_piso_cal()

            col_d_num, col_d_tipo = st.columns([3, 1])
            with col_d_num:
                delta_sl_valor = st.number_input(
                    "Delta de Seguridad SL",
                    min_value=0.0,
                    max_value=10000.0,
                    step=0.05 if st.session_state.get("cal_tipo_delta_sl", "%") == "%" else 0.10,
                    format="%.2f",
                    disabled=deshab,
                    key="cal_delta_sl_valor",
                    help="Margen extra sumado a la distancia base de 1R, en porcentaje (%) o monto fijo ($).",
                )
            with col_d_tipo:
                tipo_delta_sl = st.selectbox(
                    "Tipo",
                    options=["%", "$"],
                    disabled=deshab,
                    key="cal_tipo_delta_sl",
                    label_visibility="visible",
                )

        sl_cfg_cal = normalizar_sl_cfg_calibracion(
            {
                "metodo_sl": metodo_sl,
                "mult_atr_sl": float(mult_atr_sl),
                "piso_sl_pct": float(piso_sl_pct),
                "tipo_piso_sl": str(tipo_piso_sl),
                "sl_pct_fijo": float(sl_pct_fijo),
                "lookback_estructura_sl": int(lookback_estructura_sl),
                "mult_rango_sl": float(mult_rango_sl),
                "delta_sl_valor": float(delta_sl_valor),
                "tipo_delta_sl": str(tipo_delta_sl),
            }
        )
        if not deshab:
            st.session_state["mem_sl_cfg_calibracion"] = dict(sl_cfg_cal)
            sig_sl_save = json.dumps(sl_cfg_cal, sort_keys=True)
            if (
                isinstance(params, dict)
                and st.session_state.get("_ultimo_sl_cfg_cal_guardado") != sig_sl_save
            ):
                try:
                    from ui.state_manager import IntradayStateManager

                    IntradayStateManager.guardar_configuracion(
                        {**params, "sl_cfg_calibracion": sl_cfg_cal}
                    )
                    st.session_state["_ultimo_sl_cfg_cal_guardado"] = sig_sl_save
                except Exception:
                    pass
        return sl_cfg_cal

    @staticmethod
    def _render_calibracion_probabilidad(
        df_eval_hist: pd.DataFrame | None,
        datos_mtf: dict | None,
        marco_activo: str,
        advisor_activo=None,
        params: dict | None = None,
    ) -> None:
        cfg_r_base = resolver_config_r_calibracion(params)
        sig_rr_base = cfg_r_base["sig_sync_rr"]
        if not cfg_r_base["gestion_riesgo_activa"]:
            _mem_r_off = normalizar_multiplo_r(
                st.session_state.get(
                    "mem_calibracion_objetivo_r",
                    cfg_r_base["objetivo_r_base"],
                ),
                default=1.0,
            )
            if (
                "calibracion_objetivo_r" not in st.session_state
                or st.session_state.get("_cal_sync_rr_base_sig") != sig_rr_base
            ):
                st.session_state["calibracion_objetivo_r"] = float(_mem_r_off)
                st.session_state["_cal_sync_rr_base_sig"] = sig_rr_base
            else:
                st.session_state["calibracion_objetivo_r"] = normalizar_multiplo_r(
                    st.session_state["calibracion_objetivo_r"],
                    default=_mem_r_off,
                )
        elif (
            "calibracion_objetivo_r" not in st.session_state
            or st.session_state.get("_cal_sync_rr_base_sig") != sig_rr_base
        ):
            st.session_state["calibracion_objetivo_r"] = float(cfg_r_base["objetivo_r_base"])
            st.session_state["_cal_sync_rr_base_sig"] = sig_rr_base
        else:
            st.session_state["calibracion_objetivo_r"] = normalizar_multiplo_r(
                st.session_state["calibracion_objetivo_r"],
                default=float(cfg_r_base["objetivo_r_base"]),
            )

        etq_r_preview = formatear_etiqueta_r(st.session_state["calibracion_objetivo_r"])
        st.markdown(
            f"#### 🎯 Probabilidad Calibrada (Confluencia → {etq_r_preview} antes de -1R)"
        )

        cc1, cc_r, cc2, cc3 = st.columns([1.65, 0.95, 1.0, 1.25], vertical_alignment="bottom")
        _opciones_fuente_cal = [
            "Historial grabado + velas actuales (recomendado)",
            "Solo historial grabado (CSV)",
        ]
        if st.session_state.get("calibracion_fuente_sel") not in (None, *_opciones_fuente_cal):
            st.session_state["calibracion_fuente_sel"] = _opciones_fuente_cal[0]
        fuente_sel = cc1.selectbox(
            "Fuente de calibración:",
            options=_opciones_fuente_cal,
            key="calibracion_fuente_sel",
            help=(
                "• **Historial grabado + velas actuales**: suma tus señales grabadas y una simulación sobre las velas "
                "descargadas (mucha muestra rápido; ideal para comparar configuraciones).\n\n"
                "• **Solo historial grabado (CSV)**: todas tus señales grabadas, en vivo y retrospectivas (Replay)."
            ),
        )
        objetivo_r_sel = float(
            cc_r.number_input(
                "Objetivo (+R):",
                min_value=0.5,
                max_value=10.0,
                step=0.5,
                format="%.1f",
                key="calibracion_objetivo_r",
                help=(
                    "Múltiplo objetivo de R a alcanzar antes de -1R (pasos de 0.5R: 0.5R, 1R, 1.5R, 2R...). "
                    "Con Gestión de Riesgo activa toma por defecto tu Ratio R:R; "
                    "si Gestión de Riesgo está desactivada, este valor se usa directamente como +R "
                    "en la columna Prob. Éxito (y Espacio), con 1R calculado con ATR + Piso mínimo."
                ),
            )
        )
        if not cfg_r_base["gestion_riesgo_activa"]:
            st.session_state["mem_calibracion_objetivo_r"] = float(objetivo_r_sel)
            if (
                isinstance(params, dict)
                and st.session_state.get("_ultimo_obj_r_cal_guardado") != float(objetivo_r_sel)
            ):
                try:
                    from ui.state_manager import IntradayStateManager

                    IntradayStateManager.guardar_configuracion(
                        {**params, "objetivo_r_calibracion": float(objetivo_r_sel)}
                    )
                    st.session_state["_ultimo_obj_r_cal_guardado"] = float(objetivo_r_sel)
                except Exception:
                    pass
        filtrar_marco = cc2.checkbox(
            f"Solo marco {marco_activo}",
            value=True,
            key="calibracion_solo_marco_activo",
        )

        # Selector de Ajustes Avanzados grabados para elegir la muestra de calibración.
        _OPC_AV_ACTUAL = "__actual__"
        av_actual_txt = ""
        try:
            av_actual_txt = str(
                SignalHistoryManager.construir_snapshot_config(params or {}, marco=marco_activo)[1] or ""
            ).strip() if params else ""
        except Exception:
            av_actual_txt = ""
        conteo_av: dict[str, int] = {}
        if isinstance(df_eval_hist, pd.DataFrame) and "ajustes_avanzados" in df_eval_hist.columns:
            df_av_src = df_eval_hist
            if filtrar_marco and "marco" in df_av_src.columns:
                df_av_src = df_av_src[df_av_src["marco"].astype(str).str.strip() == str(marco_activo)]
            for v_av in df_av_src["ajustes_avanzados"].fillna("").astype(str):
                v_av = v_av.strip()
                if v_av:
                    conteo_av[v_av] = conteo_av.get(v_av, 0) + 1
        opciones_av = [_OPC_AV_ACTUAL] + sorted(conteo_av, key=lambda s: (-conteo_av[s], s))
        if st.session_state.get("calibracion_ajustes_sel") not in opciones_av:
            st.session_state["calibracion_ajustes_sel"] = _OPC_AV_ACTUAL

        def _fmt_opc_av(op: str) -> str:
            if op == _OPC_AV_ACTUAL:
                n_act = conteo_av.get(av_actual_txt, 0)
                return f"⚙️ Configuración actual ({n_act} señal(es) grabada(s))"
            marca = " · ✅ = actual" if op == av_actual_txt else ""
            return f"{op}  —  {conteo_av.get(op, 0)} señal(es){marca}"

        # Los tres selectores de la muestra (Ajustes · Activo · Configuración de 1R) en una sola fila
        col_sel_av, col_sel_act, col_sel_ver, col_sel_cfg_r = st.columns(4)
        ajustes_sel = col_sel_av.selectbox(
            "Ajustes Avanzados de la muestra:",
            options=opciones_av,
            format_func=_fmt_opc_av,
            key="calibracion_ajustes_sel",
            help=(
                "Elige con qué configuración de Ajustes Avanzados se arma la muestra: solo cuentan las señales "
                "grabadas con exactamente esos ajustes (además del mismo Objetivo +R y método de R). "
                "'Configuración actual' usa tus ajustes vigentes y es la que alimenta Prob. Éxito en el Tablero. "
                "Al elegir otra configuración grabada no se usan las velas actuales (se calculan con los ajustes "
                "vigentes) y el Tablero no cambia."
            ),
        )
        ajustes_objetivo_sel = None if ajustes_sel == _OPC_AV_ACTUAL else str(ajustes_sel)

        # Selector de Activo (4º criterio): el Tablero calcula Prob. Éxito por activo.
        conteo_act: dict[str, int] = {}
        if isinstance(df_eval_hist, pd.DataFrame) and "ticker" in df_eval_hist.columns:
            df_act_src = df_eval_hist
            if filtrar_marco and "marco" in df_act_src.columns:
                df_act_src = df_act_src[df_act_src["marco"].astype(str).str.strip() == str(marco_activo)]
            for tk_a in df_act_src["ticker"].fillna("").astype(str).str.strip().str.upper():
                if tk_a:
                    conteo_act[tk_a] = conteo_act.get(tk_a, 0) + 1
        opciones_act = ["Todos"] + sorted(conteo_act, key=lambda k: (-conteo_act[k], k))
        if st.session_state.get("calibracion_activo_sel") not in opciones_act:
            st.session_state["calibracion_activo_sel"] = "Todos"
        activo_sel_cal = col_sel_act.selectbox(
            "Activo de la muestra:",
            options=opciones_act,
            format_func=lambda a: (
                f"🌐 Todos los activos ({sum(conteo_act.values())} señal(es) grabada(s))"
                if a == "Todos"
                else f"{a} ({conteo_act.get(a, 0)} señal(es) grabada(s))"
            ),
            key="calibracion_activo_sel",
            help=(
                "4º criterio de la probabilidad. La columna Prob. Éxito del Tablero se calcula POR ACTIVO: solo con "
                "señales del mismo ticker grabadas con el mismo +R, método de 1R y Ajustes Avanzados. "
                "Elige un activo para ver su muestra y su curva; 'Todos los activos' muestra la muestra combinada "
                "solo como referencia. El conteo es de señales grabadas (antes de filtrar por +R, método y ajustes)."
            ),
        )
        # Selector de Veredicto: el Tablero busca Prob. Éxito con el modelo de la dirección de cada fila.
        conteo_ver = {"COMPRA": 0, "VENTA": 0}
        if isinstance(df_eval_hist, pd.DataFrame) and "veredicto" in df_eval_hist.columns:
            df_ver_src = df_eval_hist
            if filtrar_marco and "marco" in df_ver_src.columns:
                df_ver_src = df_ver_src[df_ver_src["marco"].astype(str).str.strip() == str(marco_activo)]
            for v_ver in df_ver_src["veredicto"]:
                d_ver = CalibradorProbabilidad.direccion_de_senal(v_ver)
                if d_ver in conteo_ver:
                    conteo_ver[d_ver] += 1
        opciones_ver = ["Ambos", "COMPRA", "VENTA"]
        if st.session_state.get("calibracion_veredicto_sel") not in opciones_ver:
            st.session_state["calibracion_veredicto_sel"] = "Ambos"
        veredicto_sel_cal = col_sel_ver.selectbox(
            "Veredicto de la muestra:",
            options=opciones_ver,
            format_func=lambda v: (
                f"↕️ Ambos ({conteo_ver['COMPRA'] + conteo_ver['VENTA']} señal(es) grabada(s))"
                if v == "Ambos"
                else (
                    f"🟢 Compra ({conteo_ver['COMPRA']} señal(es) grabada(s))"
                    if v == "COMPRA"
                    else f"🔴 Venta ({conteo_ver['VENTA']} señal(es) grabada(s))"
                )
            ),
            key="calibracion_veredicto_sel",
            help=(
                "Dirección de las señales de la muestra. La columna Prob. Éxito del Tablero se calcula también "
                "POR DIRECCIÓN según la Confluencia de cada fila: mayor que +1.5 → muestra de compras, "
                "menor que -1.5 → muestra de ventas, entre -1.5 y +1.5 → Ambos. Elige Compra o Venta para ver "
                "esa curva; 'Ambos' muestra la muestra combinada solo como referencia."
            ),
        )
        sl_cfg_cal = TabHistorialView._render_menu_sl_calibracion(
            params,
            gestion_riesgo_activa=bool(cfg_r_base["gestion_riesgo_activa"]),
            contenedor_cfg_r=col_sel_cfg_r,
        )
        params_cal = (
            {**(params if isinstance(params, dict) else {}), "sl_cfg_calibracion": sl_cfg_cal}
            if not cfg_r_base["gestion_riesgo_activa"]
            else params
        )
        cfg_r = resolver_config_r_calibracion(params_cal, objetivo_r_override=objetivo_r_sel)
        etq_r = cfg_r["etiqueta_r"]

        recalibrar_btn = cc3.button(
            "📊 Calibrar con velas actuales",
            key="btn_recalibrar_prob_velas",
            disabled=(advisor_activo is None or not isinstance(datos_mtf, dict) or not datos_mtf),
            use_container_width=True,
            help=f"Evalúa señales históricas sobre las velas descargadas para estimar P({etq_r} antes de -1R) usando {cfg_r['metodo_sl']}.",
        )

        etq_metodo_cal = formatear_metodo_sl_corto(cfg_r["metodo_sl"])
        if cfg_r["gestion_riesgo_activa"]:
            st.caption(
                f"📏 **1R** calculado con **{cfg_r['metodo_sl']}** (Gestión de Riesgo activa · "
                f"la columna **Prob. Éxito ({formatear_etiqueta_r(cfg_r['objetivo_r_base'])} · {etq_metodo_cal})** usa el R:R y SL de Gestión de Riesgo; "
                f"si desactivas Gestión de Riesgo, usará este **Objetivo (+R)** y el método de **1R** configurado abajo)."
            )
        else:
            st.caption(
                f"📏 Gestión de Riesgo desactivada → **1R** calculado con **{cfg_r['metodo_sl']}** · "
                f"este **Objetivo (+R) ({etq_r})** es el que se usa en las columnas **Prob. Éxito ({etq_r} · {etq_metodo_cal})** y **Espacio ({etq_r})**."
            )

        marco_eval_cal = marco_activo if filtrar_marco else None
        firma_cal = cfg_r["firma"]
        velas_cache_map = st.session_state.get("_cal_velas_por_firma")
        if not isinstance(velas_cache_map, dict):
            velas_cache_map = {}
            st.session_state["_cal_velas_por_firma"] = velas_cache_map
        # La muestra de velas depende de +R, método de 1R y Ajustes Avanzados vigentes.
        key_cache_velas = (str(marco_activo), firma_cal, av_actual_txt)

        # Muestras de velas generadas antes de grabar el veredicto: se regeneran (hacen falta para Compra/Venta).
        _df_v_prev = velas_cache_map.get(key_cache_velas)
        if isinstance(_df_v_prev, pd.DataFrame) and not _df_v_prev.empty and "veredicto" not in _df_v_prev.columns:
            velas_cache_map.pop(key_cache_velas, None)

        # Auto-recalibración: si cambia el umbral de confluencia (u otro ajuste, +R o método de 1R) y aún no
        # hay muestra de velas para esa configuración, se genera sola para que la curva se actualice al instante.
        auto_recalibrar_velas = bool(
            not recalibrar_btn
            and key_cache_velas not in velas_cache_map
            and str(fuente_sel).startswith("Historial grabado + velas")
            and ajustes_objetivo_sel is None
            and isinstance(datos_mtf, dict)
            and bool(datos_mtf)
        )
        # La muestra de velas se genera en segundo plano (ui/tareas_fondo.py): la pestaña no se bloquea
        # y mientras tanto se muestra la última muestra disponible para este marco.
        token_cal = st.session_state.get("_cal_bg_token")
        if not token_cal:
            import uuid as _uuid

            token_cal = _uuid.uuid4().hex
            st.session_state["_cal_bg_token"] = token_cal
        clave_bg_cal = ("cal_velas", token_cal, key_cache_velas)
        auto_flags = st.session_state.setdefault("_cal_bg_auto", {})
        if (recalibrar_btn or auto_recalibrar_velas) and advisor_activo is not None and isinstance(datos_mtf, dict):
            if recalibrar_btn:
                velas_cache_map.pop(key_cache_velas, None)
            _adv_bg, _datos_bg, _marco_bg = advisor_activo, datos_mtf, marco_activo
            _cfg_bg = dict(cfg_r)

            def _tarea_cal_velas():
                return CalibradorProbabilidad.generar_muestra_historica_desde_mtf(
                    advisor=_adv_bg,
                    datos_mtf=_datos_bg,
                    marco=_marco_bg,
                    max_velas=180,
                    mult_atr_sl=float(_cfg_bg["sl_cfg"].get("mult_atr_sl", 1.50)),
                    objetivo_r=_cfg_bg["objetivo_r"],
                    sl_cfg=_cfg_bg["sl_cfg"],
                )

            if tareas_fondo.iniciar(clave_bg_cal, _tarea_cal_velas, nombre="warren-calibracion-velas"):
                auto_flags[clave_bg_cal] = bool(auto_recalibrar_velas and not recalibrar_btn)

        res_bg_cal = tareas_fondo.tomar(clave_bg_cal)
        cal_bg_en_curso = tareas_fondo.estado(clave_bg_cal) == "en_curso"
        if isinstance(res_bg_cal, dict):
            es_auto_bg = bool(auto_flags.pop(clave_bg_cal, False))
            if res_bg_cal.get("estado") == "listo":
                df_velas_cal = res_bg_cal.get("resultado")
                if not isinstance(df_velas_cal, pd.DataFrame):
                    df_velas_cal = pd.DataFrame()
                st.session_state.setdefault("_cal_velas_ultima_por_marco", {})[str(marco_activo)] = df_velas_cal
                velas_cache_map[key_cache_velas] = df_velas_cal
                _recortar_cache(velas_cache_map)
                errores_velas = df_velas_cal.attrs.get("errores", {}) if isinstance(df_velas_cal, pd.DataFrame) else {}
                n_velas_cal = len(df_velas_cal) if isinstance(df_velas_cal, pd.DataFrame) else 0
                msgs_velas: list[tuple[str, str]] = []
                if errores_velas:
                    detalle_err = "; ".join(f"{tk}: {msg}" for tk, msg in list(errores_velas.items())[:5])
                    msgs_velas.append(
                        ("warning", f"⚠️ No se pudo evaluar {len(errores_velas)} activo(s) con las velas actuales → {detalle_err}")
                    )
                if n_velas_cal > 0:
                    msgs_velas.append(
                        ("success", f"📊 Muestra de velas generada: **{n_velas_cal}** señales resueltas ({marco_activo}, {etq_r}).")
                    )
                else:
                    msgs_velas.append(
                        (
                            "info",
                            f"📊 Calibración con velas ejecutada, pero no se encontraron señales resueltas en {marco_activo} "
                            f"(|Confluencia| ≥ umbral del veredicto que alcancen {etq_r} o -1R en las últimas 180 velas).",
                        )
                    )
                if not str(fuente_sel).startswith("Historial grabado + velas"):
                    msgs_velas.append(
                        (
                            "warning",
                            "⚠️ La muestra de velas se generó pero **no se está usando**: la **Fuente de calibración** es "
                            "'Solo historial grabado'. Cámbiala a 'Historial grabado + velas actuales' para incluirla.",
                        )
                    )
                if ajustes_objetivo_sel is not None:
                    msgs_velas.append(
                        (
                            "warning",
                            "⚠️ La muestra de velas se generó pero **no se está usando**: en **Ajustes Avanzados de la muestra** "
                            "elegiste una configuración grabada. Las velas se calculan con tus ajustes vigentes, así que solo "
                            "se suman con '⚙️ Configuración actual'.",
                        )
                    )
                if es_auto_bg:
                    # En la recalibración automática solo se avisan los errores (sin ruido en cada cambio de umbral).
                    msgs_velas = [m for m in msgs_velas if m[1].startswith("⚠️ No se pudo evaluar")]
                # Se guardan para mostrarlos tras el rerun de la app (si no, se perderían).
                st.session_state["_cal_velas_msgs"] = msgs_velas

            else:
                st.session_state["_cal_velas_msgs"] = [
                    ("warning", f"⚠️ No se pudo generar la muestra de velas: {res_bg_cal.get('error', '')}")
                ]

        df_velas_guardado = velas_cache_map.get(key_cache_velas)
        if cal_bg_en_curso:
            if df_velas_guardado is None:
                df_velas_guardado = (st.session_state.get("_cal_velas_ultima_por_marco") or {}).get(str(marco_activo))
            TabHistorialView._render_espera_calibracion_fondo(clave_bg_cal)
        partes_df: list[pd.DataFrame] = []
        excluidas_cfg: dict = {}
        firma_ajustes_cal = SignalHistoryManager.construir_snapshot_config(
            params_cal if isinstance(params_cal, dict) else (params or {}), marco=marco_activo
        )[1] if (params_cal or params) else ""
        if isinstance(df_eval_hist, pd.DataFrame) and not df_eval_hist.empty:
            hist_sig = (
                int(len(df_eval_hist)),
                str(df_eval_hist["id"].iloc[-1]) if "id" in df_eval_hist.columns else "",
                firma_cal,
                firma_ajustes_cal,
                ajustes_objetivo_sel,
                _TAB_HISTORIAL_REV,
            )
            cache_hist_r = st.session_state.get("_cal_hist_eval_r_cache")
            if (
                isinstance(cache_hist_r, tuple)
                and len(cache_hist_r) == 2
                and cache_hist_r[0] == hist_sig
            ):
                df_hist_r = cache_hist_r[1]
            else:
                df_hist_r = SignalHistoryManager.evaluar_historial_para_objetivo_r(
                    df_eval_hist,
                    datos_mtf,
                    objetivo_r=cfg_r["objetivo_r"],
                    sl_cfg=cfg_r["sl_cfg"],
                    params_ajustes=(params_cal if isinstance(params_cal, dict) else params),
                    ajustes_objetivo=ajustes_objetivo_sel,
                )
                st.session_state["_cal_hist_eval_r_cache"] = (hist_sig, df_hist_r)
            excluidas_cfg = dict(getattr(df_hist_r, "attrs", {}).get("excluidas_config") or {})
            partes_df.append(df_hist_r)
        usar_velas_cal = (
            fuente_sel.startswith("Historial grabado + velas")
            and ajustes_objetivo_sel is None
            and isinstance(df_velas_guardado, pd.DataFrame)
            and not df_velas_guardado.empty
        )
        if usar_velas_cal:
            partes_df.append(df_velas_guardado)

        df_comb = pd.concat(partes_df, ignore_index=True) if partes_df else pd.DataFrame()
        etq_fuente = "Historial + Velas" if usar_velas_cal else "Historial grabado"
        modelo = _entrenar_calibrador_cacheado(
            df_comb,
            marco=marco_eval_cal,
            fuente=etq_fuente,
            objetivo_r=cfg_r["objetivo_r"],
            metodo_sl=cfg_r["metodo_sl"],
            por_activo=True,
        )
        modelos_map = st.session_state.get("_modelos_calibracion_por_firma")
        if not isinstance(modelos_map, dict):
            modelos_map = {}
            st.session_state["_modelos_calibracion_por_firma"] = modelos_map
        if ajustes_objetivo_sel is None:
            modelos_map[(str(marco_activo), firma_cal, av_actual_txt)] = modelo
            _recortar_cache(modelos_map)
        es_firma_tablero = ajustes_objetivo_sel is None and (
            (not cfg_r["gestion_riesgo_activa"])
            or abs(float(cfg_r["objetivo_r"]) - float(cfg_r_base["objetivo_r_base"])) < 1e-6
        )
        if es_firma_tablero:
            st.session_state["_modelo_calibracion_activo"] = {
                "marco": marco_activo,
                "firma_r": firma_cal,
                "firma_av": av_actual_txt,
                "modelo": modelo,
            }
        if recalibrar_btn and es_firma_tablero:
            try:
                st.rerun(scope="app")
            except TypeError:
                st.rerun()

        for nivel_msg, txt_msg in st.session_state.pop("_cal_velas_msgs", None) or []:
            getattr(st, nivel_msg, st.info)(txt_msg)

        n_excl_total = int(sum(int(v or 0) for v in excluidas_cfg.values()))
        if n_excl_total > 0:
            st.caption(
                f"🧮 Muestra filtrada por configuración {'actual' if ajustes_objetivo_sel is None else 'elegida'}: "
                f"se excluyeron **{n_excl_total}** señal(es) grabada(s) "
                f"con otro **Objetivo (+R)** ({int(excluidas_cfg.get('objetivo_r', 0))}), otro **método de R** "
                f"({int(excluidas_cfg.get('metodo_r', 0))}) u otros **Ajustes Avanzados** "
                f"({int(excluidas_cfg.get('ajustes_avanzados', 0))}). Solo cuentan las grabadas con la misma configuración."
            )
        # Modelo mostrado: el del activo elegido arriba (o el combinado si es 'Todos').
        if veredicto_sel_cal != "Ambos":
            modelo = CalibradorProbabilidad.modelo_para_direccion(modelo, veredicto_sel_cal)
        if activo_sel_cal != "Todos":
            modelo = CalibradorProbabilidad.modelo_para_activo(modelo, activo_sel_cal)

        m1, m2, m3 = st.columns(3)
        m1.metric(f"Señales resueltas ({etq_r}/-1R)", f"{modelo['n_total']}")
        m2.metric(
            f"Tasa base {etq_r}",
            f"{modelo['tasa_base_pct']:.1f}%" if modelo.get("tasa_base_pct") is not None else "-",
        )
        m3.metric(
            "Estado del calibrador",
            "✅ Calibrado" if modelo.get("suficiente") else f"⏳ Mín. {modelo['min_muestras']} señales",
        )

        if not modelo.get("suficiente"):
            if ajustes_objetivo_sel is not None:
                sugerencia_cal = (
                    "Con una configuración grabada elegida en **Ajustes Avanzados de la muestra** solo cuentan las señales "
                    "grabadas con esos ajustes (las velas actuales no se suman). Elige '⚙️ Configuración actual' para "
                    "incluir la muestra de velas, o graba más señales con esa configuración."
                )
            elif not str(fuente_sel).startswith("Historial grabado + velas"):
                sugerencia_cal = (
                    "La **Fuente de calibración** es 'Solo historial grabado': cámbiala a 'Historial grabado + velas actuales' "
                    "y pulsa **📊 Calibrar con velas actuales**, o graba más señales."
                )
            else:
                sugerencia_cal = (
                    "Pulsa **📊 Calibrar con velas actuales** arriba o graba más señales para activar la columna "
                    "**Prob. Éxito** en el Tablero."
                )
            etq_activo_info = f" para **{activo_sel_cal}**" if activo_sel_cal != "Todos" else ""
            if veredicto_sel_cal != "Ambos":
                etq_activo_info += f" en **{veredicto_sel_cal.capitalize()}**"
            st.info(
                f"Hay **{modelo['n_total']}** señal(es) resuelta(s) a {etq_r}/-1R{etq_activo_info} "
                f"(mínimo recomendado: **{modelo['min_muestras']}**; cada activo y cada veredicto necesitan su propio mínimo). "
                + sugerencia_cal
            )
            return

        if modelo.get("config_mezcladas"):
            st.caption(
                "⚠️ La muestra mezcla señales grabadas con configuraciones distintas de Ajustes Avanzados."
            )

        TabHistorialView._render_guia_curva_calibracion(modelo, cfg_r.get("objetivo_r", 1.0), etq_r)
        fig_cal = IntradayChartsView.graficar_curva_calibracion(modelo)
        if fig_cal is not None:
            st.plotly_chart(fig_cal, width="stretch")

        df_bins = pd.DataFrame(
            [
                {
                    "|Confluencia|": b["rango"],
                    "Señales (N)": b["n"],
                    f"Éxitos {etq_r}": b["exitos"],
                    "Empírica": f"{b['prob_emp_pct']:.1f}%",
                    "Calibrada (PAVA)": f"{b['prob_calibrada_pct']:.1f}%",
                    "IC 95% (Wilson)": f"{b['ic_inf_pct']:.0f}%–{b['ic_sup_pct']:.0f}%",
                }
                for b in modelo["bins"]
            ]
        )
        st.dataframe(
            df_bins,
            width="stretch",
            hide_index=True,
            column_config={
                "|Confluencia|": st.column_config.TextColumn(
                    "|Confluencia|",
                    help="Rango del valor absoluto de la confluencia (sin importar si es COMPRA o VENTA) en el que se agrupan las señales.",
                ),
                "Señales (N)": st.column_config.NumberColumn(
                    "Señales (N)",
                    help="Cantidad de señales ya resueltas (tocaron el objetivo o -1R) dentro de ese rango. Con pocas señales el resultado es poco fiable.",
                ),
                f"Éxitos {etq_r}": st.column_config.NumberColumn(
                    f"Éxitos {etq_r}",
                    help=f"Cuántas de esas señales alcanzaron {etq_r} antes de tocar -1R (el Stop Loss).",
                ),
                "Empírica": st.column_config.TextColumn(
                    "Empírica",
                    help="Porcentaje real de éxito en ese rango: Éxitos ÷ Señales.",
                ),
                "Calibrada (PAVA)": st.column_config.TextColumn(
                    "Calibrada (PAVA)",
                    help="Probabilidad suavizada con regresión isotónica (PAVA): obliga a que más confluencia nunca dé menos probabilidad. Es la que se muestra como Prob. Éxito en el Tablero.",
                ),
                "IC 95% (Wilson)": st.column_config.TextColumn(
                    "IC 95% (Wilson)",
                    help="Intervalo de confianza del 95% (método de Wilson): rango donde probablemente está la tasa de éxito real. Cuanto más ancho, menos datos hay.",
                ),
            },
        )

    @staticmethod
    def _render_guia_curva_calibracion(modelo: dict, objetivo_r, etq_r: str) -> None:
        """Texto de ayuda para interpretar la curva de calibración, con lectura de los datos actuales."""
        try:
            r_obj = float(objetivo_r)
        except (TypeError, ValueError):
            r_obj = 1.0
        if not (r_obj > 0):
            r_obj = 1.0
        equilibrio = 100.0 / (1.0 + r_obj)
        tasa = modelo.get("tasa_base_pct")
        bins = [b for b in (modelo.get("bins") or []) if isinstance(b, dict) and int(b.get("n") or 0) > 0]

        lectura: list[str] = []
        if tasa is not None:
            p = float(tasa) / 100.0
            ev = p * r_obj - (1.0 - p)
            signo = "✅ por encima" if float(tasa) > equilibrio else "⚠️ por debajo"
            lectura.append(
                f"- **Tasa base {float(tasa):.1f}%** frente al **equilibrio de {equilibrio:.1f}%** para {etq_r} "
                f"→ {signo} del equilibrio. Expectativa aproximada: **{ev:+.2f}R por señal** "
                "(antes de comisiones y deslizamiento)."
            )
        if len(bins) >= 2:
            p_ini = float(bins[0].get("prob_calibrada_pct") or 0.0)
            p_fin = float(bins[-1].get("prob_calibrada_pct") or 0.0)
            dif = p_fin - p_ini
            if dif < 5.0:
                lectura.append(
                    f"- **Curva casi plana** ({p_ini:.0f}% → {p_fin:.0f}%): por encima del umbral, más confluencia "
                    "apenas cambia la probabilidad. Subir el umbral no promete más acierto con estos datos."
                )
            else:
                lectura.append(
                    f"- **La curva sube** ({p_ini:.0f}% → {p_fin:.0f}%): las señales con más confluencia han acertado más. "
                    "Comprueba que los intervalos (bigotes) de los extremos no se solapen mucho antes de fiarte."
                )
        pocos = [str(b.get("rango")) for b in bins if int(b.get("n") or 0) < 20]
        if pocos:
            lectura.append(
                f"- **Rangos con poca muestra (<20 señales): {', '.join(pocos)}.** Su porcentaje puede ser casualidad; "
                "mira su intervalo IC 95%."
            )

        with st.popover(
            "ℹ️ Cómo leer la gráfica",
            type="tertiary",
            help="Guía rápida para interpretar la curva de calibración y la lectura de tus datos actuales.",
        ):
            st.markdown(
                f"""
**¿Qué responde?** De las señales resueltas, ¿con qué frecuencia el precio llegó a **{etq_r} antes de tocar -1R**
(el Stop Loss), según la **|Confluencia|** que tenía la señal? Solo cuentan las señales que tocaron uno de los dos.

**Elementos**
- **Barras (eje derecho):** cuántas señales hay en cada rango de confluencia. Barras bajas = conclusión poco fiable.
- **Círculos (Empírica):** porcentaje real de éxitos en ese rango (Éxitos ÷ Señales).
- **Línea verde (Calibrada PAVA):** la misma idea suavizada para que más confluencia nunca dé menos probabilidad.
  Es el valor que aparece como **Prob. Éxito** en el Tablero.
- **Bigotes (IC 95%):** rango donde probablemente está la probabilidad real. Cuanto más largos, menos datos.
  Si los bigotes de dos rangos se solapan mucho, no se puede afirmar que uno sea mejor que otro.
- **Línea punteada:** tasa base, el porcentaje de éxito de toda la muestra.

**Cómo saber si te conviene**
- El **punto de equilibrio** para {etq_r} es **{equilibrio:.1f}%** (1 ÷ (1 + R)). Por debajo, en promedio se pierde;
  por encima, se gana. Ejemplos: +1R → 50% · +1.5R → 40% · +2R → 33.3%.
- **Expectativa por señal** ≈ P × R − (1 − P). Por ejemplo, 44% a +1R da 0.44 − 0.56 = −0.12R por señal.
- **Curva ideal:** que suba de izquierda a derecha y que la parte alta quede claramente por encima del equilibrio.
  Una curva plana significa que la confluencia (por encima del umbral) no distingue señales mejores de peores.
- **«✅ Calibrado»** solo indica que hay muestra mínima para ajustar la curva, no que prediga bien.
- Para conclusiones firmes conviene tener del orden de **80–100 señales por rango** (intervalos de ~±10 puntos).
  La **grabación retrospectiva** ayuda a acumularlas.

**Ideas para comparar:** cambia el **Objetivo (+R)** o el **método de 1R** y observa si la tasa base supera su equilibrio.
"""
            )
            if lectura:
                st.markdown("**Lectura de tus datos actuales**\n" + "\n".join(lectura))
            st.caption("Análisis estadístico de tus propias señales; no es una recomendación de inversión.")

    def render(
        self,
        datos_mtf: dict | None,
        grabar_activo: bool = False,
        grabar_retro_activo: bool = False,
        marco_activo: str = "5m",
        advisor_activo=None,
        params: dict | None = None,
    ) -> None:
        if st.session_state.pop("_historial_requiere_rerun_app", False):
            _rerun_app()

        aviso_vaciado = st.session_state.pop("_aviso_historial_vaciado", "")
        if aviso_vaciado:
            st.success(aviso_vaciado)
        elif grabar_retro_activo:
            st.success(
                "📼 **Grabación retrospectiva activa (Modo Replay):** las señales nuevas hacia adelante "
                "en el tiempo se registran marcadas como **Retrospectiva** (sin duplicados por día, marco y dirección)."
            )
        elif grabar_activo:
            st.success(
                "🔴 **Grabación en vivo activa:** las señales nuevas de COMPRA/VENTA se guardan automáticamente "
                "(1 vez por día, marco y dirección, sin datos de gestión de capital)."
            )
        else:
            st.info(
                "⏸️ **Grabación apagada:** activa **🔴 Grabar señales en vivo** o **📼 Grabar señales retrospectivas** "
                "(en Modo Replay) dentro de *📓 Historial y Replay* en la barra lateral."
            )

        df_hist = SignalHistoryManager.cargar_historial()
        if df_hist.empty:
            st.caption("Todavía no hay señales grabadas en el historial.")
            st.divider()
            self._render_calibracion_probabilidad(
                df_eval_hist=None,
                datos_mtf=datos_mtf,
                marco_activo=marco_activo,
                advisor_activo=advisor_activo,
                params=params,
            )
            return

        df_eval = _evaluar_historial_cacheado(df_hist, datos_mtf)
        df_eval = df_eval.sort_values(
            by=["fecha_ny", "hora_ny"], ascending=[False, False]
        ).reset_index(drop=True)

        df_f = df_eval.copy()
        if "origen" not in df_f.columns:
            df_f["origen"] = "En vivo"
        if "objetivo_r" not in df_f.columns:
            df_f["objetivo_r"] = ""
        if "metodo_r" not in df_f.columns:
            df_f["metodo_r"] = ""

        cols_export = [
            "fecha_ny",
            "hora_ny",
            "ticker",
            "marco",
            "veredicto",
            "origen",
            "precio_senal",
            "precio_actual",
            "var_pct",
            "max_favor_pct",
            "max_contra_pct",
            "estado",
            "confluencia",
            "setup",
            "regimen",
            "espacio",
            "objetivo_r",
            "metodo_r",
            "rvol",
            "contexto_macro",
            "ajustes_avanzados",
            "config_snapshot",
            "operada",
            "nota",
        ]

        cols_hist_ctrl = [
            "fecha_ny",
            "hora_ny",
            "ticker",
            "marco",
            "veredicto",
            "origen",
            "precio_senal",
            "precio_actual",
            "var_pct",
            "max_favor_pct",
            "max_contra_pct",
            "estado",
            "confluencia",
            "setup",
            "regimen",
            "espacio",
            "objetivo_r",
            "metodo_r",
            "rvol",
            "contexto_macro",
            "ajustes_avanzados",
            "operada",
            "nota",
        ]
        etq_hist_ctrl = {
            "fecha_ny": "Fecha",
            "hora_ny": "Hora NY",
            "ticker": "Ticker",
            "marco": "Marco",
            "veredicto": "Veredicto",
            "origen": "Origen",
            "precio_senal": "Precio Señal",
            "precio_actual": "Precio Actual",
            "var_pct": "Var %",
            "max_favor_pct": "Máx. a favor %",
            "max_contra_pct": "Máx. en contra %",
            "estado": "Estado",
            "confluencia": "Confluencia",
            "setup": "Setup",
            "regimen": "Régimen",
            "espacio": "Espacio",
            "objetivo_r": "Objetivo",
            "metodo_r": "Método de cálculo de R",
            "rvol": "RVOL",
            "contexto_macro": "Contexto Macro",
            "ajustes_avanzados": "Ajustes Avanzados",
            "operada": "Operada",
            "nota": "Nota",
        }
        contenedor_kpis = st.container()
        render_controles_tabla(
            df_f,
            key="hist_senales",
            columnas=cols_hist_ctrl,
            etiquetas=etq_hist_ctrl,
            key_pag="hist_senales",
        )
        mask_hist_tbl = evaluar_filtros_tabla(
            df_f, key="hist_senales", columnas=cols_hist_ctrl
        )
        df_f_vista = aplicar_orden_tabla(
            df_f.loc[mask_hist_tbl], key="hist_senales", columnas=cols_hist_ctrl
        )

        evaluadas = df_f_vista[df_f_vista["estado"].isin(["A favor", "En contra", "Plano"])]
        n_eval = len(evaluadas)
        n_fav = int((evaluadas["estado"] == "A favor").sum()) if n_eval > 0 else 0
        pct_fav_txt = f"{n_fav}/{n_eval} ({(n_fav / n_eval) * 100.0:.0f}%)" if n_eval > 0 else "-"

        s_var = pd.to_numeric(evaluadas["var_pct"], errors="coerce").dropna()
        s_mfe = pd.to_numeric(evaluadas["max_favor_pct"], errors="coerce").dropna()
        var_prom_txt = f"{float(s_var.mean()):+.2f}%" if not s_var.empty else "-"
        mfe_prom_txt = f"+{float(s_mfe.mean()):.2f}%" if not s_mfe.empty else "-"

        with contenedor_kpis:
            k1, k2, k3, k4 = st.columns(4)
            k1.metric("Señales registradas", f"{len(df_f_vista)}")
            k2.metric("A favor", pct_fav_txt)
            k3.metric("Var % promedio", var_prom_txt)
            k4.metric("Máx. a favor prom.", mfe_prom_txt)

        if df_f_vista.empty:
            st.info("Ninguna señal cumple los filtros de columna actuales.")
            ids_borrar: set[str] = set()
            ed_ver = int(st.session_state.get("_hist_editor_ver", 0))
        else:
            pag_hist = preparar_paginacion(
                len(df_f_vista),
                key="hist_senales",
                permitir_todos=False,
            )
            df_f_pag = df_f_vista.iloc[pag_hist["inicio"] : pag_hist["fin"]]

            df_editor = pd.DataFrame(
                {
                    "fecha_ny": df_f_pag["fecha_ny"].astype(str).values,
                    "hora_ny": df_f_pag["hora_ny"].astype(str).values,
                    "ticker": df_f_pag["ticker"].astype(str).values,
                    "marco": df_f_pag["marco"].astype(str).values,
                    "veredicto": df_f_pag["veredicto"].astype(str).values,
                    "origen": [
                        "📼 Retrospectiva" if str(v).strip().lower().startswith("retro") else "🔴 En vivo"
                        for v in df_f_pag["origen"].fillna("En vivo")
                    ],
                    "precio_senal": [_fmt_num(v, "${:,.2f}") for v in df_f_pag["precio_senal"]],
                    "precio_actual": [_fmt_num(v, "${:,.2f}") for v in df_f_pag["precio_actual"]],
                    "var_pct": [_fmt_num(v, "{:+.2f}%") for v in df_f_pag["var_pct"]],
                    "max_favor_pct": [_fmt_num(v, "+{:.2f}%") for v in df_f_pag["max_favor_pct"]],
                    "max_contra_pct": [_fmt_num(v, "-{:.2f}%") for v in df_f_pag["max_contra_pct"]],
                    "estado": df_f_pag["estado"].astype(str).values,
                    "confluencia": [_fmt_num(v, "{:.2f}") for v in df_f_pag["confluencia"]],
                    "setup": df_f_pag["setup"].fillna("-").astype(str).values,
                    "regimen": df_f_pag["regimen"].fillna("-").astype(str).values,
                    "espacio": df_f_pag["espacio"].fillna("-").astype(str).values,
                    "objetivo_r": [
                        str(v).strip() or "-" for v in df_f_pag["objetivo_r"].fillna("")
                    ],
                    "metodo_r": [
                        str(v).strip() or "-" for v in df_f_pag["metodo_r"].fillna("")
                    ],
                    "rvol": [_fmt_num(v, "{:.2f}") for v in df_f_pag["rvol"]],
                    "contexto_macro": [
                        str(v).strip() or "-" for v in df_f_pag["contexto_macro"].fillna("")
                    ],
                    "ajustes_avanzados": [
                        str(v).strip() or "-" for v in df_f_pag["ajustes_avanzados"].fillna("")
                    ],
                    "operada": df_f_pag["operada"].astype(bool).values,
                    "nota": df_f_pag["nota"].fillna("").astype(str).values,
                    "eliminar": False,
                },
                index=df_f_pag["id"].values,
            )

            cols_solo_lectura = [
                "fecha_ny",
                "hora_ny",
                "ticker",
                "marco",
                "veredicto",
                "origen",
                "precio_senal",
                "precio_actual",
                "var_pct",
                "max_favor_pct",
                "max_contra_pct",
                "estado",
                "confluencia",
                "setup",
                "regimen",
                "espacio",
                "objetivo_r",
                "metodo_r",
                "rvol",
                "contexto_macro",
                "ajustes_avanzados",
            ]

            ed_ver = int(st.session_state.get("_hist_editor_ver", 0))
            filtro_sig = f"p{pag_hist['pagina']}_t{pag_hist['tamano']}"
            editor_key = f"editor_historial_{ed_ver}_{filtro_sig}"
            ids_actuales = tuple(df_f_pag["id"].tolist())
            ro_sig = (
                ids_actuales,
                tuple(df_editor[cols_solo_lectura].itertuples(index=False, name=None)),
            )
            base_df_key = f"_base_df_{editor_key}"
            ro_sig_key = f"_ro_sig_{editor_key}"
            prev_ro_sig = st.session_state.get(ro_sig_key)
            if base_df_key not in st.session_state or prev_ro_sig != ro_sig:
                if (
                    prev_ro_sig is not None
                    and isinstance(prev_ro_sig, tuple)
                    and len(prev_ro_sig) == 2
                    and prev_ro_sig[0] != ids_actuales
                ):
                    ed_ver += 1
                    st.session_state["_hist_editor_ver"] = ed_ver
                    editor_key = f"editor_historial_{ed_ver}_{filtro_sig}"
                    base_df_key = f"_base_df_{editor_key}"
                    ro_sig_key = f"_ro_sig_{editor_key}"
                st.session_state[base_df_key] = df_editor.copy()
                st.session_state[ro_sig_key] = ro_sig

            df_editor_base = st.session_state[base_df_key]
            st.session_state[f"_ids_{editor_key}"] = list(ids_actuales)

            with contenedor_sin_orden_cabecera("hist_senales"):
                editado = st.data_editor(
                    df_editor_base,
                    width="stretch",
                    hide_index=True,
                    disabled=cols_solo_lectura,
                    on_change=_auto_guardar_edicion_cb,
                    args=(editor_key,),
                    column_config={
                        "fecha_ny": st.column_config.TextColumn("Fecha", width="small", help="Día (hora de Nueva York) en que se generó la señal. Solo se graba una señal por día, marco, ticker y dirección."),
                        "hora_ny": st.column_config.TextColumn("Hora NY", width="small", help="Hora de cierre de la vela que disparó la señal, en horario de Nueva York."),
                        "ticker": st.column_config.TextColumn("Ticker", width="small", help="Símbolo del activo que dio la señal."),
                        "marco": st.column_config.TextColumn("Marco", width="small", help="Marco temporal en el que se evaluó la señal (5m, 15m, 1h, 4h, 1D o 1W)."),
                        "veredicto": st.column_config.TextColumn("Veredicto", width="small", help="Dirección de la señal: COMPRA (apuesta a que sube) o VENTA (apuesta a que baja). Solo se graban veredictos accionables."),
                        "origen": st.column_config.TextColumn("Origen", width="small", help="En vivo: grabada en tiempo real mientras el mercado corría. Retrospectiva: grabada desde Modo Replay avanzando velas del pasado."),
                        "precio_senal": st.column_config.TextColumn("Precio Señal", help="Precio de cierre de la vela en la que se generó la señal. Es el precio de referencia para medir todo lo demás."),
                        "precio_actual": st.column_config.TextColumn("Precio Actual", help="Último precio de cierre disponible en las velas descargadas (no es tiempo real tick a tick)."),
                        "var_pct": st.column_config.TextColumn("Var %", width="small", help="Resultado actual de la señal en %, ya ajustado a su dirección: positivo = va a favor (sube en COMPRA o baja en VENTA), negativo = va en contra. Vacío si aún no hay velas posteriores."),
                        "max_favor_pct": st.column_config.TextColumn("Máx. a favor %", help="Mayor avance a favor alcanzado después de la señal (MFE), en % sobre el precio de señal. Usa el máximo (COMPRA) o el mínimo (VENTA) de las velas posteriores. Indica cuánto pudo haberse ganado como máximo."),
                        "max_contra_pct": st.column_config.TextColumn("Máx. en contra %", help="Mayor retroceso en contra sufrido después de la señal (MAE), en % sobre el precio de señal. Indica qué tan lejos habría tenido que estar el Stop Loss para no saltar."),
                        "estado": st.column_config.TextColumn("Estado", width="small", help="A favor: Var % > +0.10%. En contra: Var % < -0.10%. Plano: entre ambos. Reciente: aún no hay velas cerradas después de la señal. Sin datos: el ticker no está cargado en el Radar actual."),
                        "confluencia": st.column_config.TextColumn("Confluencia", width="small", help="Puntaje de confluencia (de -10 a +10) en el momento de la señal: suma ponderada de estrategias, indicadores y flujo institucional. Cuanto más lejos de 0, más acuerdo entre señales."),
                        "setup": st.column_config.TextColumn("Setup", help="Patrón detectado al generarse la señal (por ejemplo Pullback VWAP, Squeeze o Ruptura). Úsalo con el Resumen por Setup para ver cuáles funcionan mejor."),
                        "regimen": st.column_config.TextColumn("Régimen", help="Tipo de mercado en ese momento: tendencia (el precio se mueve con dirección clara) o rango/lateral (oscila sin dirección)."),
                        "espacio": st.column_config.TextColumn("Espacio", width="medium", help="Distancia libre hasta el nivel clave más cercano en contra (máx./mín. de ayer, apertura, etc.), medida en múltiplos de R. Libre: no hay nivel antes del objetivo. X.XR (nivel): hay espacio parcial. Cerca: el nivel está a menos del mínimo exigido y puede frenar el movimiento."),
                        "objetivo_r": st.column_config.TextColumn("Objetivo", width="small", help="Meta de ganancia usada para evaluar la señal, en múltiplos de R (riesgo). +1R = ganar lo mismo que se arriesga; +2R = el doble."),
                        "metodo_r": st.column_config.TextColumn("Método de cálculo de R", width="medium", help="Fórmula con la que se calculó 1R (la distancia al Stop Loss), por ejemplo ATR + Piso mínimo. Señales con métodos distintos no son del todo comparables."),
                        "rvol": st.column_config.TextColumn("RVOL", width="small", help="Volumen relativo: volumen actual dividido entre el volumen normal para esa misma franja horaria. 1.0 = normal; 2.0 = el doble de lo habitual (más interés en el activo)."),
                        "contexto_macro": st.column_config.TextColumn("Contexto Macro", width="medium", help="Escena macro activa al grabar (día normal, noticia, evento económico cercano, etc.) y el multiplicador que aplicó a la confluencia. Abre el detalle de la señal para ver todo."),
                        "ajustes_avanzados": st.column_config.TextColumn("Ajustes Avanzados", width="large", help="Resumen de los filtros y ponderaciones activos cuando se grabó la señal (umbral, filtros de calidad, MTF, desaceleración...). Sirve para comparar resultados entre configuraciones."),
                        "operada": st.column_config.CheckboxColumn("Operada", width="small", help="Márcala si tomaste esta operación en la vida real. Se guarda al instante y permite filtrar Solo operadas."),
                        "nota": st.column_config.TextColumn("Nota", help="Comentario libre (por qué entraste, qué aprendiste...). Se guarda al instante."),
                        "eliminar": st.column_config.CheckboxColumn("Eliminar", width="small", help="Marca las filas que quieras borrar y pulsa el botón de eliminar filas seleccionadas."),
                    },
                    key=editor_key,
                )
            render_barra_paginacion(pag_hist, etiqueta_items="señales")
            render_barra_guardar_cache_tabla(
                df_f_pag,
                df_f_vista,
                key="hist_senales",
                col_ticker="ticker",
                etiqueta_origen="Señales Registradas",
            )

            # Respaldo de auto-guardado por si se editó Operada/Nota fuera del callback
            ids_borrar = set(editado.index[editado["eliminar"] == True].tolist())  # noqa: E712
        n_sel_borrar = len(ids_borrar)

        a1, a2, a3, a4 = st.columns([1.6, 1.2, 1.3, 1.3], vertical_alignment="center")
        etq_borrar = (
            f"🗑️ Eliminar seleccionadas ({n_sel_borrar})"
            if n_sel_borrar > 0
            else "🗑️ Eliminar seleccionadas"
        )
        if a1.button(
            etq_borrar,
            key="btn_eliminar_filas_historial",
            disabled=n_sel_borrar == 0,
            use_container_width=True,
        ):
            suprimidas = set(st.session_state.get("_senales_suprimidas", set()))
            df_borradas = df_hist[df_hist["id"].isin(ids_borrar)]
            for _, fila_b in df_borradas.iterrows():
                suprimidas.add(_clave_fila(fila_b))
            st.session_state["_senales_suprimidas"] = suprimidas

            # Borra por id sobre el historial actual (no sobre la copia de cuando se dibujó la página).
            SignalHistoryManager.eliminar_senales_por_id(ids_borrar)
            st.session_state["_hist_editor_ver"] = ed_ver + 1
            _rerun_app()

        df_export_src = (df_f_vista if not df_f_vista.empty else df_f)[cols_export].copy()
        a2.download_button(
            "⬇️ Descargar CSV",
            # Se genera solo al pulsar (no en cada interacción).
            data=lambda: df_export_src.to_csv(index=False).encode("utf-8"),
            file_name="historial_senales.csv",
            mime="text/csv",
            key="btn_descargar_historial_csv",
            use_container_width=True,
        )

        def _vaciar_historial_cb() -> None:
            df_actual = SignalHistoryManager.cargar_historial()
            suprimidas = set(st.session_state.get("_senales_suprimidas", set()))
            if not df_actual.empty:
                for _, fila_b in df_actual.iterrows():
                    suprimidas.add(_clave_fila(fila_b))
            st.session_state["_senales_suprimidas"] = suprimidas
            SignalHistoryManager.limpiar_historial()
            st.session_state["chk_confirmar_vaciar_hist"] = False
            st.session_state["toggle_grabar_senales"] = False
            st.session_state["_prev_grabar_senales"] = False
            st.session_state["toggle_grabar_retrospectiva"] = False
            st.session_state["_prev_grabar_retrospectiva"] = False
            st.session_state.pop("_retro_sesion", None)
            st.session_state.pop("_retro_barrido_pendiente", None)
            st.session_state["_hist_editor_ver"] = int(st.session_state.get("_hist_editor_ver", 0)) + 1
            st.session_state["_aviso_historial_vaciado"] = (
                "🗑️ Historial vaciado. Se pausó la grabación para no volver a registrar las señales actuales."
            )
            st.session_state["_historial_requiere_rerun_app"] = True

        confirmar_vaciar = a3.checkbox("Confirmar borrado total", key="chk_confirmar_vaciar_hist")
        a4.button(
            "🗑️ Vaciar historial",
            key="btn_vaciar_historial_senales",
            disabled=not confirmar_vaciar,
            use_container_width=True,
            on_click=_vaciar_historial_cb,
        )

        st.markdown("#### Resumen por Setup")
        if not df_f_vista.empty:
            df_resumen = self._resumen_por_setup(df_f_vista)
            st.dataframe(
                df_resumen,
                width="stretch",
                hide_index=True,
                column_config={
                    "Setup": st.column_config.TextColumn(
                        "Setup", help="Patrón detectado al generarse la señal."
                    ),
                    "Señales": st.column_config.NumberColumn(
                        "Señales", help="Total de señales grabadas con ese Setup (según los filtros actuales)."
                    ),
                    "A favor (%)": st.column_config.TextColumn(
                        "A favor (%)",
                        help="Porcentaje de señales evaluadas (A favor, En contra o Plano) que hoy van A favor.",
                    ),
                    "Var % prom.": st.column_config.TextColumn(
                        "Var % prom.",
                        help="Resultado medio actual de las señales del Setup, en % y ajustado a su dirección.",
                    ),
                    "Máx. a favor prom.": st.column_config.TextColumn(
                        "Máx. a favor prom.",
                        help="Promedio del mayor avance a favor (MFE) tras la señal: el potencial típico de ganancia.",
                    ),
                    "Máx. en contra prom.": st.column_config.TextColumn(
                        "Máx. en contra prom.",
                        help="Promedio del mayor retroceso en contra (MAE) tras la señal: cuánto suele moverse en tu contra antes de decidir.",
                    ),
                },
            )
        else:
            st.caption("Sin señales para resumir con los filtros actuales.")

        st.divider()
        self._render_calibracion_probabilidad(
            df_eval_hist=df_eval,
            datos_mtf=datos_mtf,
            marco_activo=marco_activo,
            advisor_activo=advisor_activo,
            params=params,
        )

        with expander_persistente(
            "🔎 Detalle de configuración grabada por señal",
            key="exp_hist_detalle_cfg",
            short_id="hdc",
            default_expanded=False,
        ):
            df_det_src = df_f_vista if not df_f_vista.empty else df_f
            etiquetas_detalle = [
                f"{r['fecha_ny']} {r['hora_ny']} · {r['ticker']} ({r['marco']}) · {r['veredicto']} [{r['id']}]"
                for _, r in df_det_src.iterrows()
            ]
            etq_elegida = st.selectbox(
                "Selecciona una señal:",
                options=etiquetas_detalle,
                key="hist_detalle_cfg_sel",
            )
            pos_det = etiquetas_detalle.index(etq_elegida)
            fila_det = df_det_src.iloc[pos_det]
            snap_raw = str(fila_det.get("config_snapshot", "") or "").strip()
            if not snap_raw:
                st.caption("Esta señal se grabó antes de activar el registro de configuración avanzada y contexto macro.")
            else:
                try:
                    snap_obj = json.loads(snap_raw)
                except Exception:
                    snap_obj = {}
                cm_obj = snap_obj.get("contexto_macro", {}) if isinstance(snap_obj, dict) else {}
                av_obj = snap_obj.get("ajustes_avanzados", {}) if isinstance(snap_obj, dict) else {}

                cd1, cd2 = st.columns(2)
                with cd1:
                    st.markdown("**🌐 Contexto Macro y Eventos**")
                    if not cm_obj.get("activo", True):
                        st.caption("Desactivado (multiplicador fijo 1.00)")
                    else:
                        modo_etq = _ETIQUETAS_MODO_MACRO.get(
                            str(cm_obj.get("modo", "-")).upper(), str(cm_obj.get("modo", "-"))
                        )
                        sesgo_etq = _ETIQUETAS_SESGO_MACRO.get(
                            str(cm_obj.get("sesgo", "-")).upper(), str(cm_obj.get("sesgo", "-"))
                        )
                        st.markdown(
                            f"- **Escena:** {cm_obj.get('escena', '-')}\n"
                            f"- **Entorno / Dirección:** {modo_etq} / {sesgo_etq}\n"
                            f"- **Multiplicador aplicado:** {cm_obj.get('mult_macro', '-')}\n"
                            f"- **Pausa inmediata noticia:** {'Sí' if cm_obj.get('pausa_inmediata_noticia') else 'No'}"
                            + (
                                f" ({cm_obj.get('alcance_pausa_noticia', '')}"
                                + (
                                    f": {cm_obj.get('tickers_pausa_noticia')}"
                                    if cm_obj.get("tickers_pausa_noticia")
                                    else ""
                                )
                                + ")"
                                if cm_obj.get("pausa_inmediata_noticia")
                                else ""
                            )
                            + f"\n- **Pausar cerca de eventos:** {'Sí' if cm_obj.get('bloquear_evento_macro') else 'No'} "
                            f"(±{cm_obj.get('ventana_macro_min', 15)} min · fuerza {cm_obj.get('mult_evento_macro', 0.65)})"
                        )
                        evs_act = cm_obj.get("eventos_activos") or []
                        if evs_act:
                            st.caption("Eventos activos en ese momento:")
                            st.dataframe(
                                pd.DataFrame(evs_act),
                                width="stretch",
                                hide_index=True,
                            )
                with cd2:
                    st.markdown("**🔧 Ajustes Avanzados**")
                    marcos_lst = ", ".join(av_obj.get("marcos_consenso_mtf") or []) or "-"
                    regla_mtf = "100% alineados" if av_obj.get("consenso_mtf_estricto", True) else "Mayoría (>50%)"
                    st.markdown(
                        f"- **Umbral confluencia:** {av_obj.get('umbral_veredicto', 7.0)} "
                        f"({'personalizado' if av_obj.get('usar_umbral_personalizado') else 'estándar'})\n"
                        f"- **MTF:** {'Activo' if av_obj.get('exigir_alineacion_mtf') else 'Apagado'}"
                        + (
                            f" · {av_obj.get('mtf_modo_seleccion', 'Automático')} ({marcos_lst}) · {regla_mtf}"
                            if av_obj.get("exigir_alineacion_mtf")
                            else ""
                        )
                        + f"\n- **Búsqueda 1D:** {av_obj.get('modo_busqueda_1d', '-') if av_obj.get('busqueda_direccional_1d') else 'Apagada'}\n"
                        f"- **Combustible (RVOL/ORB):** {'Activo' if av_obj.get('filtros_combustible_activos') else 'Apagado'}"
                        + (
                            f" (RVOL ≥ {av_obj.get('rvol_min_senal')}, Ruptura ≥ {av_obj.get('rvol_min_ruptura')}, ORB ≥ {av_obj.get('rango_orb_min_pct')}%)"
                            if av_obj.get("filtros_combustible_activos")
                            else ""
                        )
                        + f"\n- **Anti-chasing:** {'Activo' if av_obj.get('filtro_anti_chasing') else 'Apagado'}"
                        + (f" (máx. {av_obj.get('max_ext_vwap_atr')}× ATR)" if av_obj.get("filtro_anti_chasing") else "")
                        + f"\n- **Bloquear lateral / Calidad vela:** "
                        f"{'Sí' if av_obj.get('filtro_regimen_chop') else 'No'} / "
                        f"{'Sí' if av_obj.get('filtro_calidad_vela') else 'No'}\n"
                        f"- **Moduladores Confluencia:** "
                        f"Régimen={'Sí' if av_obj.get('mod_confluencia_regimen', av_obj.get('mult_estructura_activo', True)) else 'No'} · "
                        f"Setup={'Sí' if av_obj.get('mod_confluencia_setup', av_obj.get('mult_estructura_activo', True)) else 'No'} · "
                        f"RVOL={'Sí' if av_obj.get('mod_confluencia_rvol', True) else 'No'} · "
                        f"Ext+Espacio={'Sí' if av_obj.get('mod_confluencia_ext_espacio', True) else 'No'}\n"
                        f"- **Espacio libre:** {'Activo' if av_obj.get('filtro_espacio_niveles') else 'Apagado'} "
                        f"(TP ≥ {av_obj.get('espacio_min_tp_pct')}% / {av_obj.get('espacio_min_atr')} ATR · "
                        f"solo veredicto: {'Sí' if av_obj.get('espacio_solo_con_veredicto') else 'No'})\n"
                        f"- **Ponderación:** "
                        + (
                            f"Personalizada ({av_obj.get('peso_estrategias')}/{av_obj.get('peso_indicadores')}/{av_obj.get('peso_flujo')})"
                            if av_obj.get("ponderacion_personalizada_activa")
                            else "Estándar (50/30/20)"
                        )
                        + (
                            f"\n- **Desaceleración:** {av_obj.get('sensibilidad_desaceleracion', 'Balanceada')}"
                            + (
                                f" · Cierre auto: "
                                + " o ".join(
                                    [
                                        *(
                                            [f"Conf ≤ {av_obj.get('desac_umbral_confluencia_salida', 2.0):g}"]
                                            if av_obj.get("desac_salida_por_confluencia", True)
                                            else []
                                        ),
                                        *(
                                            [f"Impulso ≤ {int(round(float(av_obj.get('desac_umbral_impulso_salida', 20.0))))}%"]
                                            if av_obj.get("desac_salida_por_impulso", True)
                                            else []
                                        ),
                                    ]
                                    or ["Sin condiciones"]
                                )
                                if av_obj.get("desac_salida_personalizada_activa")
                                else ""
                            )
                            if av_obj.get("deteccion_desaceleracion_activa", True)
                            else "\n- **Desaceleración:** Apagada"
                        )
                    )
