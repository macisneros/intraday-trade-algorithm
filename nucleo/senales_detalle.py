"""Textos y resúmenes del historial de señales (pestaña 5️⃣), sin Streamlit.

Compartidos por la interfaz Streamlit (`ui/tab_historial_view.py`) y la API (`api/rutas/senales.py`).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from nucleo.macro_automatico import REGIMENES
from signal_history import _ETIQUETAS_MODO_MACRO, _ETIQUETAS_SESGO_MACRO

ESTADOS_EVALUADOS = ("A favor", "En contra", "Plano")


def fmt_num(val, plantilla: str) -> str:
    try:
        num = float(val)
        if np.isfinite(num):
            return plantilla.format(num)
    except (TypeError, ValueError):
        pass
    return "-"


def resumen_por_setup(df_eval: pd.DataFrame) -> pd.DataFrame:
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
                "A favor (%)": fmt_num(pct_fav, "{:.1f}%"),
                "Var % prom.": fmt_num(var_prom, "{:+.2f}%"),
                "Máx. a favor prom.": fmt_num(mfe_prom, "+{:.2f}%"),
                "Máx. en contra prom.": fmt_num(mae_prom, "-{:.2f}%"),
            }
        )
    return pd.DataFrame(filas).sort_values("Señales", ascending=False).reset_index(drop=True)


def texto_contexto_macro(cm_obj: dict) -> str:
    """Viñetas (markdown) del Contexto Macro grabado con la señal (solo si estaba activo)."""
    modo_etq = _ETIQUETAS_MODO_MACRO.get(
        str(cm_obj.get("modo", "-")).upper(), str(cm_obj.get("modo", "-"))
    )
    sesgo_etq = _ETIQUETAS_SESGO_MACRO.get(
        str(cm_obj.get("sesgo", "-")).upper(), str(cm_obj.get("sesgo", "-"))
    )
    regimen = REGIMENES.get(str(cm_obj.get("regimen") or ""))
    escena = str(cm_obj.get("escena", "-"))
    if regimen:
        # «Automático»: el mercado que había al grabarla.
        escena += f" · {regimen[2]}"
        sesgo_auto = str(cm_obj.get("regimen_sesgo") or regimen[1])
        modo_etq = _ETIQUETAS_MODO_MACRO.get(regimen[0], regimen[0])
        sesgo_etq = _ETIQUETAS_SESGO_MACRO.get(sesgo_auto, sesgo_auto)
    return (
        f"- **Escena:** {escena}\n"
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


def texto_ajustes_avanzados(av_obj: dict) -> str:
    """Viñetas (markdown) de los Ajustes Avanzados grabados con la señal."""
    marcos_lst = ", ".join(av_obj.get("marcos_consenso_mtf") or []) or "-"
    regla_mtf = "100% alineados" if av_obj.get("consenso_mtf_estricto", True) else "Mayoría (>50%)"
    return (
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
        f"{'Sí' if av_obj.get('filtro_calidad_vela') else 'No'}"
        + (" · **Ignorar saltos:** Sí" if av_obj.get("ignorar_saltos_indicadores") else "")
        + "\n"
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
