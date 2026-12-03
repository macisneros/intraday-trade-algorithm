import uuid
import streamlit as st
from ui.sidebar_helpers import ahora_ny_str


def _obtener_ultimo_precio_alerta(ticker: str) -> float | None:
    tk_up = str(ticker or "").strip().upper()
    if not tk_up:
        return None

    for key_df in ("ultimo_cuadro_ind", "cuadro_ind_actual", "ultimo_cuadro_est"):
        df_ind = st.session_state.get(key_df)
        if hasattr(df_ind, "empty") and not df_ind.empty and "Ticker" in df_ind.columns:
            sub = df_ind[
                df_ind["Ticker"].astype(str).str.strip().str.upper() == tk_up
            ]
            if not sub.empty:
                for col_precio in ("Precio", "Ultimo_Precio", "Close"):
                    if col_precio in sub.columns:
                        try:
                            val = float(sub.iloc[-1][col_precio])
                            if val > 0:
                                return val
                        except (TypeError, ValueError):
                            pass

    datos_mtf = st.session_state.get("ultimo_datos_mtf") or st.session_state.get("datos_mtf_actual")
    if isinstance(datos_mtf, dict):
        info_tk = datos_mtf.get(tk_up)
        if isinstance(info_tk, dict):
            for marco in ("5m", "15m", "1h", "4h", "1D", "1W"):
                df_m = info_tk.get(marco)
                if hasattr(df_m, "empty") and not df_m.empty and "Close" in df_m.columns:
                    try:
                        serie = df_m["Close"].dropna()
                        if not serie.empty:
                            val = float(serie.iloc[-1])
                            if val > 0:
                                return val
                    except (TypeError, ValueError, IndexError):
                        pass

    return None


def _condicion_se_cumple_actualmente(
    condicion: str, precio_obj: float, precio_actual: float | None
) -> bool:
    if precio_actual is None or precio_actual <= 0:
        return True
    cond = str(condicion).strip()
    if cond == ">=":
        return precio_actual >= precio_obj
    if cond == "<=":
        return precio_actual <= precio_obj
    return True


def _on_cambio_caja_ntfy(caja_modificada: str) -> None:
    prev_compra = list(st.session_state.get("_ntfy_compra_sel", []))
    prev_venta = list(st.session_state.get("_ntfy_venta_sel", []))
    prev_ambas = list(st.session_state.get("_ntfy_ambas_sel", []))

    cur_compra = list(st.session_state.get("ui_ntfy_solo_compra", prev_compra))
    cur_venta = list(st.session_state.get("ui_ntfy_solo_venta", prev_venta))
    cur_ambas = list(st.session_state.get("ui_ntfy_ambas", prev_ambas))

    bloqueados: list[str] = []

    if caja_modificada == "compra":
        nuevos = [tk for tk in cur_compra if tk not in set(prev_compra)]
        bloqueados = [tk for tk in nuevos if tk in cur_venta or tk in cur_ambas]
        cur_compra = [tk for tk in cur_compra if not (tk in nuevos and (tk in prev_venta or tk in prev_ambas))]
    elif caja_modificada == "venta":
        nuevos = [tk for tk in cur_venta if tk not in set(prev_venta)]
        bloqueados = [tk for tk in nuevos if tk in cur_compra or tk in cur_ambas]
        cur_venta = [tk for tk in cur_venta if not (tk in nuevos and (tk in prev_compra or tk in prev_ambas))]
    elif caja_modificada == "ambas":
        nuevos = [tk for tk in cur_ambas if tk not in set(prev_ambas)]
        bloqueados = [tk for tk in nuevos if tk in cur_compra or tk in cur_venta]
        cur_ambas = [tk for tk in cur_ambas if not (tk in nuevos and (tk in prev_compra or tk in prev_ambas))]

    final_compra = list(dict.fromkeys(cur_compra))
    usados = set(final_compra)
    final_venta = [tk for tk in dict.fromkeys(cur_venta) if tk not in usados]
    usados.update(final_venta)
    final_ambas = [tk for tk in dict.fromkeys(cur_ambas) if tk not in usados]

    st.session_state["_ntfy_compra_sel"] = final_compra
    st.session_state["_ntfy_venta_sel"] = final_venta
    st.session_state["_ntfy_ambas_sel"] = final_ambas

    st.session_state["ntfy_solo_compra_tickers"] = list(final_compra)
    st.session_state["ntfy_solo_venta_tickers"] = list(final_venta)
    st.session_state["ntfy_ambas_tickers"] = list(final_ambas)

    if bloqueados:
        unicos = list(dict.fromkeys(bloqueados))
        st.session_state["ntfy_aviso_duplicado"] = (
            "⚠️ Ya asignado en otra caja: "
            + ", ".join(unicos)
            + ". Quítalo primero de la otra caja para moverlo."
        )
    else:
        st.session_state["ntfy_aviso_duplicado"] = ""


def render_notificaciones(cfg: dict, todos_los_activos: list[str]) -> dict:
    tema_default = str(st.secrets.get("NTFY_TOPIC", ""))
    ntfy_tema = str(cfg.get("ntfy_tema") or tema_default).strip()

    if "ntfy_activo" not in st.session_state:
        st.session_state["ntfy_activo"] = bool(cfg.get("ntfy_activo", True))

    alcance_ntfy_opciones = ["General", "Solo favoritos", "Activos específicos"]
    if "ntfy_alcance_radio" not in st.session_state:
        alcance_guardado = str(cfg.get("ntfy_alcance", "")).strip()
        if alcance_guardado in alcance_ntfy_opciones:
            alcance_ini = alcance_guardado
        elif bool(cfg.get("ntfy_solo_favoritos", False)):
            alcance_ini = "Solo favoritos"
        else:
            alcance_ini = "General"
        st.session_state["ntfy_alcance_radio"] = alcance_ini

    tipos_senal_opciones = ["Ambas", "Solo COMPRA", "Solo VENTA"]
    if "ntfy_tipo_senal_radio" not in st.session_state:
        tipo_guardado = str(cfg.get("ntfy_tipo_senal", "Ambas")).strip()
        st.session_state["ntfy_tipo_senal_radio"] = (
            tipo_guardado if tipo_guardado in tipos_senal_opciones else "Ambas"
        )

    set_disponibles = set(todos_los_activos)
    reglas_previas = (
        dict(st.session_state["ntfy_reglas_tickers"])
        if isinstance(st.session_state.get("ntfy_reglas_tickers"), dict)
        else dict(cfg.get("ntfy_reglas_tickers", {}))
    )
    tickers_previos = [
        str(t).strip().upper()
        for t in st.session_state.get("ntfy_tickers_especificos", cfg.get("ntfy_tickers_especificos", []))
        if str(t).strip() and str(t).strip().upper() in set_disponibles
    ]

    for clave_sel, regla_esperada, clave_legado in [
        ("_ntfy_compra_sel", "Solo COMPRA", "ntfy_solo_compra_tickers"),
        ("_ntfy_venta_sel", "Solo VENTA", "ntfy_solo_venta_tickers"),
        ("_ntfy_ambas_sel", "Ambas", "ntfy_ambas_tickers"),
    ]:
        if clave_sel not in st.session_state:
            st.session_state[clave_sel] = [
                tk
                for tk in st.session_state.get(clave_legado, tickers_previos)
                if tk in set_disponibles and reglas_previas.get(tk, "Solo COMPRA" if regla_esperada == "Solo COMPRA" else "") == regla_esperada
            ]
        st.session_state[clave_sel] = [tk for tk in st.session_state[clave_sel] if tk in set_disponibles]

    st.session_state.setdefault("ntfy_aviso_duplicado", "")

    with st.sidebar.expander("🔔 Notificaciones", expanded=False):
        ntfy_activo = st.checkbox("Activar notificaciones", key="ntfy_activo")
        ntfy_alcance = st.radio("Enviar notificaciones a:", options=alcance_ntfy_opciones, key="ntfy_alcance_radio")
        ntfy_tipo_senal = str(st.session_state.get("ntfy_tipo_senal_radio", "Ambas"))
        ntfy_reglas_tickers: dict[str, str] = {}

        if ntfy_alcance == "Activos específicos":
            for label, state_key, widget_key, caja in [
                ("Solo COMPRA:", "_ntfy_compra_sel", "ui_ntfy_solo_compra", "compra"),
                ("Solo VENTA:", "_ntfy_venta_sel", "ui_ntfy_solo_venta", "venta"),
                ("Ambas:", "_ntfy_ambas_sel", "ui_ntfy_ambas", "ambas"),
            ]:
                st.multiselect(
                    label,
                    options=todos_los_activos,
                    default=list(st.session_state[state_key]),
                    key=widget_key,
                    on_change=_on_cambio_caja_ntfy,
                    args=(caja,),
                )

            aviso_actual = st.session_state.get("ntfy_aviso_duplicado", "")
            if aviso_actual:
                st.warning(aviso_actual)

            for tk in st.session_state["_ntfy_compra_sel"]:
                ntfy_reglas_tickers[tk] = "Solo COMPRA"
            for tk in st.session_state["_ntfy_venta_sel"]:
                ntfy_reglas_tickers[tk] = "Solo VENTA"
            for tk in st.session_state["_ntfy_ambas_sel"]:
                ntfy_reglas_tickers[tk] = "Ambas"

            st.session_state["ntfy_solo_compra_tickers"] = list(st.session_state["_ntfy_compra_sel"])
            st.session_state["ntfy_solo_venta_tickers"] = list(st.session_state["_ntfy_venta_sel"])
            st.session_state["ntfy_ambas_tickers"] = list(st.session_state["_ntfy_ambas_sel"])
            st.session_state["ntfy_tickers_especificos"] = list(ntfy_reglas_tickers.keys())
        else:
            st.session_state["ntfy_aviso_duplicado"] = ""
            ntfy_tipo_senal = st.radio(
                "Tipo de señal a notificar:",
                options=tipos_senal_opciones,
                key="ntfy_tipo_senal_radio",
            )

        st.session_state["ntfy_reglas_tickers"] = ntfy_reglas_tickers

    return {
        "ntfy_activo": bool(ntfy_activo),
        "ntfy_tema": str(ntfy_tema or "").strip(),
        "ntfy_alcance": str(ntfy_alcance),
        "ntfy_solo_favoritos": bool(ntfy_alcance == "Solo favoritos"),
        "ntfy_tipo_senal": str(ntfy_tipo_senal),
        "ntfy_tickers_especificos": list(st.session_state.get("ntfy_tickers_especificos", [])),
        "ntfy_reglas_tickers": dict(st.session_state.get("ntfy_reglas_tickers", {})),
    }


def render_seccion_alertas(todos_los_activos: list[str]) -> dict:
    st.session_state.setdefault("alertas_precio_activas", [])
    st.session_state.setdefault("alertas_precio_disparadas", [])
    st.session_state.setdefault("alerta_editando_id", None)
    st.session_state.setdefault("alerta_editando_estado", None)
    st.session_state.setdefault("alertas_pausadas_ids", [])
    st.session_state.setdefault("alerta_pausa_previa_edicion", None)
    st.session_state.setdefault("alerta_aviso_reactivacion", "")

    opciones_alerta = list(dict.fromkeys(todos_los_activos)) or ["SPY"]

    with st.sidebar.expander("🎯 Alertas", expanded=False):
        col_tk, col_op = st.columns([1.3, 1])
        alerta_tk = col_tk.selectbox("Ticker", options=opciones_alerta, key="alerta_nueva_ticker")
        alerta_cond = col_op.selectbox("Condición", options=[">=", "<="], key="alerta_nueva_cond")

        col_pr, col_btn = st.columns([1.4, 1], vertical_alignment="bottom")
        alerta_precio = col_pr.number_input(
            "Precio Obj. ($)",
            min_value=0.01,
            step=0.50,
            format="%.2f",
            key="alerta_nueva_precio",
        )
        if col_btn.button("➕ Crear", key="btn_crear_alerta_precio", use_container_width=True):
            tk_nuevo = str(alerta_tk).strip().upper()
            cond_nueva = str(alerta_cond).strip()
            precio_obj_nuevo = round(float(alerta_precio), 4)
            precio_act_nuevo = _obtener_ultimo_precio_alerta(tk_nuevo)

            if precio_act_nuevo is None or precio_act_nuevo <= 0:
                st.session_state["alerta_aviso_reactivacion"] = (
                    f"⚠️ No se pudo crear la alerta de {tk_nuevo}: no hay un precio actual "
                    "disponible para validar que la condición no esté activa."
                )
                st.rerun()

            if _condicion_se_cumple_actualmente(cond_nueva, precio_obj_nuevo, precio_act_nuevo):
                st.session_state["alerta_aviso_reactivacion"] = (
                    f"⚠️ No se creó {tk_nuevo} ({cond_nueva} ${precio_obj_nuevo:.2f}): "
                    f"el precio actual (${precio_act_nuevo:.2f}) ya cumple la condición."
                )
                st.rerun()

            st.session_state["alertas_precio_activas"].append(
                {
                    "id": f"alerta_{uuid.uuid4().hex[:8]}",
                    "ticker": tk_nuevo,
                    "condicion": cond_nueva,
                    "precio_objetivo": precio_obj_nuevo,
                    "creada_en": ahora_ny_str(),
                    "disparada_en": "",
                    "precio_disparo": None,
                }
            )
            st.session_state["alerta_editando_id"] = None
            st.session_state["alerta_editando_estado"] = None
            st.session_state["alerta_pausa_previa_edicion"] = None
            st.session_state["alerta_aviso_reactivacion"] = ""
            st.rerun()

        aviso_react = str(st.session_state.get("alerta_aviso_reactivacion", "")).strip()
        if aviso_react:
            st.warning(aviso_react)

        editando_id = st.session_state.get("alerta_editando_id")
        editando_estado = st.session_state.get("alerta_editando_estado")
        pausadas = set(st.session_state.get("alertas_pausadas_ids", []))

        def _limpiar_historial_alerta(aid_objetivo: str) -> None:
            hist = st.session_state.get("ntfy_historial_alertas_precio")
            if isinstance(hist, dict) and aid_objetivo in hist:
                hist.pop(aid_objetivo, None)
                st.session_state["ntfy_historial_alertas_precio"] = hist

        def _marcar_pausada(aid_objetivo: str, pausar: bool) -> None:
            actuales_pausadas = set(st.session_state.get("alertas_pausadas_ids", []))
            if pausar:
                actuales_pausadas.add(aid_objetivo)
            else:
                actuales_pausadas.discard(aid_objetivo)
            st.session_state["alertas_pausadas_ids"] = list(actuales_pausadas)

        def _limpiar_claves_edicion(aid_objetivo: str | None) -> None:
            if not aid_objetivo:
                return
            st.session_state.pop(f"edit_cond_act_{aid_objetivo}", None)
            st.session_state.pop(f"edit_precio_act_{aid_objetivo}", None)
            st.session_state.pop(f"edit_cond_disp_{aid_objetivo}", None)
            st.session_state.pop(f"edit_precio_disp_{aid_objetivo}", None)

        def _cerrar_edicion(aid_objetivo: str | None = None, limpiar_checkbox: bool = False) -> None:
            if limpiar_checkbox and aid_objetivo:
                st.session_state.pop(f"edit_mantener_act_{aid_objetivo}", None)
            _limpiar_claves_edicion(aid_objetivo)
            st.session_state["alerta_editando_id"] = None
            st.session_state["alerta_editando_estado"] = None
            st.session_state["alerta_pausa_previa_edicion"] = None

        activas = list(st.session_state.get("alertas_precio_activas", []))
        st.markdown("**Activas**")
        if not activas:
            st.caption("Sin alertas activas.")
        else:
            for idx, a in enumerate(activas):
                aid = a["id"]
                c_txt, c_edit, c_del = st.columns([3.2, 0.9, 0.9])
                etiqueta_pausa = " *(pausada)*" if aid in pausadas else ""
                c_txt.markdown(
                    f"`{a['ticker']}` **{a['condicion']} ${float(a['precio_objetivo']):.2f}**{etiqueta_pausa}"
                )
                if c_edit.button("✏️", key=f"edit_act_{aid}_{idx}", help="Editar alerta activa"):
                    st.session_state["alerta_aviso_reactivacion"] = ""
                    if editando_id == aid and editando_estado == "activa":
                        prev_pausa = bool(st.session_state.get("alerta_pausa_previa_edicion", False))
                        _marcar_pausada(aid, prev_pausa)
                        _cerrar_edicion(aid, limpiar_checkbox=True)
                    else:
                        if editando_id and editando_id != aid:
                            prev_otro = bool(st.session_state.get("alerta_pausa_previa_edicion", False))
                            _marcar_pausada(editando_id, prev_otro)
                            st.session_state.pop(f"edit_mantener_act_{editando_id}", None)
                            _limpiar_claves_edicion(editando_id)
                        estaba_pausada = aid in pausadas
                        st.session_state["alerta_pausa_previa_edicion"] = estaba_pausada
                        st.session_state[f"edit_mantener_act_{aid}"] = estaba_pausada
                        _marcar_pausada(aid, True)
                        st.session_state["alerta_editando_id"] = aid
                        st.session_state["alerta_editando_estado"] = "activa"
                        st.session_state[f"edit_cond_act_{aid}"] = a["condicion"]
                        st.session_state[f"edit_precio_act_{aid}"] = float(a["precio_objetivo"])
                    st.rerun()
                if c_del.button("🗑️", key=f"del_act_{aid}_{idx}", help="Borrar alerta"):
                    st.session_state["alertas_precio_activas"] = [x for x in activas if x["id"] != aid]
                    _marcar_pausada(aid, False)
                    _limpiar_historial_alerta(aid)
                    if st.session_state.get("alerta_editando_id") == aid:
                        _cerrar_edicion(aid, limpiar_checkbox=True)
                    st.rerun()

                if (
                    st.session_state.get("alerta_editando_id") == aid
                    and st.session_state.get("alerta_editando_estado") == "activa"
                ):
                    with st.container(border=True):
                        ec1, ec2 = st.columns([1, 1.4])
                        nueva_c = ec1.selectbox(
                            "Cond.",
                            options=[">=", "<="],
                            index=0 if a["condicion"] == ">=" else 1,
                            key=f"edit_cond_act_{aid}",
                        )
                        nuevo_p = ec2.number_input(
                            "Precio ($)",
                            min_value=0.01,
                            step=0.50,
                            format="%.2f",
                            key=f"edit_precio_act_{aid}",
                        )
                        mantener_activa = st.checkbox(
                            "Mantener en Activas sin disparar ahora",
                            key=f"edit_mantener_act_{aid}",
                        )
                        eb1, eb2 = st.columns(2)
                        if eb1.button("💾 Guardar", key=f"save_edit_act_{aid}", use_container_width=True):
                            tk_edit = str(a.get("ticker", "")).strip().upper()
                            precio_obj_edit = round(float(nuevo_p), 4)
                            precio_act_edit = _obtener_ultimo_precio_alerta(tk_edit)

                            if not mantener_activa:
                                if precio_act_edit is None or precio_act_edit <= 0:
                                    st.session_state["alerta_aviso_reactivacion"] = (
                                        f"⚠️ No se guardaron los cambios de {tk_edit}: no hay un precio actual "
                                        "disponible para validar la condición."
                                    )
                                    st.rerun()
                                if _condicion_se_cumple_actualmente(nueva_c, precio_obj_edit, precio_act_edit):
                                    st.session_state["alerta_aviso_reactivacion"] = (
                                        f"⚠️ No se guardó {tk_edit} ({nueva_c} ${precio_obj_edit:.2f}): "
                                        f"el precio actual (${precio_act_edit:.2f}) ya cumple la condición."
                                    )
                                    st.rerun()

                            actualizadas = []
                            for item in st.session_state.get("alertas_precio_activas", []):
                                if item["id"] == aid:
                                    actualizadas.append(
                                        {
                                            **item,
                                            "condicion": nueva_c,
                                            "precio_objetivo": precio_obj_edit,
                                        }
                                    )
                                else:
                                    actualizadas.append(item)
                            st.session_state["alertas_precio_activas"] = actualizadas
                            st.session_state["alerta_aviso_reactivacion"] = ""
                            _marcar_pausada(aid, bool(mantener_activa))
                            _limpiar_historial_alerta(aid)
                            _cerrar_edicion(aid, limpiar_checkbox=not bool(mantener_activa))
                            st.rerun()
                        if eb2.button("Cancelar", key=f"cancel_edit_act_{aid}", use_container_width=True):
                            prev_pausa = bool(st.session_state.get("alerta_pausa_previa_edicion", False))
                            _marcar_pausada(aid, prev_pausa)
                            _cerrar_edicion(aid, limpiar_checkbox=True)
                            st.rerun()

        disparadas = list(st.session_state.get("alertas_precio_disparadas", []))
        st.markdown("**Disparadas**")
        if not disparadas:
            st.caption("Sin alertas disparadas.")
        else:
            for idx, d in enumerate(disparadas):
                did = d["id"]
                c_txt, c_edit, c_react, c_del = st.columns([2.6, 0.8, 0.8, 0.8])
                hora_disp = f" · {d['disparada_en']}" if d.get("disparada_en") else ""
                c_txt.markdown(
                    f"~~`{d['ticker']}` {d['condicion']} ${float(d['precio_objetivo']):.2f}~~{hora_disp}"
                )
                if c_edit.button("✏️", key=f"edit_disp_{did}_{idx}", help="Editar alerta disparada"):
                    st.session_state["alerta_aviso_reactivacion"] = ""
                    if editando_id == did and editando_estado == "disparada":
                        _cerrar_edicion(did, limpiar_checkbox=True)
                    else:
                        if editando_id and editando_id != did:
                            _limpiar_claves_edicion(editando_id)
                        st.session_state["alerta_editando_id"] = did
                        st.session_state["alerta_editando_estado"] = "disparada"
                        st.session_state[f"edit_cond_disp_{did}"] = d["condicion"]
                        st.session_state[f"edit_precio_disp_{did}"] = float(d["precio_objetivo"])
                    st.rerun()
                if c_react.button("↺", key=f"react_disp_{did}_{idx}", help="Validar y reactivar alerta (1x)"):
                    tk_d = str(d.get("ticker", "")).strip().upper()
                    cond_d = str(d.get("condicion", ">=")).strip()
                    precio_obj_d = float(d.get("precio_objetivo", 0.0))
                    precio_act_d = _obtener_ultimo_precio_alerta(tk_d)

                    if precio_act_d is None or precio_act_d <= 0:
                        st.session_state["alerta_aviso_reactivacion"] = (
                            f"⚠️ No se pudo validar el precio actual de {tk_d}. "
                            "Espera a que carguen los datos y vuelve a intentar."
                        )
                        st.rerun()

                    if _condicion_se_cumple_actualmente(cond_d, precio_obj_d, precio_act_d):
                        st.session_state["alerta_aviso_reactivacion"] = (
                            f"⚠️ No se reactivó {tk_d} ({cond_d} ${precio_obj_d:.2f}): "
                            f"el precio actual (${precio_act_d:.2f}) sigue cumpliendo la condición."
                        )
                        st.rerun()

                    st.session_state["alerta_aviso_reactivacion"] = ""
                    st.session_state["alertas_precio_disparadas"] = [x for x in disparadas if x["id"] != did]
                    st.session_state["alertas_precio_activas"].append(
                        {**d, "disparada_en": "", "precio_disparo": None}
                    )
                    _marcar_pausada(did, False)
                    _limpiar_historial_alerta(did)
                    if st.session_state.get("alerta_editando_id") == did:
                        _cerrar_edicion(did, limpiar_checkbox=True)
                    st.rerun()
                if c_del.button("🗑️", key=f"del_disp_{did}_{idx}", help="Borrar alerta"):
                    st.session_state["alertas_precio_disparadas"] = [x for x in disparadas if x["id"] != did]
                    _marcar_pausada(did, False)
                    _limpiar_historial_alerta(did)
                    if st.session_state.get("alerta_editando_id") == did:
                        _cerrar_edicion(did, limpiar_checkbox=True)
                    st.rerun()

                if (
                    st.session_state.get("alerta_editando_id") == did
                    and st.session_state.get("alerta_editando_estado") == "disparada"
                ):
                    with st.container(border=True):
                        ec1, ec2 = st.columns([1, 1.4])
                        nueva_c = ec1.selectbox(
                            "Cond.",
                            options=[">=", "<="],
                            index=0 if d["condicion"] == ">=" else 1,
                            key=f"edit_cond_disp_{did}",
                        )
                        nuevo_p = ec2.number_input(
                            "Precio ($)",
                            min_value=0.01,
                            step=0.50,
                            format="%.2f",
                            key=f"edit_precio_disp_{did}",
                        )
                        eb1, eb2 = st.columns(2)
                        if eb1.button("💾 Guardar", key=f"save_edit_disp_{did}", use_container_width=True):
                            tk_edit_d = str(d.get("ticker", "")).strip().upper()
                            precio_obj_edit_d = round(float(nuevo_p), 4)
                            precio_act_edit_d = _obtener_ultimo_precio_alerta(tk_edit_d)

                            if precio_act_edit_d is None or precio_act_edit_d <= 0:
                                st.session_state["alerta_aviso_reactivacion"] = (
                                    f"⚠️ No se guardaron los cambios de {tk_edit_d}: no hay un precio actual "
                                    "disponible para validar la condición."
                                )
                                st.rerun()

                            if _condicion_se_cumple_actualmente(nueva_c, precio_obj_edit_d, precio_act_edit_d):
                                st.session_state["alerta_aviso_reactivacion"] = (
                                    f"⚠️ No se guardó {tk_edit_d} ({nueva_c} ${precio_obj_edit_d:.2f}): "
                                    f"el precio actual (${precio_act_edit_d:.2f}) ya cumple la condición."
                                )
                                st.rerun()

                            actualizadas_disp = []
                            for item in st.session_state.get("alertas_precio_disparadas", []):
                                if item["id"] == did:
                                    actualizadas_disp.append(
                                        {
                                            **item,
                                            "condicion": nueva_c,
                                            "precio_objetivo": precio_obj_edit_d,
                                        }
                                    )
                                else:
                                    actualizadas_disp.append(item)
                            st.session_state["alertas_precio_disparadas"] = actualizadas_disp
                            st.session_state["alerta_aviso_reactivacion"] = ""
                            _limpiar_historial_alerta(did)
                            _cerrar_edicion(did, limpiar_checkbox=True)
                            st.rerun()
                        if eb2.button("Cancelar", key=f"cancel_edit_disp_{did}", use_container_width=True):
                            _cerrar_edicion(did, limpiar_checkbox=True)
                            st.rerun()

    return {
        "alertas_precio_activas": list(st.session_state.get("alertas_precio_activas", [])),
        "alertas_precio_disparadas": list(st.session_state.get("alertas_precio_disparadas", [])),
    }