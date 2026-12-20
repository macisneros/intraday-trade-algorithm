from __future__ import annotations

import copy
import streamlit as st
from positions_manager import (
    PositionManager,
    normalizar_condiciones_cierre,
    resumir_condiciones_cierre,
)
from ui.presets_manager import (
    ORDEN_SECCIONES_PRESET,
    SECCIONES_CHECKBOX_HABILITAR,
    SECCIONES_PRESET,
    PresetManager,
    asegurar_secciones_activadas_en_parche,
    detectar_secciones_inactivas_en_ui,
    seccion_esta_activada,
)
from ui.sidebar_helpers import (
    expander_persistente,
    formatear_subconjunto_estados,
    normalizar_subconjuntos_hm,
)
from ui.state_manager import IntradayStateManager
from ui.table_controls import (
    SEC_ID_A_TABLA_KEY,
    TABLAS_CON_MENU,
    leer_estado_menu_tabla,
    resumir_estado_menu_tabla,
)


_SIDEBAR_PRESETS_REV = 8


def _resumen_cond_pos_chunckie(cond_raw) -> str:
    cond = normalizar_condiciones_cierre(cond_raw)
    if not cond.get("activa"):
        return "Desactivada"
    return resumir_condiciones_cierre(cond)


def _resumen_premarket_chunckie(datos: dict | None) -> str:
    if not isinstance(datos, dict):
        return "-"
    partes = [
        str(datos.get("premarket_universo_modo", "Radar + Líderes líquidos (~35)")),
    ]
    extras = str(datos.get("premarket_tickers_extra", "") or "").strip()
    if extras:
        partes.append(f"Extras: {extras}")
    dir_f = str(datos.get("premarket_filtro_dir", "Todos"))
    if dir_f != "Todos":
        partes.append(dir_f)
    gap_f = float(datos.get("premarket_filtro_gap_min", 0.0))
    partes.append(f"Gap ≥ {gap_f:.2f}%")
    vol_f = int(datos.get("premarket_filtro_vol_min", 0))
    if vol_f > 0:
        partes.append(f"Vol ≥ {vol_f:,}")
    if bool(datos.get("premarket_solo_recomendados", False)):
        partes.append("Solo recomendados")
    return " · ".join(partes)


def _resumen_ntfy_chunckie(datos: dict | None) -> str:
    if not isinstance(datos, dict):
        return "-"
    estado = "Activas" if bool(datos.get("ntfy_activo", True)) else "Desactivadas"
    movil = "App móvil ON" if bool(datos.get("ntfy_movil_senales", True)) else "App móvil OFF"
    nav = "Navegador ON" if bool(datos.get("browser_notif_senales", False)) else "Navegador OFF"
    alc = str(datos.get("ntfy_alcance", "General") or "General")
    tipo = str(datos.get("ntfy_tipo_senal", "Ambas") or "Ambas")
    mov = " · ⚡ Movimientos fuertes" if bool(datos.get("ntfy_mov_activo", False)) else ""
    return f"{estado} · {movil} · {nav} · {alc} ({tipo}){mov}"


def _resumen_alertas_chunckie(datos: dict | None) -> str:
    if not isinstance(datos, dict):
        return "-"
    estado = "Activas" if bool(datos.get("ntfy_alertas_precio", True)) else "Desactivadas"
    movil = "App móvil ON" if bool(datos.get("ntfy_movil_alertas", True)) else "App móvil OFF"
    nav = "Navegador ON" if bool(datos.get("browser_notif_alertas", False)) else "Navegador OFF"
    activas = datos.get("alertas_precio_activas", [])
    n_al = len(activas) if isinstance(activas, list) else 0
    return f"{estado} · {movil} · {nav} · {n_al} alerta(s) activa(s)"


def _resumen_filtros_hm_chunckie(datos: dict | None) -> str:
    if not isinstance(datos, dict):
        return "-"
    modo = str(datos.get("filtro_filas_modo", "Todos los activos") or "Todos los activos").strip()
    partes = [modo]
    if modo == "Activos en específico":
        esps = [str(t).strip().upper() for t in (datos.get("filtro_filas_especificos") or []) if str(t).strip()]
        partes.append(", ".join(esps) if esps else "Sin activos")
    subs = normalizar_subconjuntos_hm(datos.get("hm_subconjuntos_estados", []))
    activo_est = bool(datos.get("hm_filtro_estados_activo", bool(subs)))
    if activo_est and subs:
        partes.append(
            "Subgrupos: " + " | ".join(formatear_subconjunto_estados(s) for s in subs)
        )
    ord_hm = str(datos.get("hm_orden_metricas", "Sin ordenamiento") or "Sin ordenamiento").strip()
    if ord_hm != "Sin ordenamiento":
        partes.append(f"Orden: {ord_hm}")
    return " · ".join(partes)


def _etiquetas_cortas(secciones: list[str]) -> str:
    return " · ".join(
        PresetManager.etiqueta_seccion(sec).split(" (", 1)[0] for sec in secciones
    )


def detectar_secciones_deshabilitadas_chunckie(
    secciones: list[str] | tuple[str, ...],
    session_state=None,
) -> dict[str, str]:
    """
    Devuelve `{sec_id: motivo}` para las secciones del Chunckie que actualmente están
    deshabilitadas en el sidebar (p. ej. Notificaciones y Alertas mientras Modo Replay
    esté activo) y por lo tanto no se pueden aplicar en este momento.
    """
    ss = session_state if session_state is not None else st.session_state
    cfg_ini = ss.get("cfg_inicial") if hasattr(ss, "get") else {}
    if not isinstance(cfg_ini, dict):
        cfg_ini = {}
    modo_replay_on = bool(
        ss.get("toggle_modo_replay", cfg_ini.get("modo_replay", False))
        if hasattr(ss, "get")
        else False
    )
    deshabilitadas: dict[str, str] = {}
    if modo_replay_on:
        for sec in secciones or ():
            if sec in ("ntfy", "alertas"):
                deshabilitadas[sec] = "está deshabilitada mientras **Modo Replay** esté activo"
    return deshabilitadas


def construir_snapshot_actual(params: dict) -> dict:
    """Construye un snapshot completo y normalizado de la configuración actual del sidebar."""
    snap = PresetManager.extraer_datos_secciones(
        params=params,
        secciones=ORDEN_SECCIONES_PRESET,
        session_state=st.session_state,
    )
    snap["alertas_precio_activas"] = copy.deepcopy(
        st.session_state.get(
            "alertas_precio_activas", params.get("alertas_precio_activas", [])
        )
    )
    snap["alertas_precio_disparadas"] = copy.deepcopy(
        st.session_state.get(
            "alertas_precio_disparadas", params.get("alertas_precio_disparadas", [])
        )
    )
    snap["grabar_senales"] = bool(
        st.session_state.get("toggle_grabar_senales", params.get("grabar_senales", False))
    )
    snap["grabar_vivo_alcance"] = str(
        st.session_state.get(
            "_mem_grabar_vivo_alcance",
            params.get("grabar_vivo_alcance", "Todos los activos"),
        )
        or "Todos los activos"
    )
    snap["grabar_vivo_tickers"] = list(
        st.session_state.get(
            "_mem_grabar_vivo_tickers",
            params.get("grabar_vivo_tickers", []),
        )
        or []
    )
    snap["grabar_retro_alcance"] = str(
        st.session_state.get(
            "_mem_grabar_retro_alcance",
            params.get("grabar_retro_alcance", "Todos los activos"),
        )
        or "Todos los activos"
    )
    snap["grabar_direccion"] = str(
        st.session_state.get(
            "_mem_grabar_direccion",
            params.get("grabar_direccion", "Ambos"),
        )
        or "Ambos"
    )
    snap["grabar_retro_tickers"] = list(
        st.session_state.get(
            "_mem_grabar_retro_tickers",
            params.get("grabar_retro_tickers", []),
        )
        or []
    )
    snap["modo_replay"] = bool(
        st.session_state.get("toggle_modo_replay", params.get("modo_replay", False))
    )
    snap["replay_ts_iso"] = str(
        st.session_state.get("replay_ts_iso", params.get("replay_ts_iso", "")) or ""
    ).strip()
    return snap


_SS_ID_CONFIG_EXTERNA = "_cfg_externa_id"


def _id_config_externa_actual() -> str:
    from nucleo import motor_estado

    return motor_estado.leer_id_config_externa()


def cambio_externo_sin_aplicar() -> bool:
    """True si la app React (API) guardó ajustes que esta sesión aún no recargó: mientras tanto no se
    guarda la configuración ni la foto del motor desde aquí, para no pisar ese cambio."""
    conocido = st.session_state.get(_SS_ID_CONFIG_EXTERNA)
    if conocido is None:
        return False
    return _id_config_externa_actual() != conocido


def detectar_cambio_externo() -> None:
    """Al empezar la barra lateral: si los ajustes guardados cambiaron desde la app React, programa
    recargarlos (igual que «Descartar cambios»). La primera vez solo recuerda el id vigente."""
    actual = _id_config_externa_actual()
    if _SS_ID_CONFIG_EXTERNA not in st.session_state:
        st.session_state[_SS_ID_CONFIG_EXTERNA] = actual
        return
    if actual == st.session_state.get(_SS_ID_CONFIG_EXTERNA):
        return
    if isinstance(st.session_state.get("_pending_cfg_action"), dict):
        return  # otra acción en curso: se recarga en la siguiente ejecución
    st.session_state[_SS_ID_CONFIG_EXTERNA] = actual
    st.session_state["_pending_cfg_action"] = {"tipo": "recargar_externa"}


def procesar_accion_config_pendiente() -> None:
    """Ejecuta acciones diferidas (aplicar presets, cargar, restablecer, deshacer) antes de instanciar widgets."""
    accion = st.session_state.pop("_pending_cfg_action", None)
    if not isinstance(accion, dict):
        return

    tipo = str(accion.get("tipo", "")).strip()
    mantener_pendientes = bool(accion.get("mantener_pendientes_confirm", False))
    if not mantener_pendientes:
        st.session_state.pop("_preset_confirm_activar", None)

    if tipo == "aplicar_presets":
        nombres = [str(n).strip() for n in (accion.get("nombres") or []) if str(n).strip()]
        edit_en_curso = str(st.session_state.get("_preset_editando_nombre", "") or "").strip()
        if edit_en_curso and edit_en_curso in nombres:
            st.session_state["_preset_feedback"] = (
                "warning",
                f"⚠️ No se puede aplicar **{edit_en_curso}** mientras se está editando. "
                "Guarda los cambios o pulsa **❌ Cancelar actualización** primero.",
            )
            return
        catalogo = PresetManager.cargar_presets()
        parche, secciones, _ = PresetManager.componer_presets(nombres, presets=catalogo)
        if not parche or not secciones:
            st.session_state["_preset_feedback"] = (
                "warning",
                "⚠️ No se encontraron cambios válidos en los Chunckies seleccionados.",
            )
            return

        deshab_map = detectar_secciones_deshabilitadas_chunckie(secciones)
        secs_aplicables = [s for s in secciones if s not in deshab_map]
        secs_omitidas = [s for s in secciones if s in deshab_map]

        if not secs_aplicables:
            motivos_txt = ", ".join(
                f"**{_etiquetas_cortas([s])}** ({deshab_map[s]})"
                for s in secs_omitidas
            )
            st.session_state["_preset_feedback"] = (
                "warning",
                f"⚠️ No se aplicó **{', '.join(nombres)}**: {motivos_txt}. "
                "Desactiva **Modo Replay** para aplicar esta configuración.",
            )
            return

        backup = accion.get("backup_snapshot")
        confirmar_activar = bool(accion.get("confirmar_activar", False))

        if not confirmar_activar:
            pendientes_confirm: list[dict] = []
            nombres_listos: list[str] = []
            for nom_i in nombres:
                item_i = catalogo.get(nom_i)
                if not isinstance(item_i, dict):
                    continue
                secs_i = PresetManager.normalizar_secciones(item_i.get("secciones"))
                deshab_i = detectar_secciones_deshabilitadas_chunckie(secs_i)
                secs_ap_i = [s for s in secs_i if s not in deshab_i]
                if not secs_ap_i:
                    continue
                inact_i = detectar_secciones_inactivas_en_ui(
                    secs_ap_i, params=backup, session_state=st.session_state
                )
                if inact_i:
                    pendientes_confirm.append(
                        {
                            "tipo_accion": "aplicar_presets",
                            "nombre": nom_i,
                            "nombres": [nom_i],
                            "secciones": list(secs_i),
                            "secciones_inactivas": list(inact_i),
                            "backup_snapshot": copy.deepcopy(backup) if isinstance(backup, dict) else None,
                        }
                    )
                else:
                    nombres_listos.append(nom_i)

            if pendientes_confirm:
                if nombres_listos:
                    parche_ok, secs_ok, _ = PresetManager.componer_presets(
                        nombres_listos, presets=catalogo
                    )
                    deshab_ok = detectar_secciones_deshabilitadas_chunckie(secs_ok)
                    secs_ap_ok = [s for s in secs_ok if s not in deshab_ok]
                    claves_ok = {
                        c for s in secs_ap_ok for c in SECCIONES_PRESET[s]["claves"]
                    }
                    parche_ef_ok = {k: v for k, v in parche_ok.items() if k in claves_ok}
                    if isinstance(backup, dict) and parche_ef_ok:
                        st.session_state["_preset_undo_snapshot"] = {
                            "completo": False,
                            "secciones": list(secs_ap_ok),
                            "datos": {
                                k: copy.deepcopy(v)
                                for k, v in backup.items()
                                if k in parche_ef_ok
                            },
                            "etiqueta": (
                                f"Chunckie ({nombres_listos[0]})"
                                if len(nombres_listos) == 1
                                else f"Chunckies ({', '.join(nombres_listos)})"
                            ),
                        }
                    if parche_ef_ok and secs_ap_ok:
                        aplic_ok = IntradayStateManager.aplicar_parche_a_session_state(
                            parche_ef_ok, secciones=secs_ap_ok, desde_chunckie=True
                        )
                        st.session_state["_preset_feedback"] = (
                            "success",
                            f"✅ Aplicado: **{', '.join(nombres_listos)}** ({len(aplic_ok)} "
                            f"{'sección' if len(aplic_ok) == 1 else 'secciones'}).",
                        )
                    sel_rest = [
                        n
                        for n in (st.session_state.get("presets_aplicar_multiselect", []) or [])
                        if n not in nombres_listos
                    ]
                    st.session_state["presets_aplicar_multiselect"] = sel_rest
                st.session_state["_preset_confirm_activar"] = pendientes_confirm
                return

        secs_inactivas = detectar_secciones_inactivas_en_ui(
            secs_aplicables, params=backup, session_state=st.session_state
        )

        claves_aplicables = {
            c
            for s in secs_aplicables
            for c in SECCIONES_PRESET[s]["claves"]
        }
        parche_efectivo = {
            k: v for k, v in parche.items() if k in claves_aplicables
        }
        if confirmar_activar and secs_inactivas:
            parche_efectivo = asegurar_secciones_activadas_en_parche(
                parche_efectivo, secs_inactivas
            )

        if isinstance(backup, dict):
            backup_parcial = {
                k: copy.deepcopy(v) for k, v in backup.items() if k in parche_efectivo
            }
            etq_chunckies = (
                f"Chunckie ({nombres[0]})"
                if len(nombres) == 1
                else f"Chunckies ({', '.join(nombres)})"
            )
            st.session_state["_preset_undo_snapshot"] = {
                "completo": False,
                "secciones": list(secs_aplicables),
                "datos": backup_parcial,
                "etiqueta": etq_chunckies,
            }

        aplicadas = IntradayStateManager.aplicar_parche_a_session_state(
            parche_efectivo, secciones=secs_aplicables, desde_chunckie=True
        )
        if mantener_pendientes and st.session_state.get("_preset_confirm_activar"):
            sel_rest = [
                n
                for n in (st.session_state.get("presets_aplicar_multiselect", []) or [])
                if n not in nombres
            ]
            st.session_state["presets_aplicar_multiselect"] = sel_rest
        else:
            st.session_state["presets_aplicar_multiselect"] = []
        suf_cond = ""
        if "condiciones_pos" in aplicadas and "condiciones_cierre_default" in parche_efectivo:
            cond_ap = normalizar_condiciones_cierre(parche_efectivo.get("condiciones_cierre_default"))
            if cond_ap.get("activa"):
                suf_cond = f" · ⚡ **{resumir_condiciones_cierre(cond_ap)}**"
            else:
                suf_cond = " · ⚠️ Plantilla guardada como **Desactivada** (desactivó el cierre condicional)"
        pref_act = "Activado y aplicado" if (confirmar_activar and secs_inactivas) else "Aplicado"
        if secs_omitidas:
            st.session_state["_preset_feedback"] = (
                "warning",
                f"⚠️ Aplicado parcialmente: **{', '.join(nombres)}** ({len(aplicadas)} "
                f"{'sección' if len(aplicadas) == 1 else 'secciones'}){suf_cond}. "
                f"No se aplicó **{_etiquetas_cortas(secs_omitidas)}** porque está deshabilitada "
                "mientras **Modo Replay** esté activo.",
            )
        else:
            st.session_state["_preset_feedback"] = (
                "success",
                f"✅ {pref_act}: **{', '.join(nombres)}** ({len(aplicadas)} "
                f"{'sección' if len(aplicadas) == 1 else 'secciones'}){suf_cond}.",
            )
        return

    if tipo == "restablecer_defecto":
        backup = accion.get("backup_snapshot")
        if isinstance(backup, dict):
            st.session_state["_preset_undo_snapshot"] = {
                "completo": True,
                "secciones": list(ORDEN_SECCIONES_PRESET),
                "datos": copy.deepcopy(backup),
                "etiqueta": "restablecimiento por defecto",
            }
        IntradayStateManager.restablecer_configuracion_por_defecto()
        st.session_state["_sidebar_footer_feedback"] = (
            "success",
            "✅ Configuración restablecida a valores por defecto. Pulsa 💾 Guardar si deseas fijarla.",
        )
        return

    if tipo in ("descartar_cambios", "recargar_externa"):
        # Vuelve a lo último guardado en el archivo, como si se recargara la página.
        cfg_guardada = IntradayStateManager.cargar_configuracion()
        IntradayStateManager.aplicar_config_a_session_state(cfg_guardada)
        st.session_state["ntfy_marcos_vigilados"] = list(cfg_guardada.get("ntfy_marcos_vigilados") or [])
        from ui import config_por_marco

        config_por_marco.olvidar_sesion()
        st.session_state.pop("_replay_snapshot_cache", None)
        if tipo == "recargar_externa":
            # Lo cargado ya es lo guardado: la próxima comparación del guardado automático parte de aquí.
            st.session_state.pop("_auto_guardar_firma", None)
            st.session_state.pop("_auto_guardar_activo_prev", None)
            st.session_state["_sidebar_footer_feedback"] = (
                "info",
                "🔄 Ajustes actualizados desde la app React: se cargó la configuración guardada.",
            )
            return
        st.session_state["_sidebar_footer_feedback"] = (
            "success",
            "✅ Cambios descartados: se restauró la última configuración guardada.",
        )
        return

    if tipo == "deshacer_cambio":
        snap = st.session_state.pop("_preset_undo_snapshot", None)
        if not isinstance(snap, dict) or not isinstance(snap.get("datos"), dict):
            return
        if snap.get("completo"):
            IntradayStateManager.aplicar_config_a_session_state(copy.deepcopy(snap["datos"]))
            st.session_state.pop("_replay_snapshot_cache", None)
        else:
            IntradayStateManager.aplicar_parche_a_session_state(
                snap["datos"], secciones=snap.get("secciones"), desde_chunckie=True
            )
        origen = str(snap.get("etiqueta", "último cambio"))
        msg = f"↩️ Deshecho: se restauró el estado previo a **{origen}**."
        if accion.get("destino_feedback") == "footer":
            st.session_state["_sidebar_footer_feedback"] = ("info", msg)
        else:
            st.session_state["_preset_feedback"] = ("info", msg)
        return

    if tipo == "cargar_edicion_preset":
        nom = str(accion.get("nombre", "")).strip()
        catalogo = PresetManager.cargar_presets()
        item = catalogo.get(nom)
        secs = PresetManager.normalizar_secciones(
            item.get("secciones") if isinstance(item, dict) else accion.get("secciones")
        )
        if nom:
            st.session_state["input_nombre_preset"] = nom
            st.session_state["_preset_editando_nombre"] = nom
        st.session_state["presets_secciones_multiselect"] = secs

        if not secs:
            st.session_state["_preset_feedback"] = (
                "warning",
                f"⚠️ No se encontraron secciones válidas para el Chunckie **{nom}**.",
            )
            return

        backup = accion.get("backup_snapshot")
        deshab_map = detectar_secciones_deshabilitadas_chunckie(secs)
        secs_inactivas = detectar_secciones_inactivas_en_ui(
            [s for s in secs if s not in deshab_map],
            params=backup,
            session_state=st.session_state,
        )
        secs_bloq = PresetManager.normalizar_secciones(
            list(secs_inactivas) + list(deshab_map.keys())
        )
        if secs_bloq:
            st.session_state["_preset_feedback"] = (
                "warning",
                f"⚠️ Cargado **{nom}** en el editor ({len(secs)} "
                f"{'sección' if len(secs) == 1 else 'secciones'}), pero "
                f"**{_etiquetas_cortas(secs_bloq)}** está desactivada actualmente: "
                "actívala (o quítala de la selección) para poder actualizar el Chunckie.",
            )
        else:
            st.session_state["_preset_feedback"] = (
                "info",
                f"✏️ Cargado **{nom}** en el editor ({len(secs)} "
                f"{'sección' if len(secs) == 1 else 'secciones'}). "
                "Tomará los valores actuales de esas secciones al pulsar **💾 Actualizar Chunckie**.",
            )
        return

    if tipo == "limpiar_form_preset":
        st.session_state["input_nombre_preset"] = ""
        st.session_state["presets_secciones_multiselect"] = []
        st.session_state.pop("_preset_editando_nombre", None)
        return

    if tipo == "seleccionar_secciones_preset":
        st.session_state["presets_secciones_multiselect"] = PresetManager.normalizar_secciones(
            accion.get("secciones")
        )
        return

    if tipo == "agregar_tickers_radar":
        nuevos_req = [
            str(t).strip().upper()
            for t in (accion.get("tickers") or [])
            if str(t).strip()
        ]
        if not nuevos_req:
            return
        actuales = list(st.session_state.get("tickers_intradia", []))
        opciones = list(st.session_state.get("opciones_tickers", actuales))
        agregados: list[str] = []
        for tk in nuevos_req:
            if tk not in actuales:
                actuales.append(tk)
                agregados.append(tk)
            if tk not in opciones:
                opciones.append(tk)
        if agregados:
            st.session_state["tickers_intradia"] = actuales
            st.session_state["opciones_tickers"] = opciones
            st.session_state["radar_tickers_multiselect"] = list(actuales)
            for cache_key in ("_mtf_intradia_cache", "_mtf_diario_cache"):
                cache_obj = st.session_state.get(cache_key)
                if isinstance(cache_obj, dict) and isinstance(cache_obj.get("fallidos"), set):
                    cache_obj["fallidos"].difference_update(agregados)
            st.session_state["ticker_feedback"] = (
                "success",
                f"🌅 Agregados al Radar desde Pre-Market: **{', '.join(agregados)}**.",
            )
            st.session_state["_premarket_feedback"] = (
                "success",
                f"✅ Enviados al Radar: **{', '.join(agregados)}**.",
            )
        else:
            st.session_state["_premarket_feedback"] = (
                "info",
                "ℹ️ Todos los tickers seleccionados ya estaban en tu Radar.",
            )
        return


def render_presets_parciales(params_actuales: dict) -> None:
    """Renderiza el panel de Chunckies (piezas de configuración) en el sidebar."""
    presets = PresetManager.cargar_presets()
    nombres_presets = list(presets.keys())

    with expander_persistente(
        "🧩 Chunckies", key="exp_sb_chunckies", short_id="chk", sidebar=True
    ):
        feedback = st.session_state.pop("_preset_feedback", None)
        if feedback is None:
            # La ejecución anterior se interrumpió con st.rerun() antes de terminar: re-mostrar su aviso.
            feedback = st.session_state.get("_preset_feedback_ultimo_ciclo")
        if isinstance(feedback, (tuple, list)) and len(feedback) == 2:
            st.session_state["_preset_feedback_ultimo_ciclo"] = tuple(feedback)
            nivel, msg = feedback
            if nivel == "success":
                st.success(msg)
            elif nivel == "warning":
                st.warning(msg)
            else:
                st.info(msg)
        else:
            st.session_state.pop("_preset_feedback_ultimo_ciclo", None)

        editando_nom_vivo = str(st.session_state.get("_preset_editando_nombre", "") or "").strip()
        nom_input_vivo = str(st.session_state.get("input_nombre_preset", "") or "").strip()
        if editando_nom_vivo and (
            editando_nom_vivo not in presets
            or nom_input_vivo.lower() != editando_nom_vivo.lower()
        ):
            st.session_state.pop("_preset_editando_nombre", None)
            editando_nom_vivo = ""

        confirm_raw = st.session_state.get("_preset_confirm_activar")
        confirm_lista: list[dict] = (
            [confirm_raw]
            if isinstance(confirm_raw, dict)
            else ([c for c in confirm_raw if isinstance(c, dict)] if isinstance(confirm_raw, list) else [])
        )
        sel_aplicar_vivo = {
            str(n).strip()
            for n in (st.session_state.get("presets_aplicar_multiselect", []) or [])
            if str(n).strip()
        }
        confirm_filtrada: list[dict] = []
        for _c in confirm_lista:
            _nom = str(
                _c.get("nombre")
                or (_c.get("nombres")[0] if _c.get("nombres") else "")
            ).strip()
            _tipo = str(_c.get("tipo_accion", "aplicar_presets"))
            if not _nom or _nom not in presets:
                continue
            if _tipo == "aplicar_presets" and (_nom not in sel_aplicar_vivo or _nom == editando_nom_vivo):
                continue
            _secs_v = PresetManager.normalizar_secciones(presets[_nom].get("secciones"))
            _deshab_v = detectar_secciones_deshabilitadas_chunckie(_secs_v)
            _secs_ap_v = [s for s in _secs_v if s not in _deshab_v]
            _inact_v = detectar_secciones_inactivas_en_ui(
                _secs_ap_v, params=params_actuales, session_state=st.session_state
            )
            if not _inact_v:
                continue
            _c_upd = dict(_c)
            _c_upd["secciones_inactivas"] = list(_inact_v)
            confirm_filtrada.append(_c_upd)
        if confirm_filtrada != confirm_lista:
            if confirm_filtrada:
                st.session_state["_preset_confirm_activar"] = confirm_filtrada
            else:
                st.session_state.pop("_preset_confirm_activar", None)
        confirm_lista = confirm_filtrada
        for idx_c, confirm_act in enumerate(confirm_lista):
            secs_inact_c = list(confirm_act.get("secciones_inactivas") or [])
            tipo_c = str(confirm_act.get("tipo_accion", "aplicar_presets"))
            nom_c = str(
                confirm_act.get("nombre")
                or (confirm_act.get("nombres")[0] if confirm_act.get("nombres") else "")
            ).strip()
            verbo_c = "cargar" if tipo_c == "cargar_edicion_preset" else "aplicar"
            art_menu = "esos menús" if len(secs_inact_c) > 1 else "ese menú"
            est_txt = "están desactivadas" if len(secs_inact_c) > 1 else "está desactivada"
            st.warning(
                f"⚠️ Chunckie **{nom_c}**: **{_etiquetas_cortas(secs_inact_c)}** {est_txt} actualmente. "
                f"¿Deseas activar {art_menu} y {verbo_c} sus cambios?"
            )

            def _confirmar_activar_cb(
                _idx=idx_c,
                _tipo=tipo_c,
                _nombre=nom_c,
                _secciones=list(confirm_act.get("secciones") or []),
                _backup=copy.deepcopy(confirm_act.get("backup_snapshot")),
            ) -> None:
                actual_raw = st.session_state.get("_preset_confirm_activar")
                lista_act = (
                    [actual_raw]
                    if isinstance(actual_raw, dict)
                    else (list(actual_raw) if isinstance(actual_raw, list) else [])
                )
                restantes = [c for i, c in enumerate(lista_act) if i != _idx]
                if restantes:
                    st.session_state["_preset_confirm_activar"] = restantes
                else:
                    st.session_state.pop("_preset_confirm_activar", None)
                accion_ok = {
                    "tipo": _tipo,
                    "confirmar_activar": True,
                    "mantener_pendientes_confirm": bool(restantes),
                    "backup_snapshot": _backup,
                }
                if _tipo == "cargar_edicion_preset":
                    accion_ok["nombre"] = _nombre
                    accion_ok["secciones"] = list(_secciones)
                else:
                    accion_ok["nombres"] = [_nombre]
                st.session_state["_pending_cfg_action"] = accion_ok

            def _cancelar_activar_cb(_idx=idx_c, _nombre=nom_c) -> None:
                actual_raw = st.session_state.get("_preset_confirm_activar")
                lista_act = (
                    [actual_raw]
                    if isinstance(actual_raw, dict)
                    else (list(actual_raw) if isinstance(actual_raw, list) else [])
                )
                restantes = [c for i, c in enumerate(lista_act) if i != _idx]
                if restantes:
                    st.session_state["_preset_confirm_activar"] = restantes
                else:
                    st.session_state.pop("_preset_confirm_activar", None)
                st.session_state["_preset_feedback"] = (
                    "info",
                    f"ℹ️ Cancelado **{_nombre}**. No se activó ni modificó ningún menú de ese Chunckie.",
                )

            suf_key = "" if idx_c == 0 else f"_{idx_c}"
            cc_ok, cc_no = st.columns(2)
            cc_ok.button(
                f"✅ Sí, activar y {verbo_c}",
                key=f"btn_confirmar_activar_chunckie{suf_key}",
                type="primary",
                use_container_width=True,
                on_click=_confirmar_activar_cb,
            )
            cc_no.button(
                "❌ Cancelar",
                key=f"btn_cancelar_activar_chunckie{suf_key}",
                use_container_width=True,
                on_click=_cancelar_activar_cb,
            )

        st.markdown("**Aplicar Chunckies**")
        if not nombres_presets:
            st.caption(
                "Aún no tienes Chunckies guardados. Crea uno abajo eligiendo solo las secciones del sidebar que quieres modificar."
            )
        else:
            sel_prev = list(st.session_state.get("presets_aplicar_multiselect", []))
            sel_valida = [n for n in sel_prev if n in presets]
            if sel_valida != sel_prev:
                st.session_state["presets_aplicar_multiselect"] = sel_valida

            def _fmt_aplicar_preset(nom_p: str) -> str:
                if editando_nom_vivo and nom_p == editando_nom_vivo:
                    return f"{nom_p} (en edición)"
                return nom_p

            seleccionados = list(
                st.multiselect(
                    "Elige uno o varios Chunckies (se aplican en orden):",
                    options=nombres_presets,
                    format_func=_fmt_aplicar_preset,
                    key="presets_aplicar_multiselect",
                    placeholder="Ej: Lista Tech + Salidas rápidas...",
                    help="Puedes combinar varios Chunckies a la vez; cada uno modifica solo sus secciones sin tocar el resto del sidebar.",
                )
            )
            bloqueado_por_edicion = bool(
                editando_nom_vivo and editando_nom_vivo in seleccionados
            )
            if bloqueado_por_edicion:
                st.warning(
                    f"⚠️ No puedes aplicar **{editando_nom_vivo}** mientras está siendo editado. "
                    "Pulsa **💾 Actualizar Chunckie** o **❌ Cancelar actualización** abajo."
                )
            if seleccionados and not bloqueado_por_edicion:
                parche_prev, secs_comb, solapadas = PresetManager.componer_presets(
                    seleccionados, presets=presets
                )
                if secs_comb:
                    st.caption(f"Modificará: **{_etiquetas_cortas(secs_comb)}**")
                    deshab_prev = detectar_secciones_deshabilitadas_chunckie(secs_comb)
                    if deshab_prev:
                        st.warning(
                            f"⚠️ **{_etiquetas_cortas(list(deshab_prev.keys()))}** está deshabilitada "
                            "mientras **Modo Replay** esté activo y no se aplicará hasta que lo desactives."
                        )
                    for _nom_p in seleccionados:
                        _item_p = presets.get(_nom_p)
                        if not isinstance(_item_p, dict):
                            continue
                        _secs_p = PresetManager.normalizar_secciones(_item_p.get("secciones"))
                        _deshab_p = detectar_secciones_deshabilitadas_chunckie(_secs_p)
                        _secs_ap_p = [s for s in _secs_p if s not in _deshab_p]
                        _inact_p = detectar_secciones_inactivas_en_ui(
                            _secs_ap_p, params=params_actuales, session_state=st.session_state
                        )
                        if _inact_p:
                            est_p = "están desactivadas" if len(_inact_p) > 1 else "está desactivada"
                            st.info(
                                f"ℹ️ Chunckie **{_nom_p}**: **{_etiquetas_cortas(_inact_p)}** {est_p}. "
                                "Al pulsar **Aplicar seleccionados** se te preguntará si deseas activarla."
                            )
                if "condiciones_pos" in secs_comb and "condiciones_cierre_default" in parche_prev:
                    cond_prev_ap = normalizar_condiciones_cierre(
                        parche_prev["condiciones_cierre_default"]
                    )
                    if cond_prev_ap.get("activa"):
                        st.caption(
                            f"⚡ Plantilla a aplicar: **{resumir_condiciones_cierre(cond_prev_ap)}**"
                        )
                    else:
                        st.warning(
                            "⚠️ La plantilla de cierre en este Chunckie está **Desactivada** "
                            "(al aplicarlo desmarcará *⚡ Activar cierre por condiciones*). "
                            "Para guardarle reglas activas, actívalas en **6️⃣ Posiciones y Diario** y actualízalo abajo."
                        )
                if "alertas" in secs_comb:
                    st.caption(
                        f"🎯 Alertas a aplicar: **{_resumen_alertas_chunckie(parche_prev)}**"
                    )
                if "premarket" in secs_comb:
                    st.caption(
                        f"🌅 Pre-Market a aplicar: **{_resumen_premarket_chunckie(parche_prev)}**"
                    )
                if "filtros_hm" in secs_comb:
                    st.caption(
                        f"🗺️ Mapas de calor a aplicar: **{_resumen_filtros_hm_chunckie(parche_prev)}**"
                    )
                for _sec_tc, _tkey_tc in SEC_ID_A_TABLA_KEY.items():
                    if _sec_tc in secs_comb:
                        _meta_tc = TABLAS_CON_MENU[_tkey_tc]
                        st.caption(
                            f"📋 {_meta_tc['nombre_corto']}: "
                            f"**{resumir_estado_menu_tabla(parche_prev.get(_meta_tc['clave_cfg']))}**"
                        )
                if solapadas:
                    st.caption(
                        f"⚠️ Solapamiento en {_etiquetas_cortas(solapadas)} (prevalece el último elegido)."
                    )

            def _aplicar_presets_cb(
                _sel=list(seleccionados),
                _params_ref=params_actuales,
            ) -> None:
                st.session_state["_pending_cfg_action"] = {
                    "tipo": "aplicar_presets",
                    "nombres": list(_sel),
                    "backup_snapshot": construir_snapshot_actual(_params_ref),
                }

            st.button(
                "⚡ Aplicar seleccionados",
                key="btn_aplicar_presets_parciales",
                disabled=(not seleccionados or bloqueado_por_edicion),
                use_container_width=True,
                on_click=_aplicar_presets_cb,
            )

        undo_snap = st.session_state.get("_preset_undo_snapshot")
        if isinstance(undo_snap, dict):
            etq_undo = str(undo_snap.get("etiqueta", "") or "").strip()
            lbl_undo = f"↩️ Deshacer {etq_undo}" if etq_undo else "↩️ Deshacer último cambio"

            def _deshacer_preset_cb() -> None:
                st.session_state["_pending_cfg_action"] = {
                    "tipo": "deshacer_cambio",
                    "destino_feedback": "presets",
                }

            st.button(
                lbl_undo,
                key="btn_deshacer_preset",
                use_container_width=True,
                help="Revierte los cambios aplicados por este Chunckie/restablecimiento (quitar del selector arriba no revierte lo ya aplicado).",
                on_click=_deshacer_preset_cb,
            )

        st.divider()

        st.markdown("**Crear o actualizar Chunckie**")
        editando_nom = str(st.session_state.get("_preset_editando_nombre", "") or "").strip()
        if editando_nom and editando_nom not in presets:
            st.session_state.pop("_preset_editando_nombre", None)
            editando_nom = ""
        nombre_nuevo = st.text_input(
            "Nombre del Chunckie",
            placeholder="Ej: Lista Tech, Salidas rápidas, Día FOMC",
            key="input_nombre_preset",
            disabled=bool(editando_nom),
            help=(
                "Bloqueado mientras actualizas este Chunckie. Pulsa ❌ Cancelar actualización si deseas crear uno nuevo."
                if editando_nom
                else None
            ),
        )
        nom_limpio_prev = str(nombre_nuevo or "").strip()
        existentes_lower = {k.lower(): k for k in presets}
        if editando_nom and nom_limpio_prev.lower() != editando_nom.lower():
            st.session_state.pop("_preset_editando_nombre", None)
            editando_nom = ""
        es_actualizacion_edit = bool(
            editando_nom and nom_limpio_prev.lower() == editando_nom.lower()
        )
        nombre_duplicado = bool(
            nom_limpio_prev
            and nom_limpio_prev.lower() in existentes_lower
            and not es_actualizacion_edit
        )
        if es_actualizacion_edit:
            st.caption(f"✏️ Actualizando Chunckie cargado: **{editando_nom}**")
        elif nombre_duplicado:
            st.warning(
                f"⚠️ El nombre **{existentes_lower[nom_limpio_prev.lower()]}** ya está tomado. "
                "Elige otro nombre (o cárgalo con **✏️ Cargar** abajo si deseas actualizarlo)."
            )
        deshab_replay_todas = detectar_secciones_deshabilitadas_chunckie(ORDEN_SECCIONES_PRESET)
        secciones_activas_guardar = [
            s
            for s in ORDEN_SECCIONES_PRESET
            if s not in deshab_replay_todas
            and seccion_esta_activada(s, params=params_actuales, session_state=st.session_state)
        ]

        def _sel_secciones_cb(_secs: list[str]) -> None:
            st.session_state["_pending_cfg_action"] = {
                "tipo": "seleccionar_secciones_preset",
                "secciones": list(_secs),
            }

        c_all, c_clr = st.columns(2)
        c_all.button(
            "Todas activas",
            key="btn_preset_sec_todas",
            use_container_width=True,
            help="Seleccionar todas las secciones actualmente activadas",
            on_click=_sel_secciones_cb,
            args=(list(secciones_activas_guardar),),
        )
        c_clr.button(
            "Limpiar",
            key="btn_preset_sec_limpiar",
            use_container_width=True,
            help="Desmarcar todas las secciones",
            on_click=_sel_secciones_cb,
            args=([],),
        )

        def _fmt_sec_guardar(sec_id: str) -> str:
            etq = PresetManager.etiqueta_seccion(sec_id)
            if sec_id in deshab_replay_todas:
                return f"{etq} (pausada en Replay)"
            if not seccion_esta_activada(sec_id, params=params_actuales, session_state=st.session_state):
                return f"{etq} (desactivada)"
            return etq

        secciones_sel = list(
            st.multiselect(
                "Secciones a incluir:",
                options=list(ORDEN_SECCIONES_PRESET),
                format_func=_fmt_sec_guardar,
                key="presets_secciones_multiselect",
                placeholder="Elige qué secciones (sidebar, mapas o tablas) guardará este Chunckie...",
            )
        )

        secs_inactivas_guardar = detectar_secciones_inactivas_en_ui(
            secciones_sel, params=params_actuales, session_state=st.session_state
        )
        secs_replay_guardar = [s for s in secciones_sel if s in deshab_replay_todas]
        secs_bloqueadas_guardar = PresetManager.normalizar_secciones(
            list(secs_inactivas_guardar) + list(secs_replay_guardar)
        )
        if secs_bloqueadas_guardar:
            st.warning(
                "⚠️ Solo puedes guardar secciones activadas: "
                f"**{_etiquetas_cortas(secs_bloqueadas_guardar)}**. "
                "Activa su checkbox correspondiente (o quítalas de la selección) para guardar el Chunckie."
            )

        cond_pos_invalidas_ch: list[str] = []
        if "condiciones_pos" in secciones_sel:
            cond_vivo_ch = normalizar_condiciones_cierre(
                params_actuales.get("condiciones_cierre_default")
            )
            st.session_state["_sidebar_cond_vivo_mostrado"] = dict(cond_vivo_ch)
            if cond_vivo_ch.get("activa"):
                cond_pos_invalidas_ch = PositionManager.validar_condiciones_cierre(cond_vivo_ch)
                if cond_pos_invalidas_ch:
                    st.warning(
                        "⚠️ Las reglas activas de cierre en **6️⃣ Posiciones y Diario** tienen un error "
                        f"({cond_pos_invalidas_ch[0]}). Corrígelas antes de guardar este Chunckie."
                    )
                else:
                    st.caption(
                        f"⚡ Capturará: **{resumir_condiciones_cierre(cond_vivo_ch)}**"
                    )
            else:
                st.warning(
                    "⚠️ Capturará: **Desactivada**. Si guardas ahora, este Chunckie "
                    "desactivará *⚡ Activar cierre por condiciones* al aplicarlo. "
                    "Marca primero las reglas en **6️⃣ Posiciones** (*Gestionar Posición Abierta* o *Registrar Nueva Posición*)."
                )

        if "ntfy" in secciones_sel and "ntfy" not in secs_bloqueadas_guardar:
            st.caption(
                f"🔔 Capturará Notificaciones: **{_resumen_ntfy_chunckie(params_actuales)}**"
            )

        if "alertas" in secciones_sel and "alertas" not in secs_bloqueadas_guardar:
            datos_al_vivo = {
                "ntfy_alertas_precio": params_actuales.get("ntfy_alertas_precio", True),
                "ntfy_movil_alertas": params_actuales.get("ntfy_movil_alertas", True),
                "browser_notif_alertas": params_actuales.get("browser_notif_alertas", False),
                "alertas_precio_activas": st.session_state.get(
                    "alertas_precio_activas",
                    params_actuales.get("alertas_precio_activas", []),
                ),
            }
            st.caption(
                f"🎯 Capturará Alertas: **{_resumen_alertas_chunckie(datos_al_vivo)}**"
            )

        if "premarket" in secciones_sel:
            st.caption(
                f"🌅 Capturará Pre-Market: **{_resumen_premarket_chunckie(params_actuales)}**"
            )
        if "filtros_hm" in secciones_sel:
            st.caption(
                f"🗺️ Capturará Mapas de calor: **{_resumen_filtros_hm_chunckie(params_actuales)}**"
            )
        for _sec_tc, _tkey_tc in SEC_ID_A_TABLA_KEY.items():
            if _sec_tc in secciones_sel:
                _meta_tc = TABLAS_CON_MENU[_tkey_tc]
                _est_tc = leer_estado_menu_tabla(
                    _tkey_tc,
                    session_state=st.session_state,
                    fallback=params_actuales.get(_meta_tc["clave_cfg"]),
                )
                st.caption(
                    f"📋 Capturará {_meta_tc['nombre_corto']}: "
                    f"**{resumir_estado_menu_tabla(_est_tc)}**"
                )

        etq_guardar = (
            "💾 Actualizar Chunckie"
            if es_actualizacion_edit
            else "💾 Guardar Chunckie"
        )

        def _guardar_preset_cb(
            _nom_raw=nombre_nuevo,
            _secs=list(secciones_sel),
            _bloq=list(secs_bloqueadas_guardar),
            _dup=bool(nombre_duplicado),
            _es_act=bool(es_actualizacion_edit),
            _edit_nom=editando_nom,
            _ex_low=dict(existentes_lower),
            _params_ref=params_actuales,
        ) -> None:
            nom_limpio = str(_nom_raw or "").strip()
            if not nom_limpio:
                st.session_state["_preset_feedback"] = (
                    "warning",
                    "⚠️ Escribe un nombre para el Chunckie.",
                )
                return
            if _dup:
                st.session_state["_preset_feedback"] = (
                    "warning",
                    f"⚠️ El nombre **{_ex_low.get(nom_limpio.lower(), nom_limpio)}** ya está tomado. "
                    "Elige otro nombre o cárgalo con **✏️ Cargar** para actualizarlo.",
                )
                return
            if not _secs:
                st.session_state["_preset_feedback"] = (
                    "warning",
                    "⚠️ Elige al menos una sección para incluir.",
                )
                return
            if _bloq:
                st.session_state["_preset_feedback"] = (
                    "warning",
                    f"⚠️ No se puede guardar: activa primero **{_etiquetas_cortas(_bloq)}**.",
                )
                return
            nom_destino = _edit_nom if _es_act else nom_limpio
            datos_capturados = PresetManager.extraer_datos_secciones(
                params=_params_ref,
                secciones=_secs,
                session_state=st.session_state,
            )
            PresetManager.guardar_preset(
                nombre=nom_destino,
                secciones=_secs,
                datos=datos_capturados,
            )
            accion_msg = "actualizado" if _es_act else "guardado"
            st.session_state["_preset_feedback"] = (
                "success",
                f"✅ Chunckie **{nom_destino}** {accion_msg} ({len(_secs)} "
                f"{'sección' if len(_secs) == 1 else 'secciones'}).",
            )
            st.session_state["_pending_cfg_action"] = {"tipo": "limpiar_form_preset"}

        st.button(
            etq_guardar,
            key="btn_guardar_preset_parcial",
            disabled=bool(cond_pos_invalidas_ch or secs_bloqueadas_guardar or nombre_duplicado),
            use_container_width=True,
            on_click=_guardar_preset_cb,
        )
        if es_actualizacion_edit:
            def _cancelar_edicion_cb(_nom=editando_nom) -> None:
                st.session_state.pop("_preset_editando_nombre", None)
                st.session_state["_pending_cfg_action"] = {"tipo": "limpiar_form_preset"}
                st.session_state["_preset_feedback"] = (
                    "info",
                    f"ℹ️ Actualización de **{_nom}** cancelada.",
                )

            st.button(
                "❌ Cancelar actualización",
                key="btn_cancelar_edicion_preset",
                use_container_width=True,
                help="Sale del modo edición y limpia el formulario sin modificar el Chunckie guardado.",
                on_click=_cancelar_edicion_cb,
            )

        if nombres_presets:
            st.divider()
            st.markdown("**Chunckies guardados**")
            preset_admin = st.selectbox(
                "Inspeccionar o eliminar Chunckie:",
                options=nombres_presets,
                key="preset_admin_sel",
            )
            info_admin = presets.get(preset_admin, {})
            secs_admin = info_admin.get("secciones", [])
            fecha_admin = info_admin.get("actualizado_en", "")
            suf_fecha = f" · {fecha_admin}" if fecha_admin else ""
            st.caption(f"{_etiquetas_cortas(secs_admin)}{suf_fecha}")
            if "condiciones_pos" in secs_admin and isinstance(info_admin.get("datos"), dict):
                cond_adm = info_admin["datos"].get("condiciones_cierre_default")
                if cond_adm is not None:
                    st.caption(f"⚡ Plantilla: **{_resumen_cond_pos_chunckie(cond_adm)}**")
            if "premarket" in secs_admin and isinstance(info_admin.get("datos"), dict):
                st.caption(
                    f"🌅 Pre-Market: **{_resumen_premarket_chunckie(info_admin['datos'])}**"
                )
            if "filtros_hm" in secs_admin and isinstance(info_admin.get("datos"), dict):
                st.caption(
                    f"🗺️ Mapas de calor: **{_resumen_filtros_hm_chunckie(info_admin['datos'])}**"
                )
            if isinstance(info_admin.get("datos"), dict):
                for _sec_tc, _tkey_tc in SEC_ID_A_TABLA_KEY.items():
                    if _sec_tc in secs_admin:
                        _meta_tc = TABLAS_CON_MENU[_tkey_tc]
                        st.caption(
                            f"📋 {_meta_tc['nombre_corto']}: "
                            f"**{resumir_estado_menu_tabla(info_admin['datos'].get(_meta_tc['clave_cfg']))}**"
                        )

            def _cargar_edit_cb(
                _nom=preset_admin,
                _secs=list(secs_admin),
                _params_ref=params_actuales,
            ) -> None:
                st.session_state["_pending_cfg_action"] = {
                    "tipo": "cargar_edicion_preset",
                    "nombre": _nom,
                    "secciones": list(_secs),
                    "backup_snapshot": construir_snapshot_actual(_params_ref),
                }

            def _eliminar_preset_cb(_nom=preset_admin) -> None:
                PresetManager.eliminar_preset(_nom)
                if st.session_state.get("_preset_editando_nombre") == _nom:
                    st.session_state.pop("_preset_editando_nombre", None)
                st.session_state["_preset_feedback"] = (
                    "info",
                    f"🗑️ Chunckie **{_nom}** eliminado.",
                )

            ca1, ca2 = st.columns(2)
            ca1.button(
                "✏️ Cargar",
                key="btn_cargar_edit_preset",
                use_container_width=True,
                help="Prepara este Chunckie arriba en 'Crear o actualizar Chunckie' para actualizarlo con los valores actuales de sus secciones.",
                on_click=_cargar_edit_cb,
            )
            ca2.button(
                "🗑️ Eliminar",
                key="btn_eliminar_preset",
                use_container_width=True,
                on_click=_eliminar_preset_cb,
            )
