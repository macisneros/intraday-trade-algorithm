"""Renderizado de KPIs superiores y avisos de riesgo de la pantalla principal."""
from __future__ import annotations

import pandas as pd
import streamlit as st
from nucleo.cuadro_ejecucion import calcular_kpis


def render_kpis(
    params: dict,
    marco_activo: str,
    cuadro_est: pd.DataFrame,
    scanner_df: pd.DataFrame,
    resumen_portafolio: dict | None = None,
    datos_mtf: dict | None = None,
) -> None:
    kpis = calcular_kpis(
        params=params,
        marco_activo=marco_activo,
        cuadro_est=cuadro_est,
        scanner_df=scanner_df,
        resumen_portafolio=resumen_portafolio,
        datos_mtf=datos_mtf,
    )
    compras_accionables = range(kpis["compras"])
    ventas_accionables = range(kpis["ventas"])
    compras_desac = range(kpis["compras_desacelerando"])
    ventas_desac = range(kpis["ventas_desacelerando"])
    n_activas = kpis["n_activas"]
    n_activas_con_cap = kpis["n_activas_con_capital"]
    lider_rvol = kpis["lider_rvol"]
    rvol_top = kpis["rvol_top"]
    gestion_riesgo_activa = kpis["gestion_riesgo_activa"]
    riesgo_por_op = kpis["riesgo_por_op"]
    riesgo_total = kpis["riesgo_total"]
    pct_cta = kpis["pct_cta"]
    cap_disp_kpi = kpis["cap_disp_kpi"]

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

