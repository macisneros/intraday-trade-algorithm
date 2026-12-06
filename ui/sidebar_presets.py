from __future__ import annotations

import copy
import streamlit as st
from positions_manager import (
    PositionManager,
    normalizar_condiciones_cierre,
    resumir_condiciones_cierre,
)
from ui.presets_manager import ORDEN_SECCIONES_PRESET, PresetManager
from ui.state_manager import IntradayStateManager


def _resumen_cond_pos_chunckie(cond_raw) -> str:
    cond = normalizar_condiciones_cierre(cond_raw)
    if not cond.get("activa"):
        return "Desactivada"
    return resumir_condiciones_cierre(cond)


def _etiquetas_cortas(secciones: list[str]) -> str:
    return " · ".join(
        PresetManager.etiqueta_seccion(sec).split(" (", 1)[0] for sec in secciones
    )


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
    snap["modo_replay"] = bool(
        st.session_state.get("toggle_modo_replay", params.get("modo_replay", False))
    )
    snap["replay_ts_iso"] = str(
        st.session_state.get("replay_ts_iso", params.get("replay_ts_iso", "")) or ""
    ).strip()
    return snap


def procesar_accion_config_pendiente() -> None:
    """Ejecuta acciones diferidas (aplicar presets, restablecer, deshacer) antes de instanciar widgets."""
    accion = st.session_state.pop("_pending_cfg_action", None)
    if not isinstance(accion, dict):
        return

    tipo = str(accion.get("tipo", "")).strip()

    if tipo == "aplicar_presets":
        nombres = [str(n).strip() for n in (accion.get("nombres") or []) if str(n).strip()]
        catalogo = PresetManager.cargar_presets()
        parche, secciones, _ = PresetManager.componer_presets(nombres, presets=catalogo)
        if not parche or not secciones:
            st.session_state["_preset_feedback"] = (
                "warning",
                "⚠️ No se encontraron cambios válidos en los Chunckies seleccionados.",
            )
            return

        backup = accion.get("backup_snapshot")
        if isinstance(backup, dict):
            backup_parcial = {
                k: copy.deepcopy(v) for k, v in backup.items() if k in parche
            }
            etq_chunckies = (
                f"Chunckie ({nombres[0]})"
                if len(nombres) == 1
                else f"Chunckies ({', '.join(nombres)})"
            )
            st.session_state["_preset_undo_snapshot"] = {
                "completo": False,
                "secciones": list(secciones),
                "datos": backup_parcial,
                "etiqueta": etq_chunckies,
            }

        aplicadas = IntradayStateManager.aplicar_parche_a_session_state(
            parche, secciones=secciones, desde_chunckie=True
        )
        suf_cond = ""
        if "condiciones_pos" in aplicadas and "condiciones_cierre_default" in parche:
            cond_ap = normalizar_condiciones_cierre(parche.get("condiciones_cierre_default"))
            if cond_ap.get("activa"):
                suf_cond = f" · ⚡ **{resumir_condiciones_cierre(cond_ap)}**"
            else:
                suf_cond = " · ⚠️ Plantilla guardada como **Desactivada** (desactivó el cierre condicional)"
        st.session_state["_preset_feedback"] = (
            "success",
            f"✅ Aplicado: **{', '.join(nombres)}** ({len(aplicadas)} "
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
        secs = PresetManager.normalizar_secciones(accion.get("secciones"))
        if nom:
            st.session_state["input_nombre_preset"] = nom
        st.session_state["presets_secciones_multiselect"] = secs
        st.session_state["_preset_feedback"] = (
            "info",
            f"✏️ Cargado **{nom}** para actualizar ({len(secs)} "
            f"{'sección' if len(secs) == 1 else 'secciones'}). Ajusta el sidebar y pulsa Guardar Chunckie.",
        )
        return

    if tipo == "limpiar_form_preset":
        st.session_state["input_nombre_preset"] = ""
        st.session_state["presets_secciones_multiselect"] = []
        return

    if tipo == "seleccionar_secciones_preset":
        st.session_state["presets_secciones_multiselect"] = PresetManager.normalizar_secciones(
            accion.get("secciones")
        )
        return


def render_presets_parciales(params_actuales: dict) -> None:
    """Renderiza el panel de Chunckies (piezas de configuración) en el sidebar."""
    presets = PresetManager.cargar_presets()
    nombres_presets = list(presets.keys())

    with st.sidebar.expander("🧩 Chunckies", expanded=False):
        feedback = st.session_state.pop("_preset_feedback", None)
        if isinstance(feedback, (tuple, list)) and len(feedback) == 2:
            nivel, msg = feedback
            if nivel == "success":
                st.success(msg)
            elif nivel == "warning":
                st.warning(msg)
            else:
                st.info(msg)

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

            seleccionados = list(
                st.multiselect(
                    "Elige uno o varios Chunckies (se aplican en orden):",
                    options=nombres_presets,
                    key="presets_aplicar_multiselect",
                    placeholder="Ej: Lista Tech + Salidas rápidas...",
                    help="Puedes combinar varios Chunckies a la vez; cada uno modifica solo sus secciones sin tocar el resto del sidebar.",
                )
            )
            if seleccionados:
                parche_prev, secs_comb, solapadas = PresetManager.componer_presets(
                    seleccionados, presets=presets
                )
                if secs_comb:
                    st.caption(f"Modificará: **{_etiquetas_cortas(secs_comb)}**")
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
                            "Para guardarle reglas activas, actívalas en **5️⃣ Posiciones** y actualízalo abajo."
                        )
                if solapadas:
                    st.caption(
                        f"⚠️ Solapamiento en {_etiquetas_cortas(solapadas)} (prevalece el último elegido)."
                    )

            if st.button(
                "⚡ Aplicar seleccionados",
                key="btn_aplicar_presets_parciales",
                disabled=not seleccionados,
                use_container_width=True,
            ):
                st.session_state["_pending_cfg_action"] = {
                    "tipo": "aplicar_presets",
                    "nombres": list(seleccionados),
                    "backup_snapshot": construir_snapshot_actual(params_actuales),
                }
                st.rerun()

        undo_snap = st.session_state.get("_preset_undo_snapshot")
        if isinstance(undo_snap, dict):
            if st.button(
                "↩️ Deshacer último cambio",
                key="btn_deshacer_preset",
                use_container_width=True,
            ):
                st.session_state["_pending_cfg_action"] = {
                    "tipo": "deshacer_cambio",
                    "destino_feedback": "presets",
                }
                st.rerun()

        st.divider()

        st.markdown("**Crear o actualizar Chunckie**")
        nombre_nuevo = st.text_input(
            "Nombre del Chunckie",
            placeholder="Ej: Lista Tech, Salidas rápidas, Día FOMC",
            key="input_nombre_preset",
        )
        c_all, c_clr = st.columns(2)
        if c_all.button(
            "Todas",
            key="btn_preset_sec_todas",
            use_container_width=True,
            help="Seleccionar todas las secciones del sidebar",
        ):
            st.session_state["_pending_cfg_action"] = {
                "tipo": "seleccionar_secciones_preset",
                "secciones": list(ORDEN_SECCIONES_PRESET),
            }
            st.rerun()
        if c_clr.button(
            "Limpiar",
            key="btn_preset_sec_limpiar",
            use_container_width=True,
            help="Desmarcar todas las secciones",
        ):
            st.session_state["_pending_cfg_action"] = {
                "tipo": "seleccionar_secciones_preset",
                "secciones": [],
            }
            st.rerun()

        secciones_sel = list(
            st.multiselect(
                "Secciones del sidebar a incluir:",
                options=list(ORDEN_SECCIONES_PRESET),
                format_func=PresetManager.etiqueta_seccion,
                key="presets_secciones_multiselect",
                placeholder="Elige qué secciones del sidebar guardará este Chunckie...",
            )
        )

        cond_pos_invalidas_ch: list[str] = []
        if "condiciones_pos" in secciones_sel:
            cond_vivo_ch = normalizar_condiciones_cierre(
                params_actuales.get("condiciones_cierre_default")
            )
            st.session_state["_sidebar_cond_vivo_mostrado"] = dict(cond_vivo_ch)
            cond_pos_invalidas_ch = PositionManager.validar_condiciones_cierre(cond_vivo_ch)
            if cond_pos_invalidas_ch:
                st.warning(
                    "⚠️ Las reglas activas de cierre en **5️⃣ Posiciones** tienen un error "
                    f"({cond_pos_invalidas_ch[0]}). Corrígelas antes de guardar este Chunckie."
                )
            elif cond_vivo_ch.get("activa"):
                st.caption(
                    f"⚡ Capturará: **{resumir_condiciones_cierre(cond_vivo_ch)}**"
                )
            else:
                st.warning(
                    "⚠️ Capturará: **Desactivada**. Si guardas ahora, este Chunckie "
                    "desactivará *⚡ Activar cierre por condiciones* al aplicarlo. "
                    "Marca primero las reglas en **5️⃣ Posiciones** (*Gestionar Posición Abierta* o *Registrar Nueva Posición*)."
                )

        etq_guardar = (
            "💾 Actualizar Chunckie"
            if nombre_nuevo.strip() in presets
            else "💾 Guardar Chunckie"
        )
        if st.button(
            etq_guardar,
            key="btn_guardar_preset_parcial",
            disabled=bool(cond_pos_invalidas_ch),
            use_container_width=True,
        ):
            nom_limpio = str(nombre_nuevo or "").strip()
            if not nom_limpio:
                st.warning("⚠️ Escribe un nombre para el Chunckie.")
            elif not secciones_sel:
                st.warning("⚠️ Elige al menos una sección del sidebar para incluir.")
            else:
                datos_capturados = PresetManager.extraer_datos_secciones(
                    params=params_actuales,
                    secciones=secciones_sel,
                    session_state=st.session_state,
                )
                PresetManager.guardar_preset(
                    nombre=nom_limpio,
                    secciones=secciones_sel,
                    datos=datos_capturados,
                )
                st.session_state["_preset_feedback"] = (
                    "success",
                    f"✅ Chunckie **{nom_limpio}** guardado ({len(secciones_sel)} "
                    f"{'sección' if len(secciones_sel) == 1 else 'secciones'}).",
                )
                st.session_state["_pending_cfg_action"] = {"tipo": "limpiar_form_preset"}
                st.rerun()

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

            ca1, ca2 = st.columns(2)
            if ca1.button(
                "✏️ Cargar",
                key="btn_cargar_edit_preset",
                use_container_width=True,
                help="Carga nombre y secciones arriba para actualizar este Chunckie con tu configuración actual.",
            ):
                st.session_state["_pending_cfg_action"] = {
                    "tipo": "cargar_edicion_preset",
                    "nombre": preset_admin,
                    "secciones": list(secs_admin),
                }
                st.rerun()
            if ca2.button(
                "🗑️ Eliminar",
                key="btn_eliminar_preset",
                use_container_width=True,
            ):
                PresetManager.eliminar_preset(preset_admin)
                st.session_state["_preset_feedback"] = (
                    "info",
                    f"🗑️ Chunckie **{preset_admin}** eliminado.",
                )
                st.rerun()
