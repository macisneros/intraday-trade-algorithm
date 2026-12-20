"""Filas y textos de la pestaña 6️⃣ Posiciones y Diario, sin Streamlit.

Compartidos por la interfaz Streamlit (`ui/posiciones_abiertas_view.py`, `ui/posiciones_diario_view.py`)
y la API (`api/rutas/posiciones.py`).
"""
from __future__ import annotations

from nucleo.posiciones_logica import (
    _etiqueta_estado_abierta,
    _fmt_fecha_ny,
    _fmt_precio,
    _fmt_precio_md,
    _fmt_qty,
    _fmt_r,
    _fmt_signed_pct,
    _fmt_signed_usd,
)

EVENTOS_ALERTA = ("SL_TOCADO", "TP_TOCADO", "SL_Y_TP_MISMA_VELA", "CONDICION_CIERRE")


def fila_abierta(ev: dict) -> dict:
    """Fila de la tabla «📌 Posiciones Abiertas»."""
    mfe_txt = _fmt_signed_pct(ev.get("mfe_pct")) if ev.get("mfe_pct") is not None else "-"
    mae_txt = f"-{float(ev['mae_pct']):.2f}%" if ev.get("mae_pct") is not None else "-"
    return {
        "Ticker": ev["ticker"],
        "Tipo": "🧪 Ficticia" if ev.get("ficticia") else "Real",
        "Dir.": ev["direccion"],
        "Entrada NY": _fmt_fecha_ny(ev.get("entrada_ts", "")),
        "Setup": ev.get("setup", "-"),
        "Cant.": _fmt_qty(ev.get("cantidad")),
        "Entrada": _fmt_precio(ev.get("precio_entrada")),
        "Actual": _fmt_precio(ev.get("precio_actual")),
        "SL": _fmt_precio(ev.get("sl")),
        "TP": _fmt_precio(ev.get("tp")),
        "PnL $": _fmt_signed_usd(ev.get("pnl_usd")),
        "PnL %": _fmt_signed_pct(ev.get("pnl_pct")),
        "R": _fmt_r(ev.get("r_actual")),
        "Riesgo $": _fmt_precio(ev.get("riesgo_abierto_usd")),
        "MFE / MAE": f"{mfe_txt} / {mae_txt}" if ev.get("velas_barridas", 0) > 0 else "Reciente",
        "Veredicto": ev.get("veredicto_motor", "-"),
        "Salida Cond.": ev.get("condicion_resumen", "-"),
        "Estado": _etiqueta_estado_abierta(ev),
    }


def fila_cerrada(p: dict) -> dict:
    """Fila de la tabla del «📒 Diario de Operaciones Cerradas»."""
    mot_val_d = str(p.get("motivo_cierre", "-") or "-")
    mot_ui_d = f"✂️ {mot_val_d}" if p.get("es_parcial") else mot_val_d
    return {
        "Salida NY": _fmt_fecha_ny(p.get("salida_ts", "")),
        "Ticker": p["ticker"],
        "Tipo": "🧪 Ficticia" if p.get("ficticia") else "Real",
        "Dir.": p["direccion"],
        "Setup": p.get("setup", "-"),
        "Marco": p.get("marco", "-"),
        "Entrada": _fmt_precio(p.get("precio_entrada")),
        "Salida": _fmt_precio(p.get("precio_salida")),
        "Cant.": _fmt_qty(p.get("cantidad")),
        "Motivo": mot_ui_d,
        "PnL $": _fmt_signed_usd(p.get("pnl_usd_realizado")),
        "PnL %": _fmt_signed_pct(p.get("pnl_pct_realizado")),
        "R": _fmt_r(p.get("r_realizado")),
        "Nota": p.get("nota", ""),
    }


def _detalle_extremo(extr_txt: str, ext_vela, ext_global) -> str:
    if ext_vela is not None and ext_global is not None and abs(float(ext_vela) - float(ext_global)) >= 0.005:
        return f"{extr_txt} vela {_fmt_precio_md(ext_vela)} · {extr_txt} posterior {_fmt_precio_md(ext_global)}"
    return f"{extr_txt} vela {_fmt_precio_md(ext_vela if ext_vela is not None else ext_global)}"


def alerta_salida(ev: dict, marco_activo_cfg: str) -> tuple[str, str]:
    """(nivel, texto markdown) de una alerta de salida: nivel es `error`, `success` o `warning`."""
    tk = ev["ticker"]
    dir_txt = ev["direccion"]
    pref_fict_al = "🧪 [Ficticia] " if bool(ev.get("ficticia", False)) else ""
    crit = ev["evento_critico"]
    p_act = ev.get("precio_actual")
    if crit == "SL_Y_TP_MISMA_VELA":
        return "error", (
            f"⚠️ {pref_fict_al}**{tk} ({dir_txt})** cruzó tanto tu **SL ({_fmt_precio_md(ev.get('sl'))})** como tu "
            f"**TP ({_fmt_precio_md(ev.get('tp'))})** en la misma vela **{ev.get('sl_tocado_etq')}** "
            f"(precio actual: {_fmt_precio_md(p_act)}). Verifica tu ejecución real en el bróker."
        )
    if crit == "SL_TOCADO":
        extr_txt = "mínimo" if dir_txt == "LONG" else "máximo"
        reb_txt = " — **el precio rebotó después**" if ev.get("reboto_tras_sl") else ""
        detalle_ext = _detalle_extremo(extr_txt, ev.get("sl_extremo_vela"), ev.get("sl_extremo"))
        return "error", (
            f"🚨 {pref_fict_al}**{tk} ({dir_txt})** cruzó tu **SL ({_fmt_precio_md(ev.get('sl'))})** en la vela "
            f"**{ev.get('sl_tocado_etq')}** ({detalle_ext} · "
            f"precio actual {_fmt_precio_md(p_act)}{reb_txt})."
        )
    if crit == "TP_TOCADO":
        extr_txt = "máximo" if dir_txt == "LONG" else "mínimo"
        ret_txt = " — **el precio retrocedió después**" if ev.get("retrocedio_tras_tp") else ""
        detalle_ext = _detalle_extremo(extr_txt, ev.get("tp_extremo_vela"), ev.get("tp_extremo"))
        return "success", (
            f"🎯 {pref_fict_al}**{tk} ({dir_txt})** alcanzó tu **TP ({_fmt_precio_md(ev.get('tp'))})** en la vela "
            f"**{ev.get('tp_tocado_etq')}** ({detalle_ext} · "
            f"precio actual {_fmt_precio_md(p_act)}{ret_txt})."
        )
    motivos_c = list(ev.get("condicion_motivos") or [])
    detalle_c = " · ".join(motivos_c) if motivos_c else str(ev.get("condicion_resumen", "Condición"))
    marco_c = ev.get("condicion_marco") or ev.get("marco", marco_activo_cfg)
    return "warning", (
        f"⚡ {pref_fict_al}**{tk} ({dir_txt})** cumplió tu condición de salida en **{marco_c}** "
        f"(`{ev.get('condicion_logica', 'O')}`): **{detalle_c}** "
        f"(precio actual {_fmt_precio_md(p_act)})."
    )
