"""Coordinación de precálculo Replay, grabación retrospectiva y grabación en vivo."""
from __future__ import annotations

import pandas as pd
import streamlit as st
from replay_engine import (
    obtener_instantes_disponibles,
    recortar_datos_mtf_en_instante,
)
from signal_history import SignalHistoryManager
from ui import replay_prefetch, retro_background
from ui.market_service import MarketDataService

# Saltos dentro de Replay con más velas que esto se graban en segundo plano
_MAX_VELAS_RETRO_EN_LINEA = 3


def programar_precalculo_replay(
    *,
    instantes_raw,
    replay_ts_iso: str,
    sig_raw: tuple,
    marco_activo: str,
    datos_mtf_raw: dict,
    cache_key_tableros: tuple,
    params_eval: dict,
    firma_eval_en_instante,
) -> None:
    """Lanza el precálculo (recorte + Cuadro) de las 3 velas siguientes y las 3 anteriores del Replay."""
    try:
        iso_lista = [ts.isoformat() for ts in instantes_raw]
        if replay_ts_iso not in iso_lista:
            return
        i = iso_lista.index(replay_ts_iso)
        # 3 velas adelante y 3 atrás, de la más cercana a la más lejana (adelante primero).
        # Las que ya estén hechas se omiten, así que en cada paso solo se calcula la que falta.
        vecinos = [
            j for j in (i + 1, i + 2, i - 1, i + 3, i - 2, i - 3) if 0 <= j < len(iso_lista)
        ]
        if not vecinos:
            return
        estado_ui = {
            k: st.session_state[k]
            for k in retro_background.CLAVES_ESTADO_EVALUADOR
            if k in st.session_state
        }
        ver = int(st.session_state.get("_replay_cache_ver", 0))
        trabajos = []
        for j in vecinos:
            ts_j = iso_lista[j]
            clave_replay_j = (sig_raw, str(marco_activo), ts_j, ver)
            # La firma incluye el instante del Replay: se rehace para el vecino.
            clave_eval_j = (
                cache_key_tableros[:2]
                + (ts_j,)
                + cache_key_tableros[3:5]
                + (firma_eval_en_instante(ts_j),)
                + cache_key_tableros[6:]
            )
            params_j = dict(params_eval)
            if "replay_ts_iso" in params_j:
                params_j["replay_ts_iso"] = ts_j
            trabajos.append(
                {
                    "clave_datos": (clave_replay_j, tuple(datos_mtf_raw.keys())),
                    "clave_eval": clave_eval_j,
                    "datos_raw": datos_mtf_raw,
                    "ts_iso": ts_j,
                    "marco": str(marco_activo),
                    "params": params_j,
                    "estado_ui": dict(estado_ui),
                }
            )
        replay_prefetch.programar(trabajos)
    except Exception:
        pass


def ejecutar_grabacion_vivo_y_retro(
    *,
    params: dict,
    marco_activo: str,
    modo_replay: bool,
    motor_vivo: bool,
    grabar_activo: bool,
    grabar_retro_activo: bool,
    replay_ts_iso: str | None,
    instantes_raw,
    datos_mtf_raw: dict,
    datos_mtf: dict,
    cuadro_ind: pd.DataFrame,
    cuadro_est: pd.DataFrame,
    favoritos_grabacion: list[str],
    tickers_perm_vivo,
    tickers_perm_retro,
) -> None:
    # 1) Si se salió de Modo Replay con la grabación retrospectiva activa,
    #    completar el barrido desde la última vela adelantada (o la inicial)
    #    hasta el instante de fin indicado (o hasta el presente si no se indicó fin).
    #    El barrido se ejecuta en un hilo en segundo plano (ui/retro_background.py):
    #    la interfaz no se bloquea y el avance se muestra en el sidebar (sección Replay).
    retro_background.consumir_resultado_en_sesion(st.session_state)

    barrido_pend = (
        st.session_state.get("_retro_barrido_pendiente")
        if not modo_replay and not retro_background.hay_trabajo_en_curso()
        else None
    )
    if isinstance(barrido_pend, dict) and barrido_pend.get("max_ts_iso"):
        marco_bar = str(barrido_pend.get("marco") or marco_activo)
        inst_bar = obtener_instantes_disponibles(
            datos_mtf_raw, marco=marco_bar, tickers=params.get("tickers")
        )
        fin_bar_iso = str(barrido_pend.get("fin_ts_iso") or "").strip() or None
        tickers_perm_bar = SignalHistoryManager.resolver_tickers_permitidos_grabacion(
            barrido_pend.get("alcance_retro", params.get("grabar_retro_alcance", "Todos los activos")),
            tickers_especificos=barrido_pend.get("tickers_retro", params.get("grabar_retro_tickers", [])),
            favoritos=barrido_pend.get("favoritos_retro", favoritos_grabacion),
        )
        etq_dest = "el presente"
        if fin_bar_iso:
            ts_f_b = SignalHistoryManager._normalizar_ts_ny_seguro(fin_bar_iso)
            if ts_f_b is not None:
                etq_dest = (
                    ts_f_b.strftime("%Y-%m-%d")
                    if marco_bar in ("1D", "1W")
                    else ts_f_b.strftime("%Y-%m-%d %H:%M NY")
                )
        estado_ui_bg = {
            k: st.session_state[k]
            for k in retro_background.CLAVES_ESTADO_EVALUADOR
            if k in st.session_state
        }
        if retro_background.iniciar_trabajo(
            instantes=inst_bar,
            datos_mtf_raw=datos_mtf_raw,
            marco=marco_bar,
            params=params,
            desde_ts_iso=str(barrido_pend["max_ts_iso"]),
            hasta_ts_iso=fin_bar_iso,
            incluir_desde=not bool(barrido_pend.get("inicial_evaluada", False)),
            tickers_permitidos=tickers_perm_bar,
            estado_ui=estado_ui_bg,
            etiqueta_destino=etq_dest,
        ):
            st.session_state.pop("_retro_barrido_pendiente", None)
            st.session_state.pop("_retro_msg_sidebar", None)
            # Volver a dibujar para que el sidebar muestre la barra de avance (el hilo sigue corriendo)
            try:
                st.rerun(scope="app")
            except TypeError:
                st.rerun()

    # 2) Grabación retrospectiva en vivo paso a paso dentro de Modo Replay
    #    (solo hacia adelante en el tiempo; retroceder no graba nada ni baja max_ts).
    if modo_replay and grabar_retro_activo and replay_ts_iso:
        sesion_r = st.session_state.get("_retro_sesion")
        if not isinstance(sesion_r, dict) or not sesion_r.get("activa"):
            sesion_r = {
                "activa": True,
                "inicio_ts_iso": replay_ts_iso,
                "max_ts_iso": replay_ts_iso,
                "fin_ts_iso": str(params.get("retro_fin_ts_iso") or ""),
                "inicial_evaluada": False,
                "marco": str(marco_activo),
            }
            st.session_state["_retro_sesion"] = sesion_r
        ts_act_r = SignalHistoryManager._normalizar_ts_ny_seguro(replay_ts_iso)
        ts_max_r = SignalHistoryManager._normalizar_ts_ny_seguro(
            sesion_r.get("max_ts_iso") or sesion_r.get("inicio_ts_iso") or replay_ts_iso
        )
        fin_iso_r = str(
            params.get("retro_fin_ts_iso") or sesion_r.get("fin_ts_iso") or ""
        ).strip()
        ts_fin_r = (
            SignalHistoryManager._normalizar_ts_ny_seguro(fin_iso_r)
            if fin_iso_r
            else None
        )
        ts_ini_r = SignalHistoryManager._normalizar_ts_ny_seguro(
            sesion_r.get("inicio_ts_iso") or replay_ts_iso
        )
        nuevas_retro = 0
        # Si hay una grabación retrospectiva procesándose en segundo plano, no se graba nada en este
        # ciclo: al terminar, el siguiente paso cubre el hueco desde la última vela grabada.
        retro_bg_ocupado = retro_background.hay_trabajo_en_curso()

        def _barrido_retro_replay(desde_ts, hasta_ts, incluir: bool) -> tuple[int, str | None]:
            """Saltos cortos se graban al momento; saltos largos se procesan en segundo plano."""
            n_velas = len(
                SignalHistoryManager.seleccionar_instantes_retrospectivos(
                    instantes_raw,
                    desde_ts_iso=desde_ts.isoformat(),
                    hasta_ts_iso=hasta_ts.isoformat(),
                    incluir_desde=incluir,
                )
            )
            if n_velas > _MAX_VELAS_RETRO_EN_LINEA:
                estado_ui_bg = {
                    k: st.session_state[k]
                    for k in retro_background.CLAVES_ESTADO_EVALUADOR
                    if k in st.session_state
                }
                if retro_background.iniciar_trabajo(
                    instantes=instantes_raw,
                    datos_mtf_raw=datos_mtf_raw,
                    marco=marco_activo,
                    params=params,
                    desde_ts_iso=desde_ts.isoformat(),
                    hasta_ts_iso=hasta_ts.isoformat(),
                    incluir_desde=incluir,
                    tickers_permitidos=tickers_perm_retro,
                    estado_ui=estado_ui_bg,
                    etiqueta_destino=hasta_ts.strftime("%Y-%m-%d %H:%M NY"),
                ):
                    st.session_state["_retro_bg_recien_lanzada"] = True
                    st.session_state.pop("_retro_msg_sidebar", None)
                    return 0, hasta_ts.isoformat()
                return 0, None
            res_l = SignalHistoryManager.ejecutar_barrido_retrospectivo(
                instantes=instantes_raw,
                datos_mtf_raw=datos_mtf_raw,
                marco=marco_activo,
                params=params,
                desde_ts_iso=desde_ts.isoformat(),
                hasta_ts_iso=hasta_ts.isoformat(),
                incluir_desde=incluir,
                recortador_fn=recortar_datos_mtf_en_instante,
                evaluador_fn=MarketDataService.construir_advisor_y_tableros,
                snapshot_actual=(replay_ts_iso, cuadro_est, cuadro_ind, datos_mtf),
                tickers_permitidos=tickers_perm_retro,
            )
            return int(res_l["senales_nuevas"]), res_l.get("ultimo_ts_iso") or hasta_ts.isoformat()

        antes_del_inicio_r = (
            ts_act_r is not None and ts_ini_r is not None and ts_act_r < ts_ini_r
        )
        if antes_del_inicio_r:
            # Retroceder antes del instante en que se inició la grabación: no se graba nada.
            # La sesión queda lista para volver a grabar desde el inicio cuando el Replay lo alcance.
            sesion_r["max_ts_iso"] = ts_ini_r.isoformat()
            sesion_r["inicial_evaluada"] = False
            sesion_r["antes_del_inicio"] = True
            # El aviso se muestra en el sidebar, sección Modo Replay.
            ts_act_r = None  # omite la grabación en este ciclo
        elif retro_bg_ocupado:
            ts_act_r = None  # esperar a que termine la grabación en segundo plano
        elif sesion_r.pop("antes_del_inicio", False) and ts_act_r is not None and ts_ini_r is not None:
            # Volvió al rango de grabación: graba desde el inicio (inclusive) hasta la vela actual
            ts_tope_ini = min(ts_act_r, ts_fin_r) if ts_fin_r is not None else ts_act_r
            if ts_tope_ini >= ts_ini_r:
                nuevas_retro, ult_ini = _barrido_retro_replay(ts_ini_r, ts_tope_ini, True)
                sesion_r["max_ts_iso"] = ult_ini or ts_ini_r.isoformat()
                sesion_r["inicial_evaluada"] = True
                ts_act_r = None  # ya evaluado en este ciclo
        if (
            ts_act_r is not None
            and ts_max_r is not None
            and ts_act_r < ts_max_r
            and bool(sesion_r.get("inicial_evaluada", False))
        ):
            # Retroceder en el Replay rebobina la sesión: se vuelve a grabar desde esta vela al avanzar
            # (p. ej. tras borrar entradas). Los duplicados se evitan por ticker/día/marco/dirección.
            sesion_r["max_ts_iso"] = ts_act_r.isoformat()
            sesion_r["inicial_evaluada"] = False
            ts_max_r = ts_act_r
        if ts_act_r is not None and ts_max_r is not None:
            if not bool(sesion_r.get("inicial_evaluada", False)):
                if ts_fin_r is None or ts_act_r <= ts_fin_r:
                    nuevas_retro = SignalHistoryManager.registrar_senales_desde_cuadro(
                        cuadro_est=cuadro_est,
                        marco=marco_activo,
                        datos_mtf=datos_mtf,
                        cuadro_ind=cuadro_ind,
                        grabar_activo=True,
                        params=params,
                        origen="Retrospectiva",
                        tickers_permitidos=tickers_perm_retro,
                    )
                    sesion_r["max_ts_iso"] = ts_act_r.isoformat()
                sesion_r["inicial_evaluada"] = True
            elif ts_act_r > ts_max_r:
                ts_tope_r = (
                    min(ts_act_r, ts_fin_r) if ts_fin_r is not None else ts_act_r
                )
                if ts_tope_r > ts_max_r:
                    nuevas_retro, ult_adv = _barrido_retro_replay(ts_max_r, ts_tope_r, False)
                    if ult_adv:
                        sesion_r["max_ts_iso"] = ult_adv
        if st.session_state.pop("_retro_bg_recien_lanzada", False):
            nuevas_retro = max(nuevas_retro, 1)  # redibujar para mostrar la barra de avance
        if nuevas_retro > 0:
            try:
                st.rerun(scope="app")
            except TypeError:
                st.rerun()

    if grabar_activo and not modo_replay and not motor_vivo:
        nuevas_grabadas = SignalHistoryManager.registrar_senales_desde_cuadro(
            cuadro_est=cuadro_est,
            marco=marco_activo,
            datos_mtf=datos_mtf,
            cuadro_ind=cuadro_ind,
            grabar_activo=True,
            claves_suprimidas=st.session_state.get("_senales_suprimidas"),
            params=params,
            origen="En vivo",
            tickers_permitidos=tickers_perm_vivo,
        )
        if nuevas_grabadas > 0:
            try:
                st.rerun(scope="app")
            except TypeError:
                st.rerun()

    slot_fb_retro = st.empty()
    fb_retro_top = st.session_state.pop("_retro_feedback", None)
    if isinstance(fb_retro_top, (tuple, list)) and len(fb_retro_top) == 2:
        if fb_retro_top[0] == "success":
            slot_fb_retro.success(fb_retro_top[1])
        elif fb_retro_top[0] == "error":
            slot_fb_retro.error(fb_retro_top[1])
        else:
            slot_fb_retro.info(fb_retro_top[1])
    else:
        slot_fb_retro.empty()


