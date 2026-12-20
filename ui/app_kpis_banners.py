"""Renderizado de KPIs superiores y avisos de riesgo de la pantalla principal."""
from __future__ import annotations

import pandas as pd
import streamlit as st
from sl_live_sync import recalcular_fila_ejecucion


def render_kpis(
    params: dict,
    marco_activo: str,
    cuadro_est: pd.DataFrame,
    scanner_df: pd.DataFrame,
    resumen_portafolio: dict | None = None,
    datos_mtf: dict | None = None,
) -> None:
    veredictos_norm = (
        cuadro_est["Veredicto"].astype(str).str.strip().str.upper()
        if "Veredicto" in cuadro_est.columns
        else pd.Series(dtype=str)
    )
    compras_accionables = cuadro_est[veredictos_norm.isin({"COMPRA", "LONG", "BUY"})]
    ventas_accionables = cuadro_est[veredictos_norm.isin({"VENTA", "SHORT", "SELL"})]
    compras_desac = cuadro_est[veredictos_norm == "COMPRA DESACELERANDO"]
    ventas_desac = cuadro_est[veredictos_norm == "VENTA DESACELERANDO"]
    accionables = cuadro_est[
        veredictos_norm.isin({"COMPRA", "LONG", "BUY", "VENTA", "SHORT", "SELL"})
    ]
    n_activas = int(len(accionables))

    lider_rvol = scanner_df.iloc[0]["Ticker"] if not scanner_df.empty else "-"
    rvol_top = scanner_df.iloc[0]["RVOL_Apertura"] if not scanner_df.empty else 0.0

    gestion_riesgo_activa = bool(params.get("gestion_riesgo_activa", True))
    capital = float(params.get("capital", 0.0) or 0.0)
    riesgo_por_op = capital * float(params.get("riesgo_pct", 0.0) or 0.0)
    cap_disp_kpi = (
        float(resumen_portafolio.get("capital_disponible_usd", capital))
        if (isinstance(resumen_portafolio, dict) and int(resumen_portafolio.get("n_abiertas", 0)) > 0)
        else None
    )

    riesgo_total = 0.0
    n_activas_con_cap = n_activas
    if gestion_riesgo_activa and n_activas > 0:
        if cap_disp_kpi is not None and isinstance(datos_mtf, dict):
            n_activas_con_cap = 0
            for _, fila_ac in accionables.iterrows():
                tk_ac = str(fila_ac.get("Ticker", "")).strip().upper()
                ver_ac = str(fila_ac.get("Veredicto", "")).strip()
                df_m_ac = datos_mtf.get(tk_ac, {}).get(marco_activo) if isinstance(datos_mtf.get(tk_ac), dict) else None
                px_ac, atr_ac = 0.0, 0.0
                if isinstance(df_m_ac, pd.DataFrame) and not df_m_ac.empty:
                    if "Close" in df_m_ac.columns:
                        s_c = pd.to_numeric(df_m_ac["Close"], errors="coerce").dropna()
                        if not s_c.empty:
                            px_ac = float(s_c.iloc[-1])
                    for col_a in ("ATR", "ATR_14"):
                        if col_a in df_m_ac.columns:
                            s_a = pd.to_numeric(df_m_ac[col_a], errors="coerce").dropna()
                            if not s_a.empty and float(s_a.iloc[-1]) > 0.0:
                                atr_ac = float(s_a.iloc[-1])
                                break
                orb_h_ac, orb_l_ac = None, None
                df_5m_ac = datos_mtf.get(tk_ac, {}).get("5m") if isinstance(datos_mtf.get(tk_ac), dict) else None
                if isinstance(df_5m_ac, pd.DataFrame) and not df_5m_ac.empty:
                    try:
                        fechas_5m_ac = (
                            df_5m_ac["Fecha"]
                            if "Fecha" in df_5m_ac.columns
                            else pd.Series(df_5m_ac.index.date, index=df_5m_ac.index)
                        )
                        orb_df_ac = df_5m_ac[
                            fechas_5m_ac == fechas_5m_ac.max()
                        ].between_time("09:30", "09:44")
                        if not orb_df_ac.empty:
                            orb_h_ac = float(orb_df_ac["High"].max())
                            orb_l_ac = float(orb_df_ac["Low"].min())
                    except Exception:
                        pass
                calc_ac = recalcular_fila_ejecucion(
                    precio=px_ac,
                    atr=atr_ac,
                    veredicto=ver_ac,
                    df_marco=df_m_ac,
                    orb_high=orb_h_ac,
                    orb_low=orb_l_ac,
                    params=params,
                    capital_disponible=cap_disp_kpi,
                )
                if calc_ac.get("accionable") and calc_ac.get("riesgo_usd") is not None:
                    riesgo_total += float(calc_ac["riesgo_usd"])
                    n_activas_con_cap += 1
        elif "Riesgo_USD" in accionables.columns:
            serie_r = pd.to_numeric(accionables["Riesgo_USD"], errors="coerce").dropna()
            riesgo_total = (
                float(serie_r.sum())
                if not serie_r.empty
                else float(n_activas * riesgo_por_op)
            )
        else:
            riesgo_total = float(n_activas * riesgo_por_op)
    pct_cta = (riesgo_total / capital) * 100.0 if (gestion_riesgo_activa and capital > 0.0) else 0.0

    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Marco", marco_activo)
    if len(compras_desac) > 0:
        try:
            col2.metric(
                "🟢 Compras",
                f"{len(compras_accionables)}",
                delta=f"{len(compras_desac)} desacelerando",
                delta_color="off",
                delta_arrow="off",
            )
        except TypeError:
            col2.metric(
                "🟢 Compras",
                f"{len(compras_accionables)}",
                delta=f"{len(compras_desac)} desacelerando",
                delta_color="off",
            )
    else:
        col2.metric("🟢 Compras", f"{len(compras_accionables)}")
    if len(ventas_desac) > 0:
        try:
            col3.metric(
                "🔴 Ventas",
                f"{len(ventas_accionables)}",
                delta=f"{len(ventas_desac)} desacelerando",
                delta_color="off",
                delta_arrow="off",
            )
        except TypeError:
            col3.metric(
                "🔴 Ventas",
                f"{len(ventas_accionables)}",
                delta=f"{len(ventas_desac)} desacelerando",
                delta_color="off",
            )
    else:
        col3.metric("🔴 Ventas", f"{len(ventas_accionables)}")
    col4.metric("Líder RVOL", f"{lider_rvol} {rvol_top:.1f}x")
    if not gestion_riesgo_activa:
        col5.metric(
            "Riesgo / op.",
            "Off",
            help="La gestión de riesgo está desactivada: actívala en 💼 Gestión de Riesgo (barra lateral) "
            "para ver el riesgo y el tamaño de cada operación.",
        )
    elif n_activas > 0:
        if cap_disp_kpi is not None and n_activas_con_cap == 0:
            delta_txt = "Sin capital disponible"
        else:
            delta_txt = f"{n_activas_con_cap} act · ${riesgo_total:,.0f} ({pct_cta:.1f}%)"
        try:
            col5.metric(
                "Riesgo / op.",
                f"${riesgo_por_op:,.2f}",
                delta=delta_txt,
                delta_color="inverse" if pct_cta > 2.0 else "off",
                delta_arrow="off",
            )
        except TypeError:
            col5.metric(
                "Riesgo / op.",
                f"${riesgo_por_op:,.2f}",
                delta=delta_txt,
                delta_color="inverse" if pct_cta > 2.0 else "off",
            )
    else:
        col5.metric(
            "Riesgo / op.",
            f"${riesgo_por_op:,.2f}",
        )

    slot_aviso_riesgo = st.empty()
    avisos_riesgo = []
    if gestion_riesgo_activa and (n_activas >= 3 or pct_cta > 2.0):
        if n_activas == 1:
            avisos_riesgo.append(
                f"⚠️ Riesgo elevado: hay **1** señal activa por "
                f"**\\${riesgo_total:,.2f}** (**{pct_cta:.2f}%** de la cuenta)."
            )
        else:
            avisos_riesgo.append(
                f"⚠️ Riesgo simultáneo: hay **{n_activas}** señales activas que suman "
                f"**\\${riesgo_total:,.2f}** (**{pct_cta:.2f}%** de la cuenta). "
                "Si los activos se mueven juntos (mismo sector o índice), considera elegir solo los de mejor confluencia o reducir tamaño."
            )
    if isinstance(resumen_portafolio, dict) and gestion_riesgo_activa:
        r_ab = float(resumen_portafolio.get("riesgo_abierto_usd", 0.0))
        r_ab_pct = float(resumen_portafolio.get("riesgo_abierto_pct", 0.0))
        n_ab = int(resumen_portafolio.get("n_abiertas", 0))
        if n_ab > 0 and r_ab_pct > 2.0:
            avisos_riesgo.append(
                f"💼 Riesgo abierto real elevado: tus **{n_ab}** posiciones activas comprometen "
                f"**\\${r_ab:,.2f}** (**{r_ab_pct:.2f}%** de la cuenta)."
            )
    if avisos_riesgo:
        slot_aviso_riesgo.warning("  \n".join(avisos_riesgo))
    else:
        slot_aviso_riesgo.empty()

