import pandas as pd
import streamlit as st
from ui.state_manager import IntradayStateManager


class IntradaySidebarView:
    """Barra lateral con selector global de marco temporal, watchlist y parámetros de riesgo."""

    MARCOS_INTRADIA = ["5m", "15m", "1h"]
    MARCOS_SWING = ["4h", "1D", "1W"]
    OPCIONES_MARCO = MARCOS_INTRADIA + MARCOS_SWING

    ESCENAS_MACRO = {
        "Día normal": ("NORMAL", "NEUTRAL", False),
        "Mercado alcista (a favor de compras)": ("RIESGO_ON", "ALCISTA", False),
        "Mercado defensivo / cautela": ("RIESGO_OFF", "BAJISTA", False),
        "Pausa por noticia / dato": ("EVENTO_PROXIMO", "NEUTRAL", True),
        "Personalizado": (None, None, None),
    }

    @classmethod
    def _estilo_activo(cls, marco: str) -> str:
        return "Swing Trading" if marco in cls.MARCOS_SWING else "Day Trading"

    @classmethod
    def _escena_desde_cfg(cls, cfg: dict) -> str:
        escena_guardada = str(cfg.get("escena_macro", "")).strip()
        if escena_guardada in cls.ESCENAS_MACRO:
            return escena_guardada

        modo = str(cfg.get("modo_macro", "NORMAL")).upper()
        sesgo = str(cfg.get("sesgo_macro", "NEUTRAL")).upper()
        bloqueo = bool(cfg.get("bloquear_evento_macro", False))

        if modo == "NORMAL" and sesgo == "NEUTRAL" and not bloqueo:
            return "Día normal"
        if modo == "RIESGO_ON" and sesgo == "ALCISTA" and not bloqueo:
            return "Mercado alcista (a favor de compras)"
        if modo == "RIESGO_OFF" and sesgo == "BAJISTA" and not bloqueo:
            return "Mercado defensivo / cautela"
        if modo == "EVENTO_PROXIMO" and bloqueo:
            return "Pausa por noticia / dato"
        return "Personalizado"

    @staticmethod
    def _limpiar_texto_celda(series: pd.Series, default_val: str) -> pd.Series:
        return (
            series.fillna(default_val)
            .astype(str)
            .str.strip()
            .replace(
                {
                    "": default_val,
                    "None": default_val,
                    "NONE": default_val,
                    "nan": default_val,
                    "NaN": default_val,
                }
            )
        )

    @classmethod
    def _normalizar_df_eventos(cls, raw_eventos) -> pd.DataFrame:
        cols = ["hora_ny", "evento", "impacto", "activos", "todo_el_dia", "activo"]
        if isinstance(raw_eventos, pd.DataFrame):
            df = raw_eventos.copy()
        elif isinstance(raw_eventos, list):
            df = pd.DataFrame(raw_eventos)
        else:
            df = pd.DataFrame()

        if df.empty:
            return pd.DataFrame(
                [
                    {
                        "hora_ny": "08:30",
                        "evento": "Dato Macro",
                        "impacto": "ALTO",
                        "activos": "TODOS",
                        "todo_el_dia": False,
                        "activo": False,
                    }
                ],
                columns=cols,
            )

        if "activos" not in df.columns:
            if "mercado" in df.columns:
                df["activos"] = df["mercado"].apply(
                    lambda v: "TODOS"
                    if str(v).strip().upper() in ("", "NONE", "NAN", "ALL", "USD", "SPY", "QQQ", "EQUITIES", "MACRO")
                    else str(v).strip().upper()
                )
            else:
                df["activos"] = "TODOS"

        for col, default_val in [
            ("hora_ny", "08:30"),
            ("evento", "Evento Macro"),
            ("impacto", "ALTO"),
            ("activos", "TODOS"),
            ("todo_el_dia", False),
            ("activo", False),
        ]:
            if col not in df.columns:
                df[col] = default_val

        hora_raw = cls._limpiar_texto_celda(df["hora_ny"], "")
        evento_raw = cls._limpiar_texto_celda(df["evento"], "")
        activos_raw = cls._limpiar_texto_celda(df["activos"], "")
        es_fila_vacia = (hora_raw == "") & (evento_raw == "") & (activos_raw == "")
        df = df[~es_fila_vacia].copy()

        if df.empty:
            return pd.DataFrame(
                [
                    {
                        "hora_ny": "08:30",
                        "evento": "Dato Macro",
                        "impacto": "ALTO",
                        "activos": "TODOS",
                        "todo_el_dia": False,
                        "activo": False,
                    }
                ],
                columns=cols,
            )

        df["hora_ny"] = cls._limpiar_texto_celda(df["hora_ny"], "08:30")
        df["evento"] = cls._limpiar_texto_celda(df["evento"], "Evento Macro")
        df["impacto"] = (
            cls._limpiar_texto_celda(df["impacto"], "ALTO")
            .str.upper()
            .where(lambda s: s.isin(["ALTO", "MEDIO", "BAJO"]), "ALTO")
        )
        df["activos"] = cls._limpiar_texto_celda(df["activos"], "TODOS").str.upper()
        df["todo_el_dia"] = df["todo_el_dia"].fillna(False).astype(bool)
        df["activo"] = df["activo"].fillna(False).astype(bool)
        return df[cols].reset_index(drop=True)

    @staticmethod
    def _restablecer_estado_macro_normal() -> None:
        cfg = st.session_state.setdefault("cfg_inicial", {})
        valores = {
            "escena_macro": "Día normal",
            "modo_macro": "NORMAL",
            "sesgo_macro": "NEUTRAL",
            "pausa_inmediata_noticia": False,
            "bloquear_evento_macro": False,
        }
        cfg.update(valores)
        st.session_state["cfg_inicial"] = cfg

        st.session_state["macro_escena_select"] = "Día normal"
        st.session_state["macro_modo_select"] = "NORMAL"
        st.session_state["macro_sesgo_select"] = "NEUTRAL"
        st.session_state["macro_pausa_chk"] = False
        st.session_state["macro_bloqueo_chk"] = False

    @staticmethod
    def _on_cambio_caja_ntfy(caja_modificada: str) -> None:
        """Valida exclusividad mutua en callbacks (antes de instanciar widgets)."""
        prev_compra = list(st.session_state.get("_ntfy_compra_sel", []))
        prev_venta = list(st.session_state.get("_ntfy_venta_sel", []))
        prev_ambas = list(st.session_state.get("_ntfy_ambas_sel", []))

        cur_compra = list(st.session_state.get("ui_ntfy_solo_compra", prev_compra))
        cur_venta = list(st.session_state.get("ui_ntfy_solo_venta", prev_venta))
        cur_ambas = list(st.session_state.get("ui_ntfy_ambas", prev_ambas))

        bloqueados: list[str] = []

        if caja_modificada == "compra":
            nuevos = [tk for tk in cur_compra if tk not in set(prev_compra)]
            for tk in nuevos:
                if tk in cur_venta or tk in cur_ambas:
                    bloqueados.append(tk)
            cur_compra = [
                tk for tk in cur_compra
                if not (tk in nuevos and (tk in prev_venta or tk in prev_ambas))
            ]
        elif caja_modificada == "venta":
            nuevos = [tk for tk in cur_venta if tk not in set(prev_venta)]
            for tk in nuevos:
                if tk in cur_compra or tk in cur_ambas:
                    bloqueados.append(tk)
            cur_venta = [
                tk for tk in cur_venta
                if not (tk in nuevos and (tk in prev_compra or tk in prev_ambas))
            ]
        elif caja_modificada == "ambas":
            nuevos = [tk for tk in cur_ambas if tk not in set(prev_ambas)]
            for tk in nuevos:
                if tk in cur_compra or tk in cur_venta:
                    bloqueados.append(tk)
            cur_ambas = [
                tk for tk in cur_ambas
                if not (tk in nuevos and (tk in prev_compra or tk in prev_venta))
            ]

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

    def render(self) -> dict:
        cfg = st.session_state["cfg_inicial"]
        st.sidebar.header("⚙️ Configuración")

        idx_marco = self.OPCIONES_MARCO.index(cfg["marco"]) if cfg["marco"] in self.OPCIONES_MARCO else 0
        marco_global = st.sidebar.radio(
            "⏱️ Marco Temporal Global:",
            options=self.OPCIONES_MARCO,
            index=idx_marco,
            horizontal=True,
            help="Recomendados para Day Trading: 5m, 15m, 1h. Recomendados para Swing Trading: 4h, 1D, 1W.",
        )

        estilo_actual = self._estilo_activo(marco_global)

        auto_refresh = st.sidebar.toggle(
            "🔁 Actualizar automaticamente",
            value=bool(cfg["auto_refresh"]),
            help="Descarga velas frescas automáticamente cada 5 minutos.",
        )

        horario_extendido = st.sidebar.toggle(
            "🌙 Incluir Horario Extendido (Pre / After)",
            value=bool(cfg.get("horario_extendido", False)),
            help="Activa datos de pre-mercado y after-hours (04:00–20:00 NY) en lugar de solo sesión regular (09:30–15:59 NY).",
        )

        opciones_periodo = ["5d", "10d", "1mo", "60d"]
        idx_periodo = opciones_periodo.index(cfg["periodo"]) if cfg["periodo"] in opciones_periodo else 1
        periodo = st.sidebar.selectbox(
            "Historial Intradía (5m)",
            options=opciones_periodo,
            index=idx_periodo,
        )

        st.sidebar.divider()

        st.sidebar.text_input(
            "Agregar Tickers (presiona Enter):",
            placeholder="Ej: COIN, PLTR, SMCI",
            key="input_nuevo_ticker",
            on_change=IntradayStateManager.procesar_enter_ticker,
        )

        pills_key = f"tickers_pills_{st.session_state.get('pills_version', 0)}"
        tickers_sel = list(
            st.sidebar.pills(
                "Activos en Radar (clic en etiqueta para borrar):",
                options=st.session_state["opciones_tickers"],
                default=st.session_state["tickers_intradia"],
                selection_mode="multi",
                key=pills_key,
                on_change=IntradayStateManager.sincronizar_borrado_etiquetas,
            )
        )

        st.sidebar.divider()
        with st.sidebar.expander("👁️ Vistas", expanded=False):
            vista_ticker = st.checkbox("Ticker", key="vista_col_ticker")
            vista_contexto = st.checkbox("Contexto", key="vista_col_contexto")
            vista_mtf = st.checkbox("MTF", key="vista_col_mtf")
            vista_gestion_riesgo = st.checkbox("Gestión de riesgo", key="vista_col_gestion_riesgo")
            vista_volumen = st.checkbox("Volumen", key="vista_col_volumen")
            vista_veredicto = st.checkbox("Veredicto", key="vista_col_veredicto")
            vista_metricas = st.checkbox("Métricas", key="vista_col_metricas")
            ocultar_cuadro_ejecucion = st.checkbox(
                "Ocultar Cuadro Detallado de Ejecución y Sizing",
                key="vista_ocultar_cuadro_ejecucion",
            )
            ocultar_favoritos = st.checkbox(
                "Ocultar Sección de Favoritos",
                key="vista_ocultar_favoritos",
            )

            vistas_sel = {
                "ticker": vista_ticker,
                "contexto": vista_contexto,
                "mtf": vista_mtf,
                "gestion_riesgo": vista_gestion_riesgo,
                "volumen": vista_volumen,
                "veredicto": vista_veredicto,
                "metricas": vista_metricas,
                "ocultar_cuadro_ejecucion": ocultar_cuadro_ejecucion,
                "ocultar_favoritos": ocultar_favoritos,
            }
            cols_activas = [
                k
                for k, v in vistas_sel.items()
                if k not in ("ocultar_cuadro_ejecucion", "ocultar_favoritos") and v
            ]
            if not cols_activas:
                st.caption("Todavía no se han añadido vistas")

        with st.sidebar.expander("💰 Gestión de Riesgo (Sizing ATR)", expanded=False):
            capital = st.number_input(
                "Capital de Cuenta ($)",
                min_value=1000.0,
                max_value=5000000.0,
                value=float(cfg["capital"]),
                step=1000.0,
            )

            riesgo_pct = (
                st.slider(
                    "Riesgo Máximo por Trade (%)",
                    min_value=0.1,
                    max_value=3.0,
                    value=float(cfg["riesgo_pct"]),
                    step=0.1,
                )
                / 100.0
            )

            ratio_rr = st.slider(
                "Ratio Beneficio / Riesgo (Take Profit)",
                min_value=1.0,
                max_value=5.0,
                value=float(cfg["ratio_rr"]),
                step=0.25,
            )

        with st.sidebar.expander("🌐 Contexto Macro y Eventos", expanded=False):
            opciones_escena = list(self.ESCENAS_MACRO.keys())
            if "macro_escena_select" not in st.session_state:
                escena_def = self._escena_desde_cfg(cfg)
                st.session_state["macro_escena_select"] = (
                    escena_def if escena_def in opciones_escena else "Día normal"
                )

            escena_macro = st.selectbox(
                "Escena del Día",
                options=opciones_escena,
                key="macro_escena_select",
                help="Elige un entorno rápido o 'Personalizado' para ajustar modo, sesgo y multiplicador a mano.",
            )

            modo_preset, sesgo_preset, bloqueo_preset = self.ESCENAS_MACRO[escena_macro]
            es_personalizado = escena_macro == "Personalizado"

            if es_personalizado:
                opciones_modo_macro = ["NORMAL", "EVENTO_PROXIMO", "RIESGO_ON", "RIESGO_OFF"]
                if "macro_modo_select" not in st.session_state:
                    modo_cfg = str(cfg.get("modo_macro", "NORMAL")).upper()
                    st.session_state["macro_modo_select"] = (
                        modo_cfg if modo_cfg in opciones_modo_macro else "NORMAL"
                    )
                modo_macro = st.selectbox(
                    "Modo Macro",
                    options=opciones_modo_macro,
                    key="macro_modo_select",
                )

                opciones_sesgo_macro = ["NEUTRAL", "ALCISTA", "BAJISTA"]
                if "macro_sesgo_select" not in st.session_state:
                    sesgo_cfg = str(cfg.get("sesgo_macro", "NEUTRAL")).upper()
                    st.session_state["macro_sesgo_select"] = (
                        sesgo_cfg if sesgo_cfg in opciones_sesgo_macro else "NEUTRAL"
                    )
                sesgo_macro = st.selectbox(
                    "Sesgo Macro",
                    options=opciones_sesgo_macro,
                    key="macro_sesgo_select",
                )
            else:
                modo_macro = modo_preset
                sesgo_macro = sesgo_preset
                st.session_state["macro_modo_select"] = modo_macro
                st.session_state["macro_sesgo_select"] = sesgo_macro

            if "macro_pausa_chk" not in st.session_state:
                st.session_state["macro_pausa_chk"] = bool(cfg.get("pausa_inmediata_noticia", False))

            pausa_inmediata_noticia = st.checkbox(
                "Pausar entradas ahora mismo (por noticia)",
                key="macro_pausa_chk",
                help="Frena señales de COMPRA/VENTA al instante sin tener que crear una fila en la tabla.",
            )

            alcance_pausa_opciones = ["Todos los activos", "Tickers específicos"]
            alcance_cfg = str(cfg.get("alcance_pausa_noticia", "Todos los activos"))
            idx_alcance = alcance_pausa_opciones.index(alcance_cfg) if alcance_cfg in alcance_pausa_opciones else 0

            if pausa_inmediata_noticia:
                alcance_pausa_noticia = st.radio(
                    "Aplicar pausa a:",
                    options=alcance_pausa_opciones,
                    index=idx_alcance,
                    horizontal=True,
                )
                if alcance_pausa_noticia == "Tickers específicos":
                    tickers_pausa_noticia = st.text_input(
                        "Tickers afectados por noticia",
                        value=str(cfg.get("tickers_pausa_noticia", "")),
                        placeholder="Ej: NVDA, AMD, SMCI",
                    )
                else:
                    tickers_pausa_noticia = "TODOS"
            else:
                alcance_pausa_noticia = alcance_cfg
                tickers_pausa_noticia = str(cfg.get("tickers_pausa_noticia", ""))

            if "macro_bloqueo_chk" not in st.session_state:
                st.session_state["macro_bloqueo_chk"] = bool(
                    bloqueo_preset if not es_personalizado else cfg.get("bloquear_evento_macro", False)
                )
            elif not es_personalizado:
                st.session_state["macro_bloqueo_chk"] = bool(bloqueo_preset)

            bloquear_evento_macro = st.checkbox(
                "Bloquear entradas en ventana de evento",
                key="macro_bloqueo_chk",
                disabled=not es_personalizado and escena_macro != "Pausa por noticia / dato",
                help="Si está activo, convierte COMPRA/VENTA en ESPERAR (EVENTO MACRO) dentro de la ventana del evento.",
            )

            ajustar_mult_manual = es_personalizado or (modo_macro == "EVENTO_PROXIMO")
            mult_evento_macro = st.slider(
                "Multiplicador Evento / Restricción",
                min_value=0.25,
                max_value=1.20,
                value=float(cfg.get("mult_evento_macro", 0.65)),
                step=0.05,
                disabled=not ajustar_mult_manual,
                help="Factor aplicado en ventana de evento o evento próximo (< 1.00 reduce el score).",
            )

            ventana_macro_min = st.number_input(
                "Ventana Crítica Evento (± min)",
                min_value=5,
                max_value=60,
                value=int(cfg.get("ventana_macro_min", 15)),
                step=5,
                help="Minutos antes y después de hora_ny para filas sin 'Todo el día' marcadas como Activa.",
            )

            df_eventos_base = self._normalizar_df_eventos(cfg.get("eventos_macro", []))
            st.caption(
                "💡 **¿Cómo funciona la tabla?** Solo actúan las filas con **Activa** marcada. "
                "Si **Todo el día** está marcado, aplica durante toda la sesión a los tickers indicados; "
                "si no, actúa dentro de **Ventana Crítica Evento (± min)** alrededor de **Hora NY**."
            )
            st.caption("Usa `TODOS` en **Activos** o escribe tickers separados por coma (ej. `NVDA, AMD`).")

            eventos_editados = st.data_editor(
                df_eventos_base,
                num_rows="dynamic",
                hide_index=True,
                width="stretch",
                column_config={
                    "hora_ny": st.column_config.TextColumn(
                        "Hora NY",
                        help="Hora de referencia en horario de Nueva York (HH:MM, ej. 08:30).",
                        width="small",
                    ),
                    "evento": st.column_config.TextColumn(
                        "Evento",
                        help="Nombre o etiqueta de referencia del evento o noticia.",
                        width="medium",
                    ),
                    "impacto": st.column_config.SelectboxColumn(
                        "Impacto",
                        help="ALTO aplica ajuste completo; MEDIO modera ventana y ajuste; BAJO aplica un ajuste suave.",
                        options=["ALTO", "MEDIO", "BAJO"],
                        required=True,
                        width="small",
                    ),
                    "activos": st.column_config.TextColumn(
                        "Activos",
                        help="Escribe TODOS para todo el radar o tickers separados por coma (ej. NVDA, TSLA).",
                        width="medium",
                    ),
                    "todo_el_dia": st.column_config.CheckboxColumn(
                        "Todo el día",
                        help="Si está activo, el evento aplica toda la sesión para los activos indicados sin depender de la ventana horaria.",
                        default=False,
                        width="small",
                    ),
                    "activo": st.column_config.CheckboxColumn(
                        "Activa",
                        help="Marca esta casilla para que la fila entre en evaluación; si está desmarcada, se ignora.",
                        default=False,
                        width="small",
                    ),
                },
                key="editor_eventos_macro",
            )

            if isinstance(eventos_editados, pd.DataFrame) and not eventos_editados.empty:
                activas_mask = eventos_editados.get(
                    "activo", pd.Series(False, index=eventos_editados.index)
                ).fillna(False).astype(bool)
                todo_dia_mask = eventos_editados.get(
                    "todo_el_dia", pd.Series(False, index=eventos_editados.index)
                ).fillna(False).astype(bool)
                filas_activas = int(activas_mask.sum())
                filas_todo_dia = int((activas_mask & todo_dia_mask).sum())
            else:
                filas_activas = 0
                filas_todo_dia = 0

            st.caption(
                f"📌 Activas: **{filas_activas}** (todo el día: **{filas_todo_dia}**). "
                "Guarda con **💾 Guardar Configuración** para conservar cambios."
            )

            if pausa_inmediata_noticia:
                destino = (
                    "todos los activos"
                    if alcance_pausa_noticia == "Todos los activos"
                    else (tickers_pausa_noticia.strip().upper() or "ningún ticker aún")
                )
                st.caption(f"🛑 Pausa activa sobre **{destino}** (multiplicador {mult_evento_macro:.2f}x).")
            elif escena_macro == "Día normal":
                st.caption("✅ Sin restricción macro global; solo aplican filas activas en la tabla.")
            elif escena_macro == "Mercado alcista (a favor de compras)":
                st.caption("📈 Favorece compras alineadas (1.10x) y modera señales opuestas (0.85x).")
            elif escena_macro == "Mercado defensivo / cautela":
                st.caption("🛡️ Enfoque defensivo: recorta señales contra sesgo (0.65x) y neutrales (0.80x).")
            elif escena_macro == "Pausa por noticia / dato":
                st.caption(f"⚠️ Modo cautela por noticia: factor {mult_evento_macro:.2f}x y bloqueo activo.")
            else:
                st.caption(
                    f"🎛️ Modo **{modo_macro}** · Sesgo **{sesgo_macro}** · Factor evento **{mult_evento_macro:.2f}x**."
                )

            st.button(
                "↩️ Restablecer Normal",
                width="stretch",
                help="Vuelve a 'Día normal' y desactiva pausa inmediata y bloqueo de evento.",
                on_click=self._restablecer_estado_macro_normal,
            )

        with st.sidebar.expander("🔧 Ajustes Avanzados", expanded=False):
            umbral_habilitado = st.checkbox(
                "Personalizar umbral de confluencia",
                key="chk_umbral_confluencia",
                help="Si está desactivado, se usa el umbral por defecto de 7.0.",
            )

            umbral_veredicto = st.slider(
                "Umbral confluencia para Señal (±)",
                min_value=2.0,
                max_value=9.5,
                step=0.1,
                key="slider_umbral_confluencia",
                disabled=not umbral_habilitado,
                help="Puntaje ponderado mínimo (escala -10.0 a +10.0) para emitir COMPRA o VENTA. Por defecto: 7.0.",
            )
            if not umbral_habilitado:
                umbral_veredicto = 7.0

            st.divider()

            filtros_combustible_activos = st.checkbox(
                "Activar filtros de combustible y ruptura",
                key="chk_filtros_combustible",
                help="Si está desactivado, no se bloquea por RVOL/ORB ni se exige RVOL mínimo en rupturas.",
            )

            rvol_min_senal = st.slider(
                "RVOL Mínimo para Señal",
                min_value=0.50,
                max_value=3.00,
                step=0.05,
                key="slider_rvol_senal",
                disabled=not filtros_combustible_activos,
                help="Volumen relativo mínimo para permitir COMPRA o VENTA.",
            )

            rvol_min_ruptura = st.slider(
                "RVOL Mínimo para Ruptura",
                min_value=0.80,
                max_value=4.00,
                step=0.05,
                key="slider_rvol_ruptura",
                disabled=not filtros_combustible_activos,
                help="Volumen relativo mínimo exigido para validar rupturas.",
            )

            rango_orb_min_pct = st.slider(
                "Rango ORB Mínimo (%)",
                min_value=0.05,
                max_value=1.50,
                step=0.05,
                key="slider_rango_orb",
                disabled=not filtros_combustible_activos,
                help="Amplitud mínima del rango de apertura (09:30–09:44 NY) en Day Trading.",
            )

            st.divider()

            ponderacion_personalizada_activa = st.checkbox(
                "Personalizar ponderación del Score",
                key="chk_ponderacion_score",
                help="Si está desactivado, usa la ponderación clásica: 0.50 Estrategias, 0.30 Indicadores y 0.20 Flujo.",
            )

            peso_estrategias = st.slider(
                "Peso Estrategias (Est_Neto)",
                min_value=0.0,
                max_value=1.0,
                step=0.05,
                key="slider_peso_est",
                disabled=not ponderacion_personalizada_activa,
            )

            peso_indicadores = st.slider(
                "Peso Indicadores (Ind_Neto)",
                min_value=0.0,
                max_value=1.0,
                step=0.05,
                key="slider_peso_ind",
                disabled=not ponderacion_personalizada_activa,
            )

            peso_flujo = st.slider(
                "Peso Flujo (CMF + Alpha)",
                min_value=0.0,
                max_value=1.0,
                step=0.05,
                key="slider_peso_flujo",
                disabled=not ponderacion_personalizada_activa,
            )

            if ponderacion_personalizada_activa:
                suma_pesos = peso_estrategias + peso_indicadores + peso_flujo
                if suma_pesos <= 0:
                    st.caption("⚠️ La suma es 0.00; se usarán 0.50 / 0.30 / 0.20.")
                elif abs(suma_pesos - 1.0) > 1e-6:
                    st.caption(f"ℹ️ Suma actual: {suma_pesos:.2f} (se normaliza automáticamente a 1.00).")

            st.divider()

            exigir_alineacion_mtf = st.checkbox(
                "Exigir Alineación MTF",
                key="chk_exigir_mtf",
                help="Bloquea señales que no cumplan el consenso en los marcos temporales elegidos.",
            )

            st.caption("Marcos para el consenso:")
            c_d1, c_d2, c_d3 = st.columns(3)
            m_5m = c_d1.checkbox("5m", key="mtf_chk_5m", disabled=not exigir_alineacion_mtf)
            m_15m = c_d2.checkbox("15m", key="mtf_chk_15m", disabled=not exigir_alineacion_mtf)
            m_1h = c_d3.checkbox("1h", key="mtf_chk_1h", disabled=not exigir_alineacion_mtf)

            c_s1, c_s2, c_s3 = st.columns(3)
            m_4h = c_s1.checkbox("4h", key="mtf_chk_4h", disabled=not exigir_alineacion_mtf)
            m_1d = c_s2.checkbox("1D", key="mtf_chk_1D", disabled=not exigir_alineacion_mtf)
            m_1w = c_s3.checkbox("1W", key="mtf_chk_1W", disabled=not exigir_alineacion_mtf)

            marcos_consenso_mtf = [
                m
                for m, chk in [
                    ("5m", m_5m),
                    ("15m", m_15m),
                    ("1h", m_1h),
                    ("4h", m_4h),
                    ("1D", m_1d),
                    ("1W", m_1w),
                ]
                if chk
            ]
            if not marcos_consenso_mtf:
                st.caption("ℹ️ Ningún marco seleccionado en consenso.")

            consenso_mtf_estricto = (
                st.radio(
                    "Regla de consenso:",
                    options=["100% alineados", "Mayoría (>50%)"],
                    index=0 if bool(cfg.get("consenso_mtf_estricto", True)) else 1,
                    horizontal=True,
                    disabled=not exigir_alineacion_mtf,
                )
                == "100% alineados"
            )
            cfg["marcos_consenso_mtf"] = list(marcos_consenso_mtf)
            cfg["consenso_mtf_estricto"] = consenso_mtf_estricto

            st.divider()

            if "busqueda_direccional_1d_cb" not in st.session_state:
                st.session_state["busqueda_direccional_1d_cb"] = bool(cfg.get("busqueda_direccional_1d", False))

            busqueda_direccional_1d = st.checkbox(
                "Busqueda de...",
                key="busqueda_direccional_1d_cb",
                help=(
                    "Filtra operaciones según la tendencia en 1D. "
                    "En 'Solo compras', bloquea ventas si 1D es bajista o no tiene tendencia clara; "
                    "en 'Solo ventas', bloquea compras si 1D es alcista o no tiene tendencia clara."
                ),
            )

            modo_actual = cfg.get("modo_busqueda_1d", "Solo compras")
            if "modo_busqueda_1d_radio" not in st.session_state:
                st.session_state["modo_busqueda_1d_radio"] = (
                    modo_actual if modo_actual in ("Solo compras", "Solo ventas") else "Solo compras"
                )

            modo_busqueda_1d = st.radio(
                "Dirección permitida en 1D",
                options=["Solo compras", "Solo ventas"],
                disabled=not busqueda_direccional_1d,
                key="modo_busqueda_1d_radio",
            )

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

        todos_los_activos = list(
            dict.fromkeys(
                [str(t).strip().upper() for t in st.session_state.get("opciones_tickers", []) if str(t).strip()]
                + [str(t).strip().upper() for t in tickers_sel if str(t).strip()]
                + [str(t).strip().upper() for t in cfg.get("ntfy_tickers_especificos", []) if str(t).strip()]
                + [str(t).strip().upper() for t in cfg.get("ntfy_reglas_tickers", {}).keys() if str(t).strip()]
            )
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

        if "_ntfy_compra_sel" not in st.session_state:
            st.session_state["_ntfy_compra_sel"] = [
                tk for tk in st.session_state.get("ntfy_solo_compra_tickers", tickers_previos)
                if tk in set_disponibles and reglas_previas.get(tk, "Solo COMPRA") == "Solo COMPRA"
            ]
        if "_ntfy_venta_sel" not in st.session_state:
            st.session_state["_ntfy_venta_sel"] = [
                tk for tk in st.session_state.get("ntfy_solo_venta_tickers", tickers_previos)
                if tk in set_disponibles and reglas_previas.get(tk) == "Solo VENTA"
            ]
        if "_ntfy_ambas_sel" not in st.session_state:
            st.session_state["_ntfy_ambas_sel"] = [
                tk for tk in st.session_state.get("ntfy_ambas_tickers", tickers_previos)
                if tk in set_disponibles and reglas_previas.get(tk) == "Ambas"
            ]

        st.session_state["_ntfy_compra_sel"] = [
            tk for tk in st.session_state["_ntfy_compra_sel"] if tk in set_disponibles
        ]
        st.session_state["_ntfy_venta_sel"] = [
            tk for tk in st.session_state["_ntfy_venta_sel"] if tk in set_disponibles
        ]
        st.session_state["_ntfy_ambas_sel"] = [
            tk for tk in st.session_state["_ntfy_ambas_sel"] if tk in set_disponibles
        ]

        st.session_state.setdefault("ntfy_aviso_duplicado", "")

        with st.sidebar.expander("🔔 Notificaciones", expanded=False):
            ntfy_activo = st.checkbox(
                "Activar notificaciones (ntfy)",
                key="ntfy_activo",
                help="Envía alertas cuando una señal pase a COMPRA o VENTA según tus filtros.",
            )
            ntfy_alcance = st.radio(
                "Enviar notificaciones a:",
                options=alcance_ntfy_opciones,
                key="ntfy_alcance_radio",
            )

            ntfy_tipo_senal = str(st.session_state.get("ntfy_tipo_senal_radio", "Ambas"))
            ntfy_tickers_esp: list[str] = []
            ntfy_reglas_tickers: dict[str, str] = {}

            if ntfy_alcance == "Activos específicos":
                st.multiselect(
                    "Solo COMPRA:",
                    options=todos_los_activos,
                    default=list(st.session_state["_ntfy_compra_sel"]),
                    key="ui_ntfy_solo_compra",
                    on_change=self._on_cambio_caja_ntfy,
                    args=("compra",),
                )
                st.multiselect(
                    "Solo VENTA:",
                    options=todos_los_activos,
                    default=list(st.session_state["_ntfy_venta_sel"]),
                    key="ui_ntfy_solo_venta",
                    on_change=self._on_cambio_caja_ntfy,
                    args=("venta",),
                )
                st.multiselect(
                    "Ambas:",
                    options=todos_los_activos,
                    default=list(st.session_state["_ntfy_ambas_sel"]),
                    key="ui_ntfy_ambas",
                    on_change=self._on_cambio_caja_ntfy,
                    args=("ambas",),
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

                ntfy_tickers_esp = list(ntfy_reglas_tickers.keys())
                st.session_state["ntfy_solo_compra_tickers"] = list(st.session_state["_ntfy_compra_sel"])
                st.session_state["ntfy_solo_venta_tickers"] = list(st.session_state["_ntfy_venta_sel"])
                st.session_state["ntfy_ambas_tickers"] = list(st.session_state["_ntfy_ambas_sel"])
                st.session_state["ntfy_tickers_especificos"] = ntfy_tickers_esp
            else:
                st.session_state["ntfy_aviso_duplicado"] = ""
                ntfy_tipo_senal = st.radio(
                    "Tipo de señal a notificar:",
                    options=tipos_senal_opciones,
                    key="ntfy_tipo_senal_radio",
                )

            st.session_state["ntfy_reglas_tickers"] = ntfy_reglas_tickers

        st.sidebar.divider()
        forzar_recarga = st.sidebar.button("🔄 Actualizar Datos Ahora", type="primary", width="stretch")

        favoritos_actuales = list(st.session_state.get("favoritos_ejecucion", []))

        params = {
            "filtros_combustible_activos": filtros_combustible_activos,
            "marco": marco_global,
            "estilo_marco": estilo_actual,
            "busqueda_direccional_1d": bool(busqueda_direccional_1d),
            "modo_busqueda_1d": str(modo_busqueda_1d),
            "auto_refresh": auto_refresh,
            "horario_extendido": horario_extendido,
            "tickers": tickers_sel,
            "favoritos_ejecucion": favoritos_actuales,
            "vistas": vistas_sel,
            "capital": capital,
            "riesgo_pct": riesgo_pct,
            "ratio_rr": ratio_rr,
            "umbral_confluencia_habilitado": umbral_habilitado,
            "umbral_veredicto": umbral_veredicto,
            "escena_macro": escena_macro,
            "modo_macro": modo_macro,
            "sesgo_macro": sesgo_macro,
            "pausa_inmediata_noticia": pausa_inmediata_noticia,
            "alcance_pausa_noticia": alcance_pausa_noticia,
            "tickers_pausa_noticia": tickers_pausa_noticia,
            "mult_evento_macro": mult_evento_macro,
            "ventana_macro_min": ventana_macro_min,
            "bloquear_evento_macro": bloquear_evento_macro,
            "eventos_macro": eventos_editados,
            "rvol_min_senal": rvol_min_senal,
            "rvol_min_ruptura": rvol_min_ruptura,
            "rango_orb_min_pct": rango_orb_min_pct,
            "ponderacion_personalizada_activa": ponderacion_personalizada_activa,
            "peso_estrategias": peso_estrategias,
            "peso_indicadores": peso_indicadores,
            "peso_flujo": peso_flujo,
            "exigir_alineacion_mtf": exigir_alineacion_mtf,
            "marcos_consenso_mtf": marcos_consenso_mtf,
            "consenso_mtf_estricto": consenso_mtf_estricto,
            "ntfy_activo": bool(ntfy_activo),
            "ntfy_tema": str(ntfy_tema or "").strip(),
            "ntfy_alcance": str(ntfy_alcance),
            "ntfy_solo_favoritos": bool(ntfy_alcance == "Solo favoritos"),
            "ntfy_tipo_senal": str(ntfy_tipo_senal),
            "ntfy_tickers_especificos": list(st.session_state.get("ntfy_tickers_especificos", [])),
            "ntfy_reglas_tickers": dict(st.session_state.get("ntfy_reglas_tickers", {})),
            "periodo": periodo,
            "forzar_recarga": forzar_recarga,
        }
        if st.sidebar.button("💾 Guardar Configuración", width="stretch"):
            params_a_guardar = dict(params)
            params_a_guardar["favoritos_ejecucion"] = list(
                st.session_state.get("favoritos_ejecucion", [])
            )
            params_a_guardar["ntfy_tickers_especificos"] = list(
                st.session_state.get("ntfy_tickers_especificos", [])
            )
            params_a_guardar["ntfy_reglas_tickers"] = dict(
                st.session_state.get("ntfy_reglas_tickers", {})
            )
            IntradayStateManager.guardar_configuracion(params_a_guardar)
            st.session_state["cfg_inicial"] = dict(params_a_guardar)
            st.sidebar.success("✅ Configuración guardada")

        prev_ocultar_fav = st.session_state.get("_prev_vista_ocultar_favoritos", bool(ocultar_favoritos))
        if bool(ocultar_favoritos) != bool(prev_ocultar_fav):
            st.session_state["_prev_vista_ocultar_favoritos"] = bool(ocultar_favoritos)
            st.rerun(scope="app")
        st.session_state["_prev_vista_ocultar_favoritos"] = bool(ocultar_favoritos)

        return params