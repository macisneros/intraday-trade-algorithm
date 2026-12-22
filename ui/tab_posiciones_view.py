"""Fachada de la pestaña 6️⃣ Posiciones sobre `nucleo/posiciones_logica.py` y `ui/posiciones_*`."""
from __future__ import annotations

import pandas as pd
import streamlit as st

from nucleo.posiciones_logica import (  # noqa: F401
    _estilo_estado_col as _estilo_estado_col_fn,
    _estilo_pnl_col as _estilo_pnl_col_fn,
    _estilo_tipo_col as _estilo_tipo_col_fn,
    _etiqueta_estado_abierta,
    _extraer_impulso_pct_de_fila_motor,
    _fmt_fecha_ny,
    _fmt_precio,
    _fmt_precio_md,
    _fmt_qty,
    _fmt_r,
    _fmt_signed_pct,
    _fmt_signed_usd,
    _fmt_signed_usd_md,
    calcular_cantidad_desde_monto,
)
from positions_manager import CONDICIONES_CIERRE_DEFAULT, PositionManager
from ui.posiciones_abiertas_view import render_alertas_y_kpis, render_tabla_abiertas_y_eod
from ui.posiciones_alta_view import render_registrar_nueva_posicion
from ui.posiciones_diario_view import render_diario_cerradas
from ui.posiciones_gestion_view import render_gestion_posicion_abierta
from ui.posiciones_widgets import (  # noqa: F401
    _COND_KEYS_SUFIJOS,
    _escribir_condiciones_en_session_state,
    _metric_sin_flecha,
    _obtener_fila_motor_para_preview,
    _render_editor_condiciones_cierre,
    _rerun_app,
    _resolver_accion_posicion_existente,
    extraer_plan_ticker_desde_tablero,
    render_campo_tamano_posicion,
)
from ui.state_manager import IntradayStateManager

_TAB_POSICIONES_REV = 4


class TabPosicionesView:
    """Pestaña 6️⃣ Posiciones: tracking real de posiciones abiertas, SL/TP por barrido y diario de cerradas."""

    @staticmethod
    def _estilo_pnl_col(val):
        return _estilo_pnl_col_fn(val)

    @staticmethod
    def _estilo_estado_col(val):
        return _estilo_estado_col_fn(val)

    @staticmethod
    def _estilo_tipo_col(val):
        return _estilo_tipo_col_fn(val)

    def render(
        self,
        *,
        params: dict,
        datos_mtf_raw: dict | None,
        cuadro_est: pd.DataFrame | None,
        evaluaciones_abiertas: list[dict],
        posiciones_cerradas: list[dict],
        resumen_portafolio: dict,
        modo_replay: bool = False,
        motor_por_tk_marco: dict | None = None,
        advisor_activo=None,
        limite_diario: dict | None = None,
        datos_mtf: dict | None = None,
        replay_ts_iso: str | None = None,
    ) -> None:
        st.subheader("💼 Posiciones Activas y Diario de Operaciones")
        desac_activa_cfg = bool(params.get("deteccion_desaceleracion_activa", True))
        marco_activo_cfg = str(params.get("marco", "5m") or "5m")
        replay_ficticias = bool(
            modo_replay and params.get("replay_operaciones_ficticias", False)
        )
        replay_ts_iso_eff = (
            str(replay_ts_iso or params.get("replay_ts_iso") or "").strip() or None
        )
        etq_replay_ny = ""
        if modo_replay and replay_ts_iso_eff:
            try:
                etq_replay_ny = (
                    pd.Timestamp(replay_ts_iso_eff)
                    .tz_convert("America/New_York")
                    .strftime("%Y-%m-%d %H:%M NY")
                )
            except Exception:
                etq_replay_ny = replay_ts_iso_eff
        if limite_diario is None:
            limite_diario = PositionManager.evaluar_limite_perdida_diaria(
                evaluaciones_abiertas,
                posiciones_cerradas,
                capital_cuenta=float(params.get("capital", 25000.0)),
                activo=bool(
                    params.get("gestion_riesgo_activa", True)
                    and params.get("limite_perdida_diaria_activo", False)
                ),
                tipo_limite=str(params.get("limite_perdida_diaria_tipo", "%")),
                valor_limite=float(params.get("limite_perdida_diaria_valor", 2.0)),
                max_perdidas_seguidas=int(params.get("limite_perdidas_seguidas", 0)),
                max_operaciones_dia=int(params.get("limite_operaciones_dia", 0) or 0),
                pausa_perdidas_seguidas=int(params.get("pausa_perdidas_seguidas", 0) or 0),
                pausa_minutos=int(params.get("pausa_minutos", 30) or 30),
                incluir_flotante=bool(params.get("limite_perdida_incluir_flotante", True)),
            )
        limite_diario_alcanzado = bool(
            isinstance(limite_diario, dict) and limite_diario.get("alcanzado")
        )

        if modo_replay and replay_ficticias:
            st.info(
                f"⏪ **Modo Replay + 🧪 Backtesting activo ({etq_replay_ny or 'Replay'})** — "
                "Tus posiciones reales permanecen protegidas con los últimos precios descargados. "
                "Las posiciones marcadas como **🧪 Ficticia** se abren, evalúan paso a paso y cierran usando las velas del Replay."
            )
        elif modo_replay:
            st.info(
                "⏪ **Modo Replay activo** — Tus posiciones reales se muestran con los últimos precios descargados "
                "(sin mezclarse con las velas históricas del Replay). El auto-refresco y las notificaciones `ntfy` "
                "permanecen en pausa hasta volver a **⏹️ Vivo**, momento en que se barrerán todas las velas posteriores a la entrada."
            )

        slot_fb = st.empty()
        fb = st.session_state.pop("_posiciones_feedback", None)
        if isinstance(fb, (tuple, list)) and len(fb) == 2:
            nivel, msg = fb
            if nivel == "success":
                slot_fb.success(msg)
            elif nivel == "warning":
                slot_fb.warning(msg)
            elif nivel == "error":
                slot_fb.error(msg)
            else:
                slot_fb.info(msg)
        else:
            slot_fb.empty()

        # 1) Alertas críticas de salida y 2) KPIs de posiciones abiertas
        gestion_riesgo_activa, cap_disp_tot = render_alertas_y_kpis(
            params=params,
            evaluaciones_abiertas=evaluaciones_abiertas,
            resumen_portafolio=resumen_portafolio,
            marco_activo_cfg=marco_activo_cfg,
            modo_replay=modo_replay,
            replay_ts_iso_eff=replay_ts_iso_eff,
        )

        cond_tpl_default = IntradayStateManager._parsear_condiciones_cierre_default(
            st.session_state.get(
                "condiciones_cierre_default",
                params.get("condiciones_cierre_default", CONDICIONES_CIERRE_DEFAULT),
            )
        )
        tpl_ver_actual = int(st.session_state.get("_pos_cond_tpl_ver", 0))
        chunckie_cond_ver = int(st.session_state.get("_pos_cond_chunckie_ver", 0))

        # 3) Tabla de posiciones abiertas, cierre masivo EOD y panel de gestión rápida
        if not evaluaciones_abiertas:
            st.info(
                "No tienes posiciones abiertas en este momento. Puedes registrar una abajo desde una señal del radar o de forma manual."
            )
        else:
            render_tabla_abiertas_y_eod(
                params=params,
                evaluaciones_abiertas=evaluaciones_abiertas,
                desac_activa_cfg=desac_activa_cfg,
                modo_replay=modo_replay,
                replay_ficticias=replay_ficticias,
                replay_ts_iso_eff=replay_ts_iso_eff,
                etq_replay_ny=etq_replay_ny,
            )
            render_gestion_posicion_abierta(
                params=params,
                datos_mtf_raw=datos_mtf_raw,
                datos_mtf=datos_mtf,
                cuadro_est=cuadro_est,
                evaluaciones_abiertas=evaluaciones_abiertas,
                motor_por_tk_marco=motor_por_tk_marco,
                advisor_activo=advisor_activo,
                desac_activa_cfg=desac_activa_cfg,
                marco_activo_cfg=marco_activo_cfg,
                modo_replay=modo_replay,
                replay_ts_iso_eff=replay_ts_iso_eff,
                etq_replay_ny=etq_replay_ny,
                gestion_riesgo_activa=gestion_riesgo_activa,
                cond_tpl_default=cond_tpl_default,
                tpl_ver_actual=tpl_ver_actual,
                chunckie_cond_ver=chunckie_cond_ver,
            )

        st.divider()

        # 4) Abrir nueva posición (desde señal/radar o entrada manual)
        render_registrar_nueva_posicion(
            params=params,
            datos_mtf_raw=datos_mtf_raw,
            datos_mtf=datos_mtf,
            cuadro_est=cuadro_est,
            evaluaciones_abiertas=evaluaciones_abiertas,
            posiciones_cerradas=posiciones_cerradas,
            motor_por_tk_marco=motor_por_tk_marco,
            advisor_activo=advisor_activo,
            desac_activa_cfg=desac_activa_cfg,
            marco_activo_cfg=marco_activo_cfg,
            modo_replay=modo_replay,
            replay_ficticias=replay_ficticias,
            replay_ts_iso_eff=replay_ts_iso_eff,
            etq_replay_ny=etq_replay_ny,
            gestion_riesgo_activa=gestion_riesgo_activa,
            cap_disp_tot=cap_disp_tot,
            limite_diario=limite_diario,
            limite_diario_alcanzado=limite_diario_alcanzado,
            cond_tpl_default=cond_tpl_default,
            tpl_ver_actual=tpl_ver_actual,
            chunckie_cond_ver=chunckie_cond_ver,
        )

        st.divider()

        # 5) Diario de posiciones cerradas y estadísticas reales
        render_diario_cerradas(
            params=params,
            posiciones_cerradas=posiciones_cerradas,
        )
