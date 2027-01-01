"""Filas y textos de la pestaña 6️⃣ Posiciones y Diario, sin Streamlit.

Compartidos por la interfaz Streamlit (`ui/posiciones_abiertas_view.py`, `ui/posiciones_diario_view.py`, `ui/posiciones_widgets.py`)
y la API (`api/rutas/posiciones.py`).
"""
from __future__ import annotations

from datetime import datetime
import math
import numpy as np
import pandas as pd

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
from nucleo import pares
from nucleo.partes_entrada import tolerancia
from positions_manager import TZ_NY, PositionManager

EVENTOS_ALERTA = ("SL_TOCADO", "TP_TOCADO", "SL_Y_TP_MISMA_VELA", "CONDICION_CIERRE")


def texto_plan(estado: dict | None, ticker: str = "") -> str:
    """Columna «Plan»: cuánto llevas de la entrada por partes y cuál es el siguiente paso de la salida.

    `estado` es el de la tarjeta del modo básico (`_posiciones_basico`), para que ambos modos digan lo mismo."""
    if not isinstance(estado, dict):
        return "-"
    trozos: list[str] = []
    total, compradas = estado.get("total"), estado.get("compradas")
    if total and compradas is not None:
        if float(compradas) + tolerancia(total) >= float(total):
            if int(estado.get("partes") or 1) > 1:
                trozos.append("🪜 completa")
        elif estado.get("siguiente"):
            pausa = estado["siguiente"].get("pausa")
            trozos.append(f"🪜 {_fmt_qty(compradas, ticker)} de {_fmt_qty(total, ticker)}" + (f" (⏸️ {pausa})" if pausa else ""))
        else:
            trozos.append("🪜 terminada")
    tramos = (estado.get("salida") or {}).get("tramos") or []
    if (estado.get("salida") or {}).get("sin_objetivo"):
        trozos.append("🏁 sin objetivo")
        tramos = []
    for i, t in enumerate(tramos):
        if i == len(tramos) - 1:
            trozos.append("🏁 resto en el objetivo" if i else "🏁 todo en el objetivo")
        elif t.get("estado") == "pendiente":
            trozos.append(f"🏁 cerrar parte en +{float(t.get('r') or 0):g}R")
            break
        elif not t.get("stop_hecho"):
            trozos.append("🏁 falta subir el Stop")
            break
    return " · ".join(trozos) or "-"


def setup_con_portafolio(p: dict, portafolios: dict[str, str]) -> str:
    """El setup y, si es de un portafolio guardado, cuál (`capturas_portafolio.etiqueta`)."""
    setup, suyo = p.get("setup", "-"), portafolios.get(p.get("portafolio_id") or "")
    if not suyo:
        return setup
    return suyo if setup in ("", "-", "Portafolio") else f"{setup} · {suyo}"


def texto_apalancamiento(p: dict) -> str:
    """«×10» si la operación va apalancada; «» si no."""
    try:
        lev = float(p.get("apalancamiento") or 1.0)
    except (TypeError, ValueError):
        return ""
    return f"×{lev:g}" if lev > 1.0 else ""


def pct_sobre_puesto(pct, p: dict, precio=None) -> float | None:
    """⚖️ Ese % de movimiento del precio, sobre el dinero que pusiste: con ×20, veinte veces más. Sin apalancar, el mismo.
    Con `precio` (el de salida o el de ahora) se calcula de nuevo, para no multiplicar el redondeo del guardado."""
    if pct is None:
        return None
    lev = pares.apalancamiento_de(p["ticker"], p.get("apalancamiento"))
    if lev <= 1.0:
        return pct
    entrada = float(p.get("precio_entrada") or 0.0)
    if precio and entrada > 0.0:
        pct = (float(precio) - entrada) / entrada * 100.0 * (1.0 if str(p.get("direccion", "LONG")).upper() == "LONG" else -1.0)
    return float(pct) * lev


def fila_abierta(ev: dict, plan: str | None = "-") -> dict:
    """Fila de la tabla «📌 Posiciones Abiertas». Con `plan` None no lleva la columna «Plan»."""
    mfe_txt = _fmt_signed_pct(pct_sobre_puesto(ev["mfe_pct"], ev)) if ev.get("mfe_pct") is not None else "-"
    mae_txt = f"-{float(pct_sobre_puesto(ev['mae_pct'], ev)):.2f}%" if ev.get("mae_pct") is not None else "-"
    fila = {
        "Ticker": ev["ticker"],
        "Tipo": "🧪 Ficticia" if ev.get("ficticia") else "Real",
        "Dir.": ev["direccion"],
        "Entrada NY": _fmt_fecha_ny(ev.get("entrada_ts", "")),
        "Setup": ev.get("setup", "-"),
        "Cant.": " · ".join(x for x in (_fmt_qty(ev.get("cantidad"), ev["ticker"]), texto_apalancamiento(ev)) if x),
        "Entrada": _fmt_precio(ev.get("precio_entrada"), ev["ticker"]),
        "Actual": _fmt_precio(ev.get("precio_actual"), ev["ticker"]),
        "SL": _fmt_precio(ev.get("sl"), ev["ticker"]),
        "TP": _fmt_precio(ev.get("tp"), ev["ticker"]),
        "Plan": plan,
        "PnL $": _fmt_signed_usd(ev.get("pnl_usd")),
        "PnL %": _fmt_signed_pct(pct_sobre_puesto(ev.get("pnl_pct"), ev, ev.get("precio_actual"))),
        "R": _fmt_r(ev.get("r_actual")),
        "Riesgo $": _fmt_precio(ev.get("riesgo_abierto_usd")),
        "MFE / MAE": f"{mfe_txt} / {mae_txt}" if ev.get("velas_barridas", 0) > 0 else "Reciente",
        "Veredicto": ev.get("veredicto_motor", "-"),
        "Salida Cond.": ev.get("condicion_resumen", "-"),
        "Estado": _etiqueta_estado_abierta(ev),
    }
    if plan is None:
        del fila["Plan"]
    return fila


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
        "Entrada": _fmt_precio(p.get("precio_entrada"), p["ticker"]),
        "Salida": _fmt_precio(p.get("precio_salida"), p["ticker"]),
        "Cant.": " · ".join(x for x in (_fmt_qty(p.get("cantidad"), p["ticker"]), texto_apalancamiento(p)) if x),
        # 💵 Lo que pusiste en esas acciones al entrar (con apalancamiento, el margen que retuvo).
        "Monto $": _fmt_precio(pares.ocupa_posicion(p)),
        "Motivo": mot_ui_d,
        "PnL $": _fmt_signed_usd(p.get("pnl_usd_realizado")),
        "PnL %": _fmt_signed_pct(pct_sobre_puesto(p.get("pnl_pct_realizado"), p, p.get("precio_salida"))),
        "R": _fmt_r(p.get("r_realizado")),
        "Nota": p.get("nota", ""),
    }


def _detalle_extremo(extr_txt: str, ext_vela, ext_global, ticker: str) -> str:
    if ext_vela is not None and ext_global is not None and abs(float(ext_vela) - float(ext_global)) >= pares.tolerancia(ext_vela, ticker, 0.005):
        return f"{extr_txt} vela {_fmt_precio_md(ext_vela, ticker)} · {extr_txt} posterior {_fmt_precio_md(ext_global, ticker)}"
    return f"{extr_txt} vela {_fmt_precio_md(ext_vela if ext_vela is not None else ext_global, ticker)}"


def alerta_salida(ev: dict, marco_activo_cfg: str) -> tuple[str, str]:
    """(nivel, texto markdown) de una alerta de salida: nivel es `error`, `success` o `warning`."""
    tk = ev["ticker"]
    dir_txt = ev["direccion"]
    pref_fict_al = "🧪 [Ficticia] " if bool(ev.get("ficticia", False)) else ""
    crit = ev["evento_critico"]
    p_act = ev.get("precio_actual")
    if crit == "SL_Y_TP_MISMA_VELA":
        return "error", (
            f"⚠️ {pref_fict_al}**{tk} ({dir_txt})** cruzó tanto tu **SL ({_fmt_precio_md(ev.get('sl'), tk)})** como tu "
            f"**TP ({_fmt_precio_md(ev.get('tp'), tk)})** en la misma vela **{ev.get('sl_tocado_etq')}** "
            f"(precio actual: {_fmt_precio_md(p_act, tk)}). Verifica tu ejecución real en el bróker."
        )
    if crit == "SL_TOCADO":
        extr_txt = "mínimo" if dir_txt == "LONG" else "máximo"
        reb_txt = " — **el precio rebotó después**" if ev.get("reboto_tras_sl") else ""
        detalle_ext = _detalle_extremo(extr_txt, ev.get("sl_extremo_vela"), ev.get("sl_extremo"), tk)
        return "error", (
            f"🚨 {pref_fict_al}**{tk} ({dir_txt})** cruzó tu **SL ({_fmt_precio_md(ev.get('sl'), tk)})** en la vela "
            f"**{ev.get('sl_tocado_etq')}** ({detalle_ext} · "
            f"precio actual {_fmt_precio_md(p_act, tk)}{reb_txt})."
        )
    if crit == "TP_TOCADO":
        extr_txt = "máximo" if dir_txt == "LONG" else "mínimo"
        ret_txt = " — **el precio retrocedió después**" if ev.get("retrocedio_tras_tp") else ""
        detalle_ext = _detalle_extremo(extr_txt, ev.get("tp_extremo_vela"), ev.get("tp_extremo"), tk)
        return "success", (
            f"🎯 {pref_fict_al}**{tk} ({dir_txt})** alcanzó tu **TP ({_fmt_precio_md(ev.get('tp'), tk)})** en la vela "
            f"**{ev.get('tp_tocado_etq')}** ({detalle_ext} · "
            f"precio actual {_fmt_precio_md(p_act, tk)}{ret_txt})."
        )
    motivos_c = list(ev.get("condicion_motivos") or [])
    detalle_c = " · ".join(motivos_c) if motivos_c else str(ev.get("condicion_resumen", "Condición"))
    marco_c = ev.get("condicion_marco") or ev.get("marco", marco_activo_cfg)
    return "warning", (
        f"⚡ {pref_fict_al}**{tk} ({dir_txt})** cumplió tu condición de salida en **{marco_c}** "
        f"(`{ev.get('condicion_logica', 'O')}`): **{detalle_c}** "
        f"(precio actual {_fmt_precio_md(p_act, tk)})."
    )


def detalle_alerta_salida(ev: dict, marco_activo_cfg: str) -> dict:
    """Devuelve nivel, texto y acciones sugeridas (motivo, precio, ignorar) de una alerta de salida."""
    nivel, texto = alerta_salida(ev, marco_activo_cfg)
    crit = ev["evento_critico"]
    p_act = ev.get("precio_actual")
    ult_ts = str(ev.get("ultima_vela_ts") or "")
    nota_cierre = None
    if crit == "SL_Y_TP_MISMA_VELA":
        motivo_sug = "SL"
        precio_sug = float(ev.get("sl") or p_act or ev["precio_entrada"])
        nivel_ignorar = "AMBOS"
        salida_ts_sug = str(ev.get("sl_tocado_ts") or ult_ts)
    elif crit == "SL_TOCADO":
        motivo_sug = "Breakeven" if ev.get("en_breakeven") else "SL"
        precio_sug = float(ev.get("sl") or p_act or ev["precio_entrada"])
        nivel_ignorar = "SL"
        salida_ts_sug = str(ev.get("sl_tocado_ts") or ult_ts)
    elif crit == "TP_TOCADO":
        motivo_sug = "TP"
        precio_sug = float(ev.get("tp") or p_act or ev["precio_entrada"])
        nivel_ignorar = "TP"
        salida_ts_sug = str(ev.get("tp_tocado_ts") or ult_ts)
    else:
        motivos_c = list(ev.get("condicion_motivos") or [])
        detalle_c = " · ".join(motivos_c) if motivos_c else str(ev.get("condicion_resumen", "Condición"))
        marco_c = ev.get("condicion_marco") or ev.get("marco", marco_activo_cfg)
        motivo_sug = "Condición"
        precio_sug = float(p_act or ev["precio_entrada"])
        nivel_ignorar = "CONDICION"
        salida_ts_sug = ult_ts
        nota_base_al = str(ev.get("nota", "") or "").strip()
        tag_c = f"Condición ({marco_c}): {detalle_c}"
        nota_cierre = f"{nota_base_al} | {tag_c}" if nota_base_al else tag_c

    es_cond = nivel_ignorar == "CONDICION"
    return {
        "id": ev["id"],
        "ticker": ev["ticker"],
        "direccion": ev["direccion"],
        "ficticia": bool(ev.get("ficticia", False)),
        "evento_critico": crit,
        "nivel": nivel,
        "texto": texto,
        "motivo_sugerido": motivo_sug,
        "precio_sugerido": pares.redondear(precio_sug, ev["ticker"]) if pares.clase(ev["ticker"]) else max(0.01, round(precio_sug, 2)),
        "nivel_ignorar": nivel_ignorar,
        "salida_ts_sugerido": salida_ts_sug,
        "ultima_vela_ts": ult_ts,
        "hasta_ts_ignorar": (str(ev.get("vela_motor_ts") or "") if es_cond else "") or ult_ts,
        "nota_cierre": nota_cierre,
        "etiqueta_ignorar": (
            "👁️ Mantener abierta (ignorar vela)" if es_cond else "👁️ Mantener abierta (ignorar toque)"
        ),
        "ayuda_ignorar": (
            f"Quita esta alerta hasta la siguiente vela de {ev.get('condicion_marco') or ev.get('marco', marco_activo_cfg)}; "
            "entonces vuelve a salir aquí si se sigue cumpliendo."
            if es_cond
            else "Marca este toque previo como revisado; volverá a avisarte solo si una nueva vela cruza el nivel."
        ),
    }


def extraer_plan_ticker_desde_tablero(
    ticker: str,
    cuadro_est: pd.DataFrame | None,
    datos_mtf: dict | None,
    params: dict,
    direccion_override: str | None = None,
    posiciones_abiertas: list[dict] | None = None,
) -> dict:
    """Extrae precio, dirección, acciones, SL, TP y Setup sugeridos para un ticker del radar."""
    tk = str(ticker or "").strip().upper()
    marco = str(params.get("marco", "5m") or "5m")
    ts_ult, precio_ult = PositionManager.obtener_ultima_vela_ny(
        datos_mtf, tk, marco_preferido=marco
    )
    p_base = pares.redondear(precio_ult, tk) if precio_ult is not None else 100.0
    plan = {
        "ticker": tk,
        "direccion": "LONG",
        "precio_entrada": p_base,
        "cantidad": 10.0,
        "sl": 0.0,
        "tp": 0.0,
        "setup": "-",
        "marco": marco,
        "veredicto": "NEUTRAL",
        "confluencia": None,
        "entrada_ts": ts_ult.isoformat() if ts_ult is not None else datetime.now(TZ_NY).replace(microsecond=0).isoformat(),
    }

    if isinstance(cuadro_est, pd.DataFrame) and not cuadro_est.empty and "Ticker" in cuadro_est.columns:
        coinc = cuadro_est[cuadro_est["Ticker"].astype(str).str.upper() == tk]
        if not coinc.empty:
            fila = coinc.iloc[0]
            ver = str(fila.get("Veredicto", "NEUTRAL") or "NEUTRAL").strip()
            plan["veredicto"] = ver
            plan["setup"] = str(fila.get("Setup", "-") or "-").strip() or "-"
            try:
                conf_v = float(fila.get("Score_Total"))
                if np.isfinite(conf_v):
                    plan["confluencia"] = conf_v
            except (TypeError, ValueError):
                pass

            ver_up = ver.upper()
            if ver_up.startswith("VENTA"):
                plan["direccion"] = "SHORT"
            elif ver_up.startswith("COMPRA"):
                plan["direccion"] = "LONG"
            elif plan["confluencia"] is not None and plan["confluencia"] < 0:
                plan["direccion"] = "SHORT"
            else:
                plan["direccion"] = "LONG"

    if direccion_override in ("LONG", "SHORT"):
        plan["direccion"] = direccion_override

    # Recalcular plan vivo con la lógica actual de gestión de riesgo
    df_m = (
        datos_mtf.get(tk, {}).get(marco)
        if isinstance(datos_mtf, dict) and isinstance(datos_mtf.get(tk), dict)
        else None
    )
    atr_val = 0.0
    if isinstance(df_m, pd.DataFrame) and not df_m.empty:
        for col_atr in ("ATR", "ATR_14"):
            if col_atr in df_m.columns:
                s_atr = pd.to_numeric(df_m[col_atr], errors="coerce").dropna()
                if not s_atr.empty and float(s_atr.iloc[-1]) > 0.0:
                    atr_val = float(s_atr.iloc[-1])
                    break

    orb_h, orb_l = None, None
    df_5m = (
        datos_mtf.get(tk, {}).get("5m")
        if isinstance(datos_mtf, dict) and isinstance(datos_mtf.get(tk), dict)
        else None
    )
    if isinstance(df_5m, pd.DataFrame) and not df_5m.empty:
        try:
            fechas_5m = (
                df_5m["Fecha"]
                if "Fecha" in df_5m.columns
                else pd.Series(df_5m.index.date, index=df_5m.index)
            )
            orb_df = df_5m[fechas_5m == fechas_5m.max()].between_time("09:30", "09:44")
            if not orb_df.empty:
                orb_h = float(orb_df["High"].max())
                orb_l = float(orb_df["Low"].min())
        except Exception:
            pass

    from sl_live_sync import obtener_parametros_sl_activos, recalcular_fila_ejecucion

    ver_calc = "COMPRA" if plan["direccion"] == "LONG" else "VENTA"
    sl_cfg_plan = obtener_parametros_sl_activos(params)
    cap_disp_plan = None
    if (
        bool(params.get("gestion_riesgo_activa", True))
        and posiciones_abiertas is not None
    ):
        cap_disp_plan = float(
            PositionManager.calcular_capital_disponible(
                posiciones_abiertas,
                capital_cuenta=float(sl_cfg_plan.get("capital", params.get("capital", 25000.0))),
            )["capital_disponible"]
        )

    if plan["precio_entrada"] > 0.0 and atr_val > 0.0:
        calc = recalcular_fila_ejecucion(
            precio=plan["precio_entrada"],
            atr=atr_val,
            veredicto=ver_calc,
            df_marco=df_m,
            orb_high=orb_h,
            orb_low=orb_l,
            params=params,
            capital_disponible=cap_disp_plan,
            ticker=tk,
        )
        if cap_disp_plan is not None and calc.get("acciones") is None:
            # Sin capital libre (o tu riesgo no da ni para una acción): se enseñan los niveles, sin inventar acciones.
            plan["cantidad"] = 0.0
            calc_ref = recalcular_fila_ejecucion(
                precio=plan["precio_entrada"],
                atr=atr_val,
                veredicto=ver_calc,
                df_marco=df_m,
                orb_high=orb_h,
                orb_low=orb_l,
                params={**params, "permitir_fraccionadas": True},
                capital_disponible=None,
                ticker=tk,
            )
            if calc_ref.get("sl") is not None:
                plan["sl"] = float(calc_ref["sl"])
            if calc_ref.get("tp") is not None:
                plan["tp"] = float(calc_ref["tp"])
        else:
            if calc.get("sl") is not None:
                plan["sl"] = float(calc["sl"])
            if calc.get("tp") is not None:
                plan["tp"] = float(calc["tp"])
            if calc.get("acciones") is not None and float(calc["acciones"]) > 0.0:
                plan["cantidad"] = float(calc["acciones"])

    if cap_disp_plan is not None and cap_disp_plan <= 0.0:
        plan["cantidad"] = 0.0
    elif (
        cap_disp_plan is not None
        and plan["precio_entrada"] > 0.0
        and plan["cantidad"] * (coste := pares.ocupa(tk, plan["precio_entrada"], 1.0, sl_cfg_plan["apalancamiento_divisas"], orden=params.get("apalancamiento_orden"))) > cap_disp_plan
    ):
        raw_acc = cap_disp_plan / coste
        if pares.clase(tk):
            plan["cantidad"] = pares.caben(raw_acc, tk, True)
        elif bool(sl_cfg_plan.get("permitir_fraccionadas", False)):
            plan["cantidad"] = max(0.01, math.floor(raw_acc * 100.0) / 100.0)
        else:
            plan["cantidad"] = float(math.floor(raw_acc))
    _separar_niveles(plan, float(sl_cfg_plan["ratio_rr"]), tk)
    if cap_disp_plan is not None:
        _ajustar_al_riesgo(plan, sl_cfg_plan, tk)
    return plan


def _separar_niveles(plan: dict, ratio: float, ticker: str = "") -> None:
    """En un activo muy barato, el Stop redondeado a centavos puede caer en el mismo precio de entrada: se pone a un
    centavo, y el objetivo a su R:R."""
    px, sl, tp = plan["precio_entrada"], plan["sl"], plan["tp"]
    signo = 1.0 if plan["direccion"] == "LONG" else -1.0
    paso, dec = pares.paso_precio(px, ticker), pares.decimales(px, ticker)
    if px <= 0.0 or sl <= 0.0 or (px - sl) * signo >= paso / 2:
        return
    plan["sl"] = max(0.0, round(px - signo * paso, dec))
    if tp > 0.0:
        plan["tp"] = max(0.0, round(px + signo * max(paso, paso * ratio), dec))


def _ajustar_al_riesgo(plan: dict, sl_cfg: dict, ticker: str = "") -> None:
    """Las acciones se calculan con el Stop exacto, pero se registra el redondeado a centavos: si con ese se pasan de tu
    riesgo máximo, se proponen las que caben, para que la app no rechace su propia propuesta."""
    precio = plan["precio_entrada"]
    distancia = abs(precio - plan["sl"])
    tope = float(sl_cfg["capital"]) * float(sl_cfg["riesgo_pct"])
    if plan["sl"] <= 0.0 or distancia < pares.paso_precio(precio, ticker) / 2 or tope <= 0.0:
        return
    distancia *= pares.cambio(ticker, precio) or 1.0
    if plan["cantidad"] * distancia <= tope:
        return
    plan["cantidad"] = pares.caben(tope / distancia, ticker, bool(sl_cfg.get("permitir_fraccionadas", False)))


def etiquetas_selector_abiertas(evaluaciones: list[dict]) -> dict[str, str]:
    """Etiquetas únicas para el selector de posiciones abiertas (mismo formato que Streamlit)."""
    base = [
        (
            ev["id"],
            f"{'🧪 [Ficticia] ' if ev.get('ficticia') else ''}{ev['ticker']} · {ev['direccion']} ({_fmt_qty(ev['cantidad'], ev['ticker'])} @ "
            f"{_fmt_precio(ev['precio_entrada'], ev['ticker'])} · SL {_fmt_precio(ev.get('sl'), ev['ticker'])} · "
            f"TP {_fmt_precio(ev.get('tp'), ev['ticker'])} · {_fmt_fecha_ny(ev.get('entrada_ts', ''))})",
        )
        for ev in evaluaciones
    ]
    conteo: dict[str, int] = {}
    for _, etq in base:
        conteo[etq] = conteo.get(etq, 0) + 1
    return {pid: (f"{etq} · #{pid[-4:]}" if conteo[etq] > 1 else etq) for pid, etq in base}


def etiquetas_selector_cerradas(cerradas_ord: list[dict]) -> dict[str, str]:
    """Etiquetas únicas para el selector/limpieza del Diario (mismo formato que Streamlit)."""
    base = [
        (
            p["id"],
            f"{'🧪 [Ficticia] ' if p.get('ficticia') else ''}{_fmt_fecha_ny(p.get('salida_ts', ''))} · {p['ticker']} ({p['direccion']}) · "
            f"{p.get('motivo_cierre', '-')} · {_fmt_signed_usd(p.get('pnl_usd_realizado'))}",
        )
        for p in cerradas_ord
    ]
    conteo: dict[str, int] = {}
    for _, etq in base:
        conteo[etq] = conteo.get(etq, 0) + 1
    return {pid: (f"{etq} · #{pid[-4:]}" if conteo[etq] > 1 else etq) for pid, etq in base}
