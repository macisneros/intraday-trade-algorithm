import re
import uuid
import numpy as np
import pandas as pd
import streamlit as st
from intraday_advisor import MultiTimeframeIntradayAdvisor
from replay_engine import (
    buscar_indice_instante,
    obtener_instantes_disponibles,
)
from signal_history import (
    ALCANCES_GRABACION_SENALES,
    DIRECCIONES_GRABACION_SENALES,
    SignalHistoryManager,
    normalizar_alcance_grabacion,
    normalizar_direccion_grabacion,
)
from ui import retro_background

_SIDEBAR_ALERTAS_REV = 4
from ui.sidebar_helpers import OPCIONES_MARCO, ahora_ny_str, expander_persistente
from ui.ticker_cache import precargar_campo_cache, render_boton_cargar_cache
from ui import alcances_avisos, movimientos_fuertes



@st.fragment(run_every=2)
def _render_progreso_retro_background() -> None:
    """Barra de avance de la grabación retrospectiva en segundo plano (se refresca sola)."""
    est = retro_background.estado_trabajo()
    if not isinstance(est, dict) or est.get("estado") not in ("preparando", "en_curso"):
        # Terminó: recargar la app completa para mostrar el resultado y el historial actualizado
        st.rerun(scope="app")
        return
    total = est.get("velas_total")
    hechas = int(est.get("velas_hechas", 0) or 0)
    nuevas = int(est.get("senales_nuevas", 0) or 0)
    ts_u = SignalHistoryManager._normalizar_ts_ny_seguro(est.get("ultimo_ts_iso"))
    etq_u = ts_u.strftime("%d/%m/%Y %H:%M NY") if ts_u is not None else ""
    donde = "en el motor 🛰️" if est.get("en_motor") else "en segundo plano"
    if isinstance(total, int) and total > 0:
        st.progress(
            min(1.0, hechas / total),
            text=(
                f"📼 Grabación retrospectiva {donde}: **{hechas}/{total}** velas · "
                f"**{nuevas}** señal(es) nueva(s) · va en {etq_u}"
            ),
        )
    else:
        st.info(f"📼 Preparando grabación retrospectiva {donde}…")
    if est.get("en_motor"):
        st.caption("Sigue grabando aunque cierres o recargues esta ventana.")
    st.button(
        "⏹️ Cancelar grabación retrospectiva",
        key="btn_cancelar_barrido_retro",
        use_container_width=True,
        on_click=retro_background.cancelar_trabajo,
        help="Detiene el resto de la grabación. Lo que ya se grabó se conserva.",
    )

def _leer_secret_seguro(clave: str, default: str = "") -> str:
    try:
        return str(st.secrets.get(clave, default))
    except Exception:
        return str(default)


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

    st.session_state["ui_ntfy_solo_compra"] = list(final_compra)
    st.session_state["ui_ntfy_solo_venta"] = list(final_venta)
    st.session_state["ui_ntfy_ambas"] = list(final_ambas)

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


def _render_alcance_aviso(
    aviso: str, todos_los_activos: list[str], deshabilitado: bool, activos_vivos: list[str] | None = None
) -> None:
    """Activos (y tipo de señal) propios de un aviso. La elección vive en `ntfy_<aviso>_*`, no en los widgets:
    así no se pierde al ocultarlos y lo que aplica un Chunckie manda."""
    ss = st.session_state

    def _tomar(campo: str) -> None:
        ss[f"ntfy_{aviso}_{campo}"] = ss.get(f"ui_{aviso}_{campo}")

    def _tomar_tickers() -> None:
        ss[f"ntfy_{aviso}_tickers"] = list(ss.get(f"ui_{aviso}_tickers") or [])

    ss[f"ui_{aviso}_alcance"] = ss[f"ntfy_{aviso}_alcance"]
    alcance = st.radio(
        "Enviar notificaciones a:",
        options=list(alcances_avisos.ALCANCES),
        key=f"ui_{aviso}_alcance",
        disabled=deshabilitado,
        on_change=_tomar,
        args=("alcance",),
    )
    if alcance == "Activos específicos":
        w_tickers = f"ui_{aviso}_tickers"
        ss[w_tickers] = [t for t in ss[f"ntfy_{aviso}_tickers"] if t in set(todos_los_activos)]
        precargar_campo_cache(
            w_tickers,
            opciones=todos_los_activos,
            callback_post=_tomar_tickers,
            disabled=deshabilitado,
        )
        col_tk, col_cache = st.columns([3.4, 0.75], vertical_alignment="bottom")
        col_tk.multiselect(
            "Activos:",
            options=todos_los_activos,
            key=w_tickers,
            disabled=deshabilitado,
            on_change=_tomar_tickers,
        )
        render_boton_cargar_cache(
            col_cache,
            key=f"btn_cache_load_ntfy_{aviso}",
            destino_widget_key=w_tickers,
            modo="multiselect",
            opciones=todos_los_activos,
            disabled=deshabilitado,
            callback_post=_tomar_tickers,
        )
        elegidos = ss[f"ntfy_{aviso}_tickers"]
        if not elegidos:
            st.caption("⚠️ Elige al menos un activo para recibir estos avisos.")
        elif activos_vivos is not None:
            fuera = [t for t in elegidos if t not in set(activos_vivos)]
            if fuera:
                st.caption(
                    f"⚠️ Sin datos en vivo: {', '.join(fuera)}. Agrégalos a 📡 Activos en Radar para recibir avisos."
                )
    if aviso in alcances_avisos.AVISOS_CON_TIPO:
        ss[f"ui_{aviso}_tipo"] = ss[f"ntfy_{aviso}_tipo"]
        st.radio(
            "Tipo de señal a notificar:",
            options=list(alcances_avisos.TIPOS),
            key=f"ui_{aviso}_tipo",
            disabled=deshabilitado,
            on_change=_tomar,
            args=("tipo",),
        )


_AYUDA_MARCOS_MOVIMIENTO = (
    "Cada marco mide el movimiento en su propio tiempo, con su porcentaje:\n\n"
    "- **5m** · contra el precio de hace 5 min. Golpes repentinos, como una noticia. El más rápido y el que más ruido da.\n"
    "- **15m** · contra hace 15 min. Movimientos bruscos que ya se sostienen. Buen punto de partida.\n"
    "- **1h** · contra hace 1 hora. Movimientos fuertes y graduales dentro del día.\n"
    "- **4h** · contra hace 4 horas. Tendencias de media sesión; avisa más tarde, con poco ruido.\n"
    "- **1D** · contra el cierre anterior. Subida o caída total del día, incluido el hueco de apertura.\n"
    "- **1W** · contra el último cierre de la semana pasada. Movimiento acumulado de la semana; el lunes es igual que 1D.\n\n"
    "Al abrir el mercado, 5m–4h se comparan con el cierre anterior hasta que pasa ese tiempo (en 4h, hasta las "
    "13:30 NY).\n\n"
    "Se miden en los marcos vigilados que tengan este aviso encendido, estés viendo el marco que estés. "
    "Todos usan el último precio de las velas de 5m y se revisan cada 5 minutos."
)


def _render_movimientos_fuertes(
    cfg: dict,
    todos_los_activos: list[str],
    activos_radar: list[str] | None,
    deshabilitado: bool,
    marco: str,
) -> dict:
    """Aviso ⚡ de subidas y caídas fuertes. La elección vive en `ntfy_mov_*` (no en los widgets): así no se
    pierde al ocultarlos y lo que aplica un Chunckie manda sobre el último valor que recuerda el navegador."""
    ss = st.session_state
    if "ntfy_mov_activo" not in ss:
        ss.update(movimientos_fuertes.normalizar_config(cfg))

    def _tomar(clave: str, widget: str) -> None:
        ss[clave] = ss.get(widget)

    def _tomar_pct(marco: str) -> None:
        # Un valor escrito a mano se ajusta al paso de 0.5% (mínimo 1%, sin tope), como al guardar.
        paso = movimientos_fuertes.PCT_PASO
        valor = round(float(ss[f"ui_mov_pct_{marco}"]) / paso) * paso
        valor = max(valor, movimientos_fuertes.PCT_MIN)
        ss["ntfy_mov_pct"] = {**ss["ntfy_mov_pct"], marco: float(valor)}

    def _tomar_tickers() -> None:
        ss["ntfy_mov_tickers"] = list(ss.get("ui_mov_tickers") or [])

    ss["ui_mov_activo"] = bool(ss["ntfy_mov_activo"])
    activo = st.checkbox(
        f"⚡ Alertar movimientos fuertes de precio en {marco}",
        key="ui_mov_activo",
        disabled=deshabilitado,
        on_change=_tomar,
        args=("ntfy_mov_activo", "ui_mov_activo"),
        help=(
            f"Avisa cuando una acción sube o cae al menos el porcentaje que elijas, medido en {marco}. Se mide en "
            "cada marco vigilado que tenga este aviso encendido, con su propio porcentaje, dirección y activos. "
            "Solo repite si el precio avanza otro tanto igual. Es informativo, no cambia veredictos ni cierra posiciones, "
            "y puede llegar con unos 5 minutos de retraso: no sustituye a un stop loss en tu bróker."
        ),
    )
    if activo:
        ss["ui_mov_direccion"] = ss["ntfy_mov_direccion"]
        st.radio(
            "Dirección:",
            options=list(movimientos_fuertes.DIRECCIONES_MOVIMIENTO),
            format_func=lambda d: {"Solo subidas": "Solo subidas 📈", "Solo caídas": "Solo caídas 📉"}.get(d, d),
            key="ui_mov_direccion",
            disabled=deshabilitado,
            on_change=_tomar,
            args=("ntfy_mov_direccion", "ui_mov_direccion"),
        )
        if marco in movimientos_fuertes.MARCOS_MOVIMIENTO:
            ss[f"ui_mov_pct_{marco}"] = float(ss["ntfy_mov_pct"][marco])
            st.number_input(
                f"Movimiento mínimo en {marco} (%):",
                min_value=movimientos_fuertes.PCT_MIN,
                step=movimientos_fuertes.PCT_PASO,
                format="%.1f",
                key=f"ui_mov_pct_{marco}",
                disabled=deshabilitado,
                on_change=_tomar_pct,
                args=(marco,),
                help=_AYUDA_MARCOS_MOVIMIENTO,
            )
        ss["ui_mov_alcance"] = ss["ntfy_mov_alcance"]
        alcance = st.radio(
            "Activos a monitorear:",
            options=list(movimientos_fuertes.ALCANCES_MOVIMIENTO),
            key="ui_mov_alcance",
            disabled=deshabilitado,
            on_change=_tomar,
            args=("ntfy_mov_alcance", "ui_mov_alcance"),
            help=f"Solo para este aviso en {marco}: es independiente de los activos elegidos para las señales.",
        )
        if alcance == "Activos específicos":
            ss["ui_mov_tickers"] = [t for t in ss["ntfy_mov_tickers"] if t in set(todos_los_activos)]
            precargar_campo_cache(
                "ui_mov_tickers",
                opciones=todos_los_activos,
                callback_post=_tomar_tickers,
                disabled=deshabilitado,
            )
            col_tk, col_cache = st.columns([3.4, 0.75], vertical_alignment="bottom")
            col_tk.multiselect(
                "Activos:",
                options=todos_los_activos,
                key="ui_mov_tickers",
                disabled=deshabilitado,
                on_change=_tomar_tickers,
            )
            render_boton_cargar_cache(
                col_cache,
                key="btn_cache_load_ntfy_mov",
                destino_widget_key="ui_mov_tickers",
                modo="multiselect",
                opciones=todos_los_activos,
                disabled=deshabilitado,
                callback_post=_tomar_tickers,
            )
            if not ss["ntfy_mov_tickers"]:
                st.caption("⚠️ Elige al menos un activo para recibir estos avisos.")
            elif activos_radar is not None:
                fuera = [t for t in ss["ntfy_mov_tickers"] if t not in set(activos_radar)]
                if fuera:
                    st.caption(
                        f"⚠️ Sin datos en vivo: {', '.join(fuera)}. Agrégalos a 📡 Activos en Radar para recibir avisos."
                    )
    return movimientos_fuertes.normalizar_config({k: ss.get(k) for k in movimientos_fuertes.CLAVES_CFG})


_RE_TOPIC_NTFY = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _render_topic_editable(ntfy_tema: str, tema_default: str) -> str:
    """Muestra el topic de ntfy con un botón ✏️ para cambiarlo (Guardar / Cancelar).
    'ntfy_tema' es el valor canónico: se guarda en la configuración y lo usa el motor."""
    ss = st.session_state
    ss["ntfy_tema"] = ntfy_tema

    def _editar() -> None:
        ss["ntfy_tema_input"] = ss.get("ntfy_tema", "")
        ss["_ntfy_tema_editando"] = True
        ss["_ntfy_tema_aviso"] = ""

    def _cancelar() -> None:
        ss["_ntfy_tema_editando"] = False
        ss["_ntfy_tema_aviso"] = ""

    def _guardar() -> None:
        nuevo = str(ss.get("ntfy_tema_input", "")).strip()
        if not nuevo:
            if tema_default:
                ss["ntfy_tema"] = str(tema_default).strip()
                ss["_ntfy_tema_editando"] = False
                ss["_ntfy_tema_aviso"] = "Topic vacío: se vuelve a usar el de `secrets.toml`."
            else:
                ss["_ntfy_tema_aviso"] = "El topic no puede quedar vacío."
        elif _RE_TOPIC_NTFY.match(nuevo):
            ss["ntfy_tema"] = nuevo
            ss["_ntfy_tema_editando"] = False
            ss["_ntfy_tema_aviso"] = ""
        else:
            ss["_ntfy_tema_aviso"] = (
                "No válido: usa solo letras sin acentos, números, guion o guion bajo (máx. 64)."
            )

    ayuda = (
        "Canal de ntfy al que se envían los avisos al móvil. Suscríbete al mismo nombre en la app "
        "ntfy. Cualquiera que conozca el nombre puede leer tus avisos: usa uno largo y difícil de "
        "adivinar. Vacío = se usa `NTFY_TOPIC` de `.streamlit/secrets.toml`. Reinicia el motor "
        "para que también lo use en segundo plano."
    )
    if ss.get("_ntfy_tema_editando"):
        st.text_input(
            "📡 Topic de ntfy",
            key="ntfy_tema_input",
            placeholder="ej. mis-alertas-privadas-123",
            help=ayuda,
        )
        with st.container(horizontal=True, gap="small"):
            st.button(
                "Guardar", key="btn_ntfy_tema_guardar", type="primary", icon=":material/check:",
                width="content", on_click=_guardar,
            )
            st.button(
                "Cancelar", key="btn_ntfy_tema_cancelar", type="secondary", icon=":material/close:",
                width="content", on_click=_cancelar,
            )
    else:
        c_txt, c_btn = st.columns([5, 1], gap="small", vertical_alignment="center")
        c_txt.caption(
            f"📡 Topic: `{ss['ntfy_tema']}`" if ss.get("ntfy_tema") else "📡 Topic: sin configurar",
            help=ayuda,
        )
        c_btn.button(
            "", key="btn_ntfy_tema_editar", type="tertiary", icon=":material/edit:",
            on_click=_editar, help="Cambiar el topic",
        )
    aviso = ss.get("_ntfy_tema_aviso", "")
    if aviso:
        st.caption(f"⚠️ {aviso}")
    return str(ss.get("ntfy_tema", "") or "").strip()


def render_notificaciones(
    cfg: dict,
    todos_los_activos: list[str],
    modo_replay_activo: bool = False,
    deteccion_desaceleracion_activa: bool = True,
    marco_activo: str = "5m",
    deteccion_divergencia_activa: bool = True,
    activos_radar: list[str] | None = None,
    tickers_posiciones: list[str] | None = None,
) -> dict:
    tema_default = _leer_secret_seguro("NTFY_TOPIC", "")
    ntfy_tema = str(
        st.session_state.get("ntfy_tema") or cfg.get("ntfy_tema") or tema_default
    ).strip()

    from ui import config_por_marco

    config_por_marco.migrar_ntfy(cfg, marco_activo)
    if "ntfy_activo" not in st.session_state:
        st.session_state["ntfy_activo"] = bool(cfg.get("ntfy_activo", True))
    if "ntfy_alertar_senales" not in st.session_state:
        st.session_state["ntfy_alertar_senales"] = bool(cfg.get("ntfy_alertar_senales", True))
    if "ntfy_alertar_desaceleracion" not in st.session_state:
        st.session_state["ntfy_alertar_desaceleracion"] = bool(
            cfg.get("ntfy_alertar_desaceleracion", True)
        )
    if "ntfy_alertar_posiciones" not in st.session_state:
        st.session_state["ntfy_alertar_posiciones"] = bool(
            cfg.get("ntfy_alertar_posiciones", True)
        )
    if any(k not in st.session_state for k in alcances_avisos.CLAVES_CFG):
        for clave, valor in alcances_avisos.normalizar_config(cfg).items():
            st.session_state.setdefault(clave, valor)
    # La casilla de divergencia solo existe en los marcos donde se muestra la divergencia (5m).
    # Su elección se guarda aparte ("_pref_..."): al ocultarse, Streamlit borra el estado del
    # widget, y así al volver a 5m reaparece como el usuario la dejó.
    import config as _config

    divergencia_visible = str(marco_activo) in tuple(
        getattr(_config, "DIVERGENCIA_MARCOS_VISIBLES", ("5m",))
    )
    if "_pref_ntfy_aviso_divergencia" not in st.session_state:
        st.session_state["_pref_ntfy_aviso_divergencia"] = bool(
            st.session_state.get("ntfy_aviso_divergencia", cfg.get("ntfy_aviso_divergencia", False))
        )
    if divergencia_visible and "ntfy_aviso_divergencia" not in st.session_state:
        st.session_state["ntfy_aviso_divergencia"] = bool(
            st.session_state["_pref_ntfy_aviso_divergencia"]
        )
    if "ntfy_movil_senales" not in st.session_state:
        st.session_state["ntfy_movil_senales"] = bool(
            cfg.get("ntfy_movil_senales", True)
        )
    if "browser_notif_senales" not in st.session_state:
        st.session_state["browser_notif_senales"] = bool(
            cfg.get("browser_notif_senales", False)
        )
    if "ntfy_marcos_vigilados" not in st.session_state:
        # Sin elección guardada: el marco que se usaba hasta ahora (antes se avisaba solo el que se veía).
        guardados = [m for m in (cfg.get("ntfy_marcos_vigilados") or []) if m in OPCIONES_MARCO]
        st.session_state["ntfy_marcos_vigilados"] = guardados or [
            marco_activo if marco_activo in OPCIONES_MARCO else OPCIONES_MARCO[0]
        ]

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
                if tk in set_disponibles and reglas_previas.get(tk, "Ambas") == regla_esperada
            ]
        st.session_state[clave_sel] = [tk for tk in st.session_state[clave_sel] if tk in set_disponibles]

    st.session_state.setdefault("ntfy_aviso_duplicado", "")

    with expander_persistente(
        "🔔 Notificaciones", key="exp_sb_ntfy", short_id="ntf", sidebar=True
    ):
        ntfy_activo = st.checkbox(
            "Activar notificaciones",
            key="ntfy_activo",
            disabled=modo_replay_activo,
            help=(
                "Pausado temporalmente mientras Modo Replay está activo."
                if modo_replay_activo
                else "Envía una notificación vía ntfy cuando un activo pasa a veredicto COMPRA o VENTA."
            ),
        )

        slot_replay_ntfy = st.empty()
        if modo_replay_activo:
            slot_replay_ntfy.caption(
                "⏸️ Notificaciones pausadas mientras Modo Replay está activo."
            )
        else:
            slot_replay_ntfy.empty()

        deshab_senales = (not ntfy_activo) or modo_replay_activo
        ntfy_movil_senales = bool(
            st.checkbox(
                "📱 Notificar en la app móvil",
                key="ntfy_movil_senales",
                disabled=deshab_senales,
                help="Envía las notificaciones a tu app móvil mediante ntfy (requiere topic configurado).",
            )
        )
        prev_browser_sen = bool(
            st.session_state.get(
                "_prev_browser_notif_senales",
                st.session_state.get("browser_notif_senales", False),
            )
        )
        browser_notif_senales = bool(
            st.checkbox(
                "🌐 Notificar en el navegador (con sonido)",
                key="browser_notif_senales",
                disabled=deshab_senales,
                help=(
                    "Muestra tarjetas de notificación al lado derecho (una por cada activo, cerrables con ✕) "
                    "y reproduce un tono distinto por evento (Compra, Venta, Desaceleración, SL/TP) mientras esta pestaña esté abierta. "
                    "Funciona incluso sin topic de ntfy configurado."
                ),
            )
        )
        if browser_notif_senales and not prev_browser_sen and not deshab_senales:
            st.session_state["_browser_notif_recien_activado"] = True
        st.session_state["_prev_browser_notif_senales"] = browser_notif_senales
        if ntfy_activo and not modo_replay_activo and not ntfy_movil_senales and not browser_notif_senales:
            st.caption("ℹ️ Activa al menos un canal (app móvil o navegador) para recibir notificaciones.")

        marco_cfg = marco_activo if marco_activo in OPCIONES_MARCO else OPCIONES_MARCO[0]
        st.divider()
        ntfy_marcos_vigilados = st.multiselect(
            "⏱️ Marcos vigilados:",
            options=OPCIONES_MARCO,
            key="ntfy_marcos_vigilados",
            disabled=deshab_senales,
            placeholder="Ningún marco",
            help=(
                "Se avisan las señales de estos marcos, cada uno con sus propios ajustes y activos, aunque "
                "estés viendo otro. Solo se calculan estos marcos (y el que estás viendo, para la tabla). "
                "Los activos de cada marco se editan abajo al ver ese marco en ⏱️ Marco Temporal Global. "
                "Varios marcos a la vez requieren el motor en segundo plano."
            ),
        )
        marco_vigilado = marco_cfg in (ntfy_marcos_vigilados or [])
        if not deshab_senales:
            if not ntfy_marcos_vigilados:
                st.caption("ℹ️ Sin marcos vigilados no se avisan señales.")
            else:
                sin_ajustes = config_por_marco.marcos_sin_ajustes_motor(ntfy_marcos_vigilados)
                if sin_ajustes:
                    st.caption(
                        "⚠️ Visita una vez " + ", ".join(sin_ajustes) + " para que el motor tenga sus ajustes; "
                        "hasta entonces no se vigila."
                    )
            st.caption(
                f"Lo que se avisa en **{marco_cfg}** (señales, movimientos fuertes y sus activos) se elige abajo"
                + ("." if marco_vigilado else " (no vigilado: agrégalo para editarlo).")
            )
            if not marco_vigilado:
                def _vigilar_marco_actual() -> None:
                    actuales = set(st.session_state.get("ntfy_marcos_vigilados") or []) | {marco_cfg}
                    st.session_state["ntfy_marcos_vigilados"] = [m for m in OPCIONES_MARCO if m in actuales]

                st.button(
                    f"➕ Vigilar {marco_cfg}",
                    key="btn_ntfy_vigilar_marco_actual",
                    on_click=_vigilar_marco_actual,
                    use_container_width=True,
                    help=f"Agrega {marco_cfg}, el marco que estás viendo, a los marcos vigilados.",
                )
        # Sin vigilar, este marco no avisa: sus activos se ven pero no se editan.
        deshab_marco = deshab_senales or not marco_vigilado

        st.divider()
        ntfy_alertar_desaceleracion = st.checkbox(
            "Alertar desaceleración y quiebres de salida",
            key="ntfy_alertar_desaceleracion",
            disabled=(deshab_senales or not deteccion_desaceleracion_activa),
            help=(
                "Envía alertas cuando una señal activa entra en COMPRA/VENTA DESACELERANDO o sufre un quiebre brusco directo a NEUTRAL."
                if deteccion_desaceleracion_activa
                else "Activa primero 'Activar estado intermedio DESACELERANDO' en 🔧 Ajustes Avanzados para habilitar estas alertas."
            ),
        )
        if ntfy_alertar_desaceleracion and deteccion_desaceleracion_activa:
            _render_alcance_aviso("desac", todos_los_activos, deshab_marco, activos_radar)
            st.divider()
        if divergencia_visible:
            def _guardar_pref_divergencia() -> None:
                st.session_state["_pref_ntfy_aviso_divergencia"] = bool(
                    st.session_state.get("ntfy_aviso_divergencia", False)
                )

            st.checkbox(
                "🔀 Alertar posible divergencia (5m)",
                key="ntfy_aviso_divergencia",
                disabled=(deshab_senales or not deteccion_divergencia_activa),
                on_change=_guardar_pref_divergencia,
                help=(
                    "Avisa cuando aparece una posible divergencia en nivel (el aviso 🔀 de la pestaña 4). "
                    "Solo en el marco de 5m; una por episodio."
                    if deteccion_divergencia_activa
                    else "Activa primero 'Detectar posible divergencia (giro, 5m)' en 🔧 Ajustes Avanzados "
                    "para habilitar esta alerta."
                ),
            )
        # Elección guardada del usuario (se conserva en otros marcos); fuera de 5m no se envía nada.
        ntfy_aviso_divergencia = bool(st.session_state.get("_pref_ntfy_aviso_divergencia", False))
        if divergencia_visible and ntfy_aviso_divergencia and deteccion_divergencia_activa:
            _render_alcance_aviso("diverg", todos_los_activos, deshab_marco, activos_radar)
            st.divider()
        ntfy_alertar_posiciones = st.checkbox(
            "Alertar SL, TP, +1R y desaceleración en posiciones",
            key="ntfy_alertar_posiciones",
            disabled=deshab_senales,
            help="Envía alertas prioritarias cuando una de tus posiciones abiertas toca SL/TP, alcanza +1R (listo para breakeven) o entra en desaceleración.",
        )
        if ntfy_alertar_posiciones:
            con_posicion = list(dict.fromkeys(str(t).strip().upper() for t in (tickers_posiciones or [])))
            _render_alcance_aviso(
                "pos", list(dict.fromkeys([*con_posicion, *todos_los_activos])), deshab_senales
            )
            alcance_pos = st.session_state["ntfy_pos_alcance"]
            if alcance_pos != "General":
                incluidos = (
                    st.session_state.get("favoritos_ejecucion", [])
                    if alcance_pos == "Solo favoritos"
                    else st.session_state["ntfy_pos_tickers"]
                )
                sin_aviso = [t for t in con_posicion if t not in set(incluidos)]
                if sin_aviso:
                    st.caption(f"⚠️ Tienes posiciones abiertas sin avisos de SL/TP: {', '.join(sin_aviso)}.")
        st.divider()
        ntfy_alertar_senales = st.checkbox(
            f"Alertar señales de COMPRA y VENTA en {marco_cfg}",
            key="ntfy_alertar_senales",
            disabled=deshab_marco,
            help=(
                f"Avisa cuando un activo pasa a COMPRA o VENTA en {marco_cfg}. Cada marco vigilado decide si avisa "
                "sus señales; los activos y el tipo de abajo son solo para este aviso."
            ),
        )
        deshab_alcance = deshab_marco or not ntfy_alertar_senales
        ntfy_alcance = st.radio(
            "Enviar notificaciones a:",
            options=alcance_ntfy_opciones,
            key="ntfy_alcance_radio",
            disabled=deshab_alcance,
        )
        ntfy_tipo_senal = str(st.session_state.get("ntfy_tipo_senal_radio", "Ambas"))
        ntfy_reglas_tickers: dict[str, str] = dict(reglas_previas)

        if ntfy_alcance == "Activos específicos":
            ntfy_reglas_tickers = {}
            for label, state_key, widget_key, caja in [
                ("Solo COMPRA:", "_ntfy_compra_sel", "ui_ntfy_solo_compra", "compra"),
                ("Solo VENTA:", "_ntfy_venta_sel", "ui_ntfy_solo_venta", "venta"),
                ("Ambas:", "_ntfy_ambas_sel", "ui_ntfy_ambas", "ambas"),
            ]:
                if widget_key not in st.session_state:
                    st.session_state[widget_key] = list(st.session_state[state_key])
                else:
                    st.session_state[widget_key] = [
                        tk for tk in st.session_state[widget_key] if tk in set_disponibles
                    ]
                if caja == "ambas":
                    precargar_campo_cache(
                        widget_key,
                        opciones=todos_los_activos,
                        callback_post=_on_cambio_caja_ntfy,
                        callback_args=(caja,),
                        disabled=deshab_alcance,
                    )
                cn_1, cn_2 = st.columns([3.4, 0.75], vertical_alignment="bottom")
                cn_1.multiselect(
                    label,
                    options=todos_los_activos,
                    key=widget_key,
                    disabled=deshab_alcance,
                    on_change=_on_cambio_caja_ntfy,
                    args=(caja,),
                )
                render_boton_cargar_cache(
                    cn_2,
                    key=f"btn_cache_load_ntfy_{caja}",
                    destino_widget_key=widget_key,
                    modo="multiselect",
                    opciones=todos_los_activos,
                    disabled=deshab_alcance,
                    callback_post=_on_cambio_caja_ntfy,
                    callback_args=(caja,),
                )

            slot_aviso_dup = st.empty()
            aviso_actual = st.session_state.get("ntfy_aviso_duplicado", "")
            if aviso_actual:
                slot_aviso_dup.warning(aviso_actual)
            else:
                slot_aviso_dup.empty()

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
            st.session_state["ntfy_reglas_tickers"] = ntfy_reglas_tickers
        else:
            st.session_state["ntfy_aviso_duplicado"] = ""
            ntfy_tipo_senal = st.radio(
                "Tipo de señal a notificar:",
                options=tipos_senal_opciones,
                key="ntfy_tipo_senal_radio",
                disabled=deshab_alcance,
            )
            st.session_state.setdefault("ntfy_reglas_tickers", ntfy_reglas_tickers)

        st.divider()
        mov_params = _render_movimientos_fuertes(cfg, todos_los_activos, activos_radar, deshab_marco, marco_cfg)
        # Los movimientos se miden en los marcos vigilados que tienen el aviso encendido.
        mov_params["ntfy_mov_marcos"] = [
            m
            for m in (ntfy_marcos_vigilados or [])
            if (
                mov_params["ntfy_mov_activo"]
                if m == marco_cfg
                else bool(config_por_marco.valor_ntfy_de_marco(m, "ntfy_mov_activo", False))
            )
        ]

        ntfy_tema = _render_topic_editable(ntfy_tema, tema_default)
        if not ntfy_tema and ntfy_movil_senales:
            st.warning(
                "⚠️ Sin topic configurado para app móvil. Escríbelo arriba o define `NTFY_TOPIC` en "
                "`.streamlit/secrets.toml`."
            )
        elif not ntfy_tema and browser_notif_senales:
            st.caption("🌐 Modo navegador activo (app móvil desactivada).")

    return {
        "ntfy_activo": bool(ntfy_activo),
        "ntfy_alertar_senales": bool(ntfy_alertar_senales),
        "ntfy_marcos_vigilados": [m for m in OPCIONES_MARCO if m in (ntfy_marcos_vigilados or [])],
        "ntfy_alertar_desaceleracion": bool(ntfy_alertar_desaceleracion),
        "ntfy_alertar_posiciones": bool(ntfy_alertar_posiciones),
        "ntfy_aviso_divergencia": bool(ntfy_aviso_divergencia),
        "ntfy_movil_senales": bool(ntfy_movil_senales),
        "browser_notif_senales": bool(browser_notif_senales),
        "browser_sonido_senales": True,
        "ntfy_tema": str(ntfy_tema or "").strip(),
        "ntfy_alcance": str(ntfy_alcance),
        "ntfy_solo_favoritos": bool(ntfy_alcance == "Solo favoritos"),
        "ntfy_tipo_senal": str(ntfy_tipo_senal),
        "ntfy_tickers_especificos": list(st.session_state.get("ntfy_tickers_especificos", [])),
        "ntfy_reglas_tickers": dict(st.session_state.get("ntfy_reglas_tickers", {})),
        **alcances_avisos.normalizar_config({k: st.session_state.get(k) for k in alcances_avisos.CLAVES_CFG}),
        **mov_params,
    }


def _obtener_niveles_rapidos_alerta(
    ticker: str, marco_activo: str, precio_actual: float | None
) -> list[dict]:
    """Obtiene niveles clave y referencias dinámicas del ticker para crear alertas en 1 clic."""
    if precio_actual is None or not np.isfinite(precio_actual) or precio_actual <= 0.0:
        return []

    tk_up = str(ticker or "").strip().upper()
    datos_mtf = st.session_state.get("ultimo_datos_mtf") or st.session_state.get("datos_mtf_actual")
    if not isinstance(datos_mtf, dict):
        return []
    info_tk = datos_mtf.get(tk_up)
    if not isinstance(info_tk, dict):
        return []

    marco_str = str(marco_activo or "5m").strip()
    niveles_raw: dict[str, float] = {}

    # 1. Niveles estructurales clave (Máx./Mín./Cierre ayer, Pre-market o Semanales)
    try:
        niv_clave = MultiTimeframeIntradayAdvisor.extraer_niveles_clave(info_tk, marco_str)
        if isinstance(niv_clave, dict):
            niveles_raw.update(niv_clave)
    except Exception:
        pass

    # 2. Referencias dinámicas del marco activo (VWAP / Ref Vol, EMA 9, EMA 21)
    df_m = info_tk.get(marco_str)
    if not isinstance(df_m, pd.DataFrame) or df_m.empty:
        for alt in ("5m", "15m", "1h", "4h", "1D", "1W"):
            cand = info_tk.get(alt)
            if isinstance(cand, pd.DataFrame) and not cand.empty:
                df_m = cand
                break

    if isinstance(df_m, pd.DataFrame) and not df_m.empty:
        etq_vwap = "Ref Vol (20)" if marco_str in ("4h", "1D", "1W") else "VWAP"
        for col, nombre in (("VWAP", etq_vwap), ("EMA_9", "EMA 9"), ("EMA_21", "EMA 21")):
            if col in df_m.columns:
                serie = pd.to_numeric(df_m[col], errors="coerce").dropna()
                if not serie.empty:
                    val = float(serie.iloc[-1])
                    if np.isfinite(val) and val > 0.0:
                        niveles_raw[nombre] = round(val, 2)

    opciones: list[dict] = []
    for nombre, val in niveles_raw.items():
        try:
            nivel_f = round(float(val), 2)
        except (TypeError, ValueError):
            continue
        if not np.isfinite(nivel_f) or nivel_f <= 0.0:
            continue
        if abs(nivel_f - float(precio_actual)) < 0.01:
            continue
        cond = ">=" if nivel_f > float(precio_actual) else "<="
        opciones.append(
            {
                "nombre": str(nombre),
                "precio": nivel_f,
                "condicion": cond,
                "etiqueta": f"{nombre} ({cond} ${nivel_f:.2f})",
            }
        )
    return opciones


def render_seccion_alertas(
    todos_los_activos: list[str],
    marco_activo: str = "5m",
    cfg: dict | None = None,
    modo_replay_activo: bool = False,
) -> dict:
    st.session_state.setdefault("alertas_precio_activas", [])
    st.session_state.setdefault("alertas_precio_disparadas", [])
    st.session_state.setdefault("alerta_editando_id", None)
    st.session_state.setdefault("alerta_editando_estado", None)
    st.session_state.setdefault("alertas_pausadas_ids", [])
    st.session_state.setdefault("alerta_pausa_previa_edicion", None)
    st.session_state.setdefault("alerta_aviso_reactivacion", "")
    if "ntfy_alertas_precio" not in st.session_state:
        st.session_state["ntfy_alertas_precio"] = bool(
            (cfg or {}).get("ntfy_alertas_precio", True)
        )
    if "ntfy_movil_alertas" not in st.session_state:
        st.session_state["ntfy_movil_alertas"] = bool(
            (cfg or {}).get("ntfy_movil_alertas", True)
        )
    if "browser_notif_alertas" not in st.session_state:
        st.session_state["browser_notif_alertas"] = bool(
            (cfg or {}).get("browser_notif_alertas", False)
        )

    opciones_alerta = list(dict.fromkeys(todos_los_activos)) or ["SPY"]

    with expander_persistente(
        "🎯 Alertas", key="exp_sb_alertas", short_id="alr", sidebar=True
    ):
        alertas_activas_on = st.checkbox(
            "Activar alertas",
            key="ntfy_alertas_precio",
            disabled=modo_replay_activo,
            help=(
                "Pausado temporalmente mientras Modo Replay está activo."
                if modo_replay_activo
                else "Envía una notificación vía ntfy cuando el precio alcanza el objetivo, de forma independiente a 🔔 Notificaciones."
            ),
        )
        slot_replay_alertas = st.empty()
        if modo_replay_activo:
            slot_replay_alertas.caption(
                "⏸️ Alertas pausadas mientras Modo Replay está activo."
            )
        else:
            slot_replay_alertas.empty()

        deshab_alertas = (not alertas_activas_on) or modo_replay_activo
        ntfy_movil_alertas = bool(
            st.checkbox(
                "📱 Notificar en la app móvil",
                key="ntfy_movil_alertas",
                disabled=deshab_alertas,
                help="Envía las alertas de precio a tu app móvil mediante ntfy (requiere topic configurado).",
            )
        )
        browser_notif_alertas = bool(
            st.checkbox(
                "🌐 Notificar alertas en el navegador (con sonido)",
                key="browser_notif_alertas",
                disabled=deshab_alertas,
                help=(
                    "Muestra una notificación del navegador y reproduce un timbre cuando el precio "
                    "alcanza alguna de tus alertas objetivo. Funciona incluso sin topic de ntfy."
                ),
            )
        )
        if alertas_activas_on and not modo_replay_activo and not ntfy_movil_alertas and not browser_notif_alertas:
            st.caption("ℹ️ Activa al menos un canal (app móvil o navegador) para recibir alertas.")

        col_tk, col_op = st.columns([1.3, 1])
        alerta_tk = col_tk.selectbox(
            "Ticker",
            options=opciones_alerta,
            key="alerta_nueva_ticker",
            disabled=deshab_alertas,
        )
        alerta_cond = col_op.selectbox(
            "Condición",
            options=[">=", "<="],
            key="alerta_nueva_cond",
            disabled=deshab_alertas,
        )

        precio_act_sel = _obtener_ultimo_precio_alerta(alerta_tk)
        if precio_act_sel is not None and precio_act_sel > 0.0:
            st.caption(f"Precio actual de **{alerta_tk}**: **\\${precio_act_sel:.2f}**")

        col_pr, col_btn = st.columns([1.4, 1], vertical_alignment="bottom")
        alerta_precio = col_pr.number_input(
            "Precio Obj. ($)",
            min_value=0.01,
            step=0.50,
            format="%.2f",
            key="alerta_nueva_precio",
            disabled=deshab_alertas,
        )
        if col_btn.button(
            "➕ Crear",
            key="btn_crear_alerta_precio",
            use_container_width=True,
            disabled=deshab_alertas,
        ):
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
                    f"⚠️ No se creó {tk_nuevo} ({cond_nueva} \\${precio_obj_nuevo:.2f}): "
                    f"el precio actual (\\${precio_act_nuevo:.2f}) ya cumple la condición."
                )
                st.rerun()

            st.session_state["alertas_precio_activas"].append(
                {
                    "id": f"alerta_{uuid.uuid4().hex[:8]}",
                    "ticker": tk_nuevo,
                    "condicion": cond_nueva,
                    "precio_objetivo": precio_obj_nuevo,
                    "nivel": "",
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

        niveles_rapidos = _obtener_niveles_rapidos_alerta(
            alerta_tk, marco_activo=marco_activo, precio_actual=precio_act_sel
        )
        if niveles_rapidos:
            st.caption(f"⚡ Alerta rápida a nivel clave ({alerta_tk} · {marco_activo}):")
            c_niv, c_rap = st.columns([2.2, 1], vertical_alignment="bottom")
            etiquetas_niv = [n["etiqueta"] for n in niveles_rapidos]
            etq_sel = c_niv.selectbox(
                "Nivel clave",
                options=etiquetas_niv,
                key=f"alerta_rapida_nivel_{alerta_tk}_{marco_activo}",
                label_visibility="collapsed",
                disabled=deshab_alertas,
            )
            if c_rap.button(
                "⚡ Crear",
                key="btn_crear_alerta_rapida",
                use_container_width=True,
                disabled=deshab_alertas,
            ):
                niv_obj = next((n for n in niveles_rapidos if n["etiqueta"] == etq_sel), None)
                if niv_obj is not None:
                    tk_rap = str(alerta_tk).strip().upper()
                    cond_rap = niv_obj["condicion"]
                    precio_rap = round(float(niv_obj["precio"]), 4)
                    ya_existe = any(
                        str(x.get("ticker", "")).strip().upper() == tk_rap
                        and str(x.get("condicion", "")).strip() == cond_rap
                        and abs(float(x.get("precio_objetivo", 0.0)) - precio_rap) < 0.005
                        for x in st.session_state.get("alertas_precio_activas", [])
                    )
                    if ya_existe:
                        st.session_state["alerta_aviso_reactivacion"] = (
                            f"ℹ️ Ya existe una alerta activa para {tk_rap} "
                            f"({cond_rap} \\${precio_rap:.2f})."
                        )
                        st.rerun()
                    st.session_state["alertas_precio_activas"].append(
                        {
                            "id": f"alerta_{uuid.uuid4().hex[:8]}",
                            "ticker": tk_rap,
                            "condicion": cond_rap,
                            "precio_objetivo": precio_rap,
                            "nivel": niv_obj["nombre"],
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
        else:
            st.caption("⚡ Alertas rápidas: disponibles cuando carguen los datos del ticker.")

        aviso_react = str(st.session_state.get("alerta_aviso_reactivacion", "")).strip()
        if aviso_react:
            st.warning(aviso_react)

        editando_id = st.session_state.get("alerta_editando_id")
        editando_estado = st.session_state.get("alerta_editando_estado")
        pausadas = set(st.session_state.get("alertas_pausadas_ids", []))

        def _limpiar_historial_alerta(aid_objetivo: str) -> None:
            # También en disco: el motor lee de ahí si ya la disparó.
            from ui.notifications_ntfy import olvidar_alerta_precio

            olvidar_alerta_precio(aid_objetivo)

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
                etiqueta_nivel = f" · {a['nivel']}" if str(a.get("nivel", "")).strip() else ""
                c_txt.markdown(
                    f"`{a['ticker']}` **{a['condicion']} \\${float(a['precio_objetivo']):.2f}**{etiqueta_nivel}{etiqueta_pausa}"
                )
                if c_edit.button(
                    "✏️",
                    key=f"edit_act_{aid}_{idx}",
                    help="Editar alerta activa",
                    disabled=deshab_alertas,
                ):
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
                if c_del.button(
                    "🗑️",
                    key=f"del_act_{aid}_{idx}",
                    help="Borrar alerta",
                    disabled=deshab_alertas,
                ):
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
                if c_edit.button(
                    "✏️",
                    key=f"edit_disp_{did}_{idx}",
                    help="Editar alerta disparada",
                    disabled=deshab_alertas,
                ):
                    st.session_state["alerta_aviso_reactivacion"] = ""
                    if editando_id == did and editando_estado == "disparada":
                        _cerrar_edicion(did, limpiar_checkbox=True)
                    else:
                        if editando_id and editando_id != did:
                            if editando_estado == "activa":
                                prev_otro = bool(st.session_state.get("alerta_pausa_previa_edicion", False))
                                _marcar_pausada(editando_id, prev_otro)
                                st.session_state.pop(f"edit_mantener_act_{editando_id}", None)
                                st.session_state["alerta_pausa_previa_edicion"] = None
                            _limpiar_claves_edicion(editando_id)
                        st.session_state["alerta_editando_id"] = did
                        st.session_state["alerta_editando_estado"] = "disparada"
                        st.session_state[f"edit_cond_disp_{did}"] = d["condicion"]
                        st.session_state[f"edit_precio_disp_{did}"] = float(d["precio_objetivo"])
                    st.rerun()
                if c_react.button(
                    "↺",
                    key=f"react_disp_{did}_{idx}",
                    help="Validar y reactivar alerta (1x)",
                    disabled=deshab_alertas,
                ):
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
                if c_del.button(
                    "🗑️",
                    key=f"del_disp_{did}_{idx}",
                    help="Borrar alerta",
                    disabled=deshab_alertas,
                ):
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
        "ntfy_alertas_precio": bool(alertas_activas_on),
        "ntfy_movil_alertas": bool(ntfy_movil_alertas),
        "browser_notif_alertas": bool(browser_notif_alertas),
        "browser_sonido_alertas": True,
        "alertas_precio_activas": list(st.session_state.get("alertas_precio_activas", [])),
        "alertas_precio_disparadas": list(st.session_state.get("alertas_precio_disparadas", [])),
    }


def _render_filtro_activos_grabacion(
    *,
    etiqueta: str,
    clave_alcance: str,
    clave_tickers: str,
    mem_alcance_key: str,
    mem_tickers_key: str,
    btn_cache_key: str,
    tickers_radar: list[str],
    favoritos_radar: list[str],
    cfg: dict,
    cfg_key_alcance: str,
    cfg_key_tickers: str,
    grabacion_activa: bool,
    disabled: bool = False,
) -> tuple[str, list[str]]:
    alc_def = normalizar_alcance_grabacion(
        st.session_state.get(mem_alcance_key, cfg.get(cfg_key_alcance, "Todos los activos"))
    )
    if (
        clave_alcance not in st.session_state
        or st.session_state.get(clave_alcance) not in ALCANCES_GRABACION_SENALES
    ):
        st.session_state[clave_alcance] = alc_def

    def _sync_alc_cb() -> None:
        st.session_state[mem_alcance_key] = normalizar_alcance_grabacion(
            st.session_state.get(clave_alcance, "Todos los activos")
        )

    alcance_sel = normalizar_alcance_grabacion(
        st.radio(
            etiqueta,
            options=list(ALCANCES_GRABACION_SENALES),
            key=clave_alcance,
            disabled=disabled,
            on_change=_sync_alc_cb,
        )
    )
    st.session_state[mem_alcance_key] = alcance_sel

    tks_mem = [
        str(t).strip().upper()
        for t in (
            st.session_state.get(mem_tickers_key, cfg.get(cfg_key_tickers, [])) or []
        )
        if str(t).strip()
    ]
    set_radar = set(tickers_radar)
    tks_mem_ok = list(dict.fromkeys(t for t in tks_mem if t in set_radar))

    if alcance_sel == "Favoritos":
        if favoritos_radar:
            vista_fav = ", ".join(favoritos_radar[:6]) + (
                f" (+{len(favoritos_radar) - 6})" if len(favoritos_radar) > 6 else ""
            )
            st.caption(f"⭐ {len(favoritos_radar)} favorito(s) en Radar: **{vista_fav}**")
        elif grabacion_activa:
            st.warning("⚠️ No tienes ⭐ Favoritos en el Radar; no se grabará ninguna señal.")
        else:
            st.caption("⭐ Sin favoritos seleccionados actualmente en el Radar.")
        return alcance_sel, tks_mem_ok

    if alcance_sel == "Activos específicos":
        if clave_tickers not in st.session_state:
            st.session_state[clave_tickers] = list(tks_mem_ok)
        else:
            st.session_state[clave_tickers] = [
                str(t).strip().upper()
                for t in (st.session_state.get(clave_tickers) or [])
                if str(t).strip().upper() in set_radar
            ]

        def _sync_tks_cb() -> None:
            st.session_state[mem_tickers_key] = [
                str(t).strip().upper()
                for t in (st.session_state.get(clave_tickers) or [])
                if str(t).strip().upper() in set_radar
            ]

        precargar_campo_cache(
            clave_tickers,
            opciones=tickers_radar,
            mirror_keys=(mem_tickers_key,),
            disabled=disabled,
        )
        cg1, cg2 = st.columns([3.4, 0.75], vertical_alignment="bottom")
        tks_sel_raw = cg1.multiselect(
            "Activos específicos:",
            options=tickers_radar,
            key=clave_tickers,
            disabled=disabled,
            placeholder="Elige activos o pulsa 📋...",
            on_change=_sync_tks_cb,
        )
        render_boton_cargar_cache(
            cg2,
            key=btn_cache_key,
            destino_widget_key=clave_tickers,
            modo="multiselect",
            opciones=tickers_radar,
            disabled=disabled,
            mirror_keys=(mem_tickers_key,),
        )
        tks_sel = list(
            dict.fromkeys(
                str(t).strip().upper()
                for t in (tks_sel_raw or [])
                if str(t).strip().upper() in set_radar
            )
        )
        st.session_state[mem_tickers_key] = list(tks_sel)
        if not tks_sel and grabacion_activa:
            st.warning("⚠️ Elige al menos un activo o pulsa 📋 para cargar desde caché.")
        return alcance_sel, tks_sel

    return alcance_sel, tks_mem_ok


def render_registro_senales(
    cfg: dict,
    marco_activo: str = "5m",
    tickers: list[str] | None = None,
) -> dict:
    if "toggle_grabar_senales" not in st.session_state:
        st.session_state["toggle_grabar_senales"] = bool(cfg.get("grabar_senales", False))
    if "toggle_grabar_retrospectiva" not in st.session_state:
        st.session_state["toggle_grabar_retrospectiva"] = False
    if "toggle_modo_replay" not in st.session_state:
        st.session_state["toggle_modo_replay"] = bool(cfg.get("modo_replay", False))
    if "replay_ts_iso" not in st.session_state:
        iso_cfg = str(cfg.get("replay_ts_iso", "") or "").strip()
        if iso_cfg:
            st.session_state["replay_ts_iso"] = iso_cfg

    tickers_radar = list(
        dict.fromkeys(
            str(t).strip().upper()
            for t in (tickers or [])
            if str(t).strip()
        )
    )
    set_radar = set(tickers_radar)
    favs_raw = st.session_state.get(
        "multiselect_favoritos_ejecucion",
        st.session_state.get(
            "favoritos_ejecucion",
            cfg.get("favoritos_ejecucion", []),
        ),
    )
    favoritos_radar = list(
        dict.fromkeys(
            str(t).strip().upper()
            for t in (favs_raw or [])
            if str(t).strip().upper() in set_radar
        )
    )

    grabar_vivo_alcance = normalizar_alcance_grabacion(
        st.session_state.get(
            "_mem_grabar_vivo_alcance",
            cfg.get("grabar_vivo_alcance", "Todos los activos"),
        )
    )
    grabar_vivo_tickers = [
        str(t).strip().upper()
        for t in (
            st.session_state.get(
                "_mem_grabar_vivo_tickers",
                cfg.get("grabar_vivo_tickers", []),
            )
            or []
        )
        if str(t).strip().upper() in set_radar
    ]
    grabar_retro_alcance = normalizar_alcance_grabacion(
        st.session_state.get(
            "_mem_grabar_retro_alcance",
            cfg.get("grabar_retro_alcance", "Todos los activos"),
        )
    )
    grabar_retro_tickers = [
        str(t).strip().upper()
        for t in (
            st.session_state.get(
                "_mem_grabar_retro_tickers",
                cfg.get("grabar_retro_tickers", []),
            )
            or []
        )
        if str(t).strip().upper() in set_radar
    ]

    if "radio_grabar_direccion" not in st.session_state:
        st.session_state["radio_grabar_direccion"] = normalizar_direccion_grabacion(
            st.session_state.get(
                "_mem_grabar_direccion",
                cfg.get("grabar_direccion", "Ambos"),
            )
        )
    grabar_direccion = normalizar_direccion_grabacion(
        st.session_state.get("radio_grabar_direccion", "Ambos")
    )

    prev_grabar = bool(
        st.session_state.get("_prev_grabar_senales", st.session_state["toggle_grabar_senales"])
    )
    prev_grabar_retro = bool(st.session_state.get("_prev_grabar_retrospectiva", False))
    replay_ts_iso: str | None = None
    retro_fin_ts_iso: str = ""

    with expander_persistente(
        "📓 Historial y Replay",
        key="exp_sb_historial_replay",
        short_id="rep",
        sidebar=True,
    ):
        modo_replay_prev = bool(st.session_state.get("toggle_modo_replay", False))

        # Si el usuario acaba de salir de Modo Replay con grabación retrospectiva activa,
        # encolamos el barrido pendiente desde la última vela adelantada hasta el fin o el presente,
        # apagamos el toggle retrospectivo y preservamos el estado previo de 'Grabar señales en vivo'.
        if not modo_replay_prev:
            sesion_retro_prev = st.session_state.pop("_retro_sesion", None)
            if isinstance(sesion_retro_prev, dict) and sesion_retro_prev.get("activa"):
                st.session_state["_retro_barrido_pendiente"] = {
                    "inicio_ts_iso": str(sesion_retro_prev.get("inicio_ts_iso", "") or ""),
                    "max_ts_iso": str(
                        sesion_retro_prev.get("max_ts_iso")
                        or sesion_retro_prev.get("inicio_ts_iso")
                        or ""
                    ),
                    "fin_ts_iso": str(sesion_retro_prev.get("fin_ts_iso", "") or ""),
                    "inicial_evaluada": bool(sesion_retro_prev.get("inicial_evaluada", False)),
                    "marco": str(sesion_retro_prev.get("marco") or marco_activo),
                    "alcance_retro": normalizar_alcance_grabacion(
                        sesion_retro_prev.get("alcance_retro", grabar_retro_alcance)
                    ),
                    "tickers_retro": list(
                        sesion_retro_prev.get("tickers_retro", grabar_retro_tickers) or []
                    ),
                    "favoritos_retro": list(
                        sesion_retro_prev.get("favoritos_retro", favoritos_radar) or []
                    ),
                }
                if bool(st.session_state.get("_mem_retro_volver_vivo", False)):
                    # 'Volver a en vivo al salir de la grabación': reactivar grabación en vivo.
                    st.session_state["toggle_grabar_senales"] = True
            st.session_state["toggle_grabar_retrospectiva"] = False
            st.session_state.pop("chk_retro_definir_fin", None)
            st.session_state.pop("chk_retro_volver_vivo", None)

        # Progreso de la grabación retrospectiva que corre en segundo plano al salir de Replay
        # (si acaba de terminar, se recoge aquí para que el aviso salga ya en este ciclo)
        retro_background.consumir_resultado_en_sesion(st.session_state)
        msg_sb = st.session_state.get("_retro_msg_sidebar")
        if isinstance(msg_sb, (tuple, list)) and len(msg_sb) == 2 and not retro_background.hay_trabajo_en_curso():
            nivel_sb, txt_sb = msg_sb
            {"success": st.success, "error": st.error}.get(nivel_sb, st.info)(txt_sb)
            if st.button("Cerrar aviso", key="btn_cerrar_msg_retro_sb"):
                st.session_state.pop("_retro_msg_sidebar", None)
                st.rerun()
        if retro_background.hay_trabajo_en_curso():
            _render_progreso_retro_background()
        else:
            pend_prog = st.session_state.get("_retro_barrido_pendiente")
            if isinstance(pend_prog, dict) and pend_prog.get("max_ts_iso") and modo_replay_prev:
                ts_p = SignalHistoryManager._normalizar_ts_ny_seguro(pend_prog.get("max_ts_iso"))
                etq_p = ts_p.strftime("%d/%m/%Y %H:%M NY") if ts_p is not None else ""
                st.info(
                    f"⏸️ Grabación retrospectiva pendiente (desde **{etq_p}**). "
                    "Se completará en segundo plano al salir de Modo Replay."
                )

        grabar_senales = bool(
            st.toggle(
                "🔴 Grabar señales en vivo",
                key="toggle_grabar_senales",
                disabled=modo_replay_prev,
                help=(
                    "Actívalo solo cuando quieras guardar en el historial las señales nuevas en vivo "
                    "de COMPRA o VENTA (sin datos de gestión de capital y sin duplicados por día/marco). "
                    "Se pausa automáticamente durante Modo Replay y conserva su estado al salir."
                ),
            )
        )
        if grabar_senales and not prev_grabar and not modo_replay_prev:
            st.session_state["_senales_suprimidas"] = set()
        st.session_state["_prev_grabar_senales"] = grabar_senales

        if not modo_replay_prev:
            grabar_vivo_alcance, grabar_vivo_tickers = _render_filtro_activos_grabacion(
                etiqueta="Activos a grabar (en vivo):",
                clave_alcance="radio_grabar_vivo_alcance",
                clave_tickers="ms_grabar_vivo_tickers",
                mem_alcance_key="_mem_grabar_vivo_alcance",
                mem_tickers_key="_mem_grabar_vivo_tickers",
                btn_cache_key="btn_cache_load_grabar_vivo",
                tickers_radar=tickers_radar,
                favoritos_radar=favoritos_radar,
                cfg=cfg,
                cfg_key_alcance="grabar_vivo_alcance",
                cfg_key_tickers="grabar_vivo_tickers",
                grabacion_activa=grabar_senales,
                disabled=False,
            )

        # Mientras una grabación retrospectiva se procesa en segundo plano no se puede iniciar otra
        # (hasta que termine o se cancele).
        # (Si la grabación actual ya está encendida, p. ej. un salto largo dentro de Replay que se procesa
        # por detrás, se deja encendida: el bloqueo solo impide INICIAR una grabación nueva.)
        retro_bg_en_curso = retro_background.hay_trabajo_en_curso() and not bool(
            st.session_state.get("toggle_grabar_retrospectiva", False)
        )
        grabar_retro = bool(
            st.toggle(
                "📼 Grabar señales retrospectivas",
                key="toggle_grabar_retrospectiva",
                disabled=(not modo_replay_prev) or retro_bg_en_curso,
                help=(
                    "Bloqueado mientras se procesa otra grabación retrospectiva en segundo plano: "
                    "espera a que termine o cancélala. "
                    if retro_bg_en_curso
                    else ""
                )
                + (
                    "Solo disponible desde Modo Replay. La grabación empieza en la vela donde está el Replay al "
                    "activar este toggle: coloca primero el Replay en la fecha desde la que quieres grabar y luego "
                    "actívalo. Registra las señales conforme avanzas hacia adelante "
                    "en el tiempo (marcadas como Retrospectiva). Si retrocedes, la grabación se reinicia desde "
                    "esa vela: graba la vela a la que llegas y vuelve a grabar al avanzar, por ejemplo tras borrar "
                    "entradas. No se duplican señales del mismo activo, día, marco y dirección. "
                    "Si sales de Replay con este toggle activo, completará el barrido desde la última vela "
                    "adelantada hasta el fin indicado (o hasta el presente si no se definió fin)."
                ),
            )
        )
        if retro_bg_en_curso and modo_replay_prev:
            st.caption(
                "🔒 Grabación retrospectiva bloqueada: hay otra procesándose en segundo plano. "
                "Espera a que termine o pulsa **⏹️ Cancelar grabación retrospectiva**."
            )
        if not modo_replay_prev or retro_bg_en_curso:
            grabar_retro = False
        if grabar_retro and not prev_grabar_retro and modo_replay_prev:
            st.session_state["_senales_suprimidas"] = set()
        st.session_state["_prev_grabar_retrospectiva"] = grabar_retro

        if modo_replay_prev:
            grabar_retro_alcance, grabar_retro_tickers = _render_filtro_activos_grabacion(
                etiqueta="Activos a grabar (retrospectiva):",
                clave_alcance="radio_grabar_retro_alcance",
                clave_tickers="ms_grabar_retro_tickers",
                mem_alcance_key="_mem_grabar_retro_alcance",
                mem_tickers_key="_mem_grabar_retro_tickers",
                btn_cache_key="btn_cache_load_grabar_retro",
                tickers_radar=tickers_radar,
                favoritos_radar=favoritos_radar,
                cfg=cfg,
                cfg_key_alcance="grabar_retro_alcance",
                cfg_key_tickers="grabar_retro_tickers",
                grabacion_activa=grabar_retro,
                disabled=False,
            )

        def _sync_dir_cb() -> None:
            st.session_state["_mem_grabar_direccion"] = normalizar_direccion_grabacion(
                st.session_state.get("radio_grabar_direccion")
            )

        grabar_direccion = normalizar_direccion_grabacion(
            st.radio(
                "Grabar solo:",
                options=list(DIRECCIONES_GRABACION_SENALES),
                key="radio_grabar_direccion",
                horizontal=True,
                on_change=_sync_dir_cb,
                help=(
                    "Filtra qué señales se guardan en el historial (en vivo y retrospectivas): "
                    "solo COMPRAS, solo VENTAS o ambas direcciones."
                ),
            )
        )
        st.session_state["_mem_grabar_direccion"] = grabar_direccion

        def _fmt_dir_cap() -> str:
            if grabar_direccion == "Compras":
                return " · solo 🟢 Compras"
            if grabar_direccion == "Ventas":
                return " · solo 🔴 Ventas"
            return ""

        def _fmt_alc_cap(alc: str, tks_esp: list[str]) -> str:
            if alc == "Favoritos":
                return f"⭐ Favoritos ({len(favoritos_radar)})"
            if alc == "Activos específicos":
                return f"Específicos ({len(tks_esp)})"
            return "Todos"

        n_grabadas = SignalHistoryManager.contar_senales()  # COUNT(*), sin cargar el historial entero
        if modo_replay_prev and grabar_retro:
            st.caption(
                f"📼 Grabación retrospectiva activa ({_fmt_alc_cap(grabar_retro_alcance, grabar_retro_tickers)}{_fmt_dir_cap()}) · "
                f"Guardadas: **{n_grabadas}**"
            )
        elif modo_replay_prev:
            st.caption(f"⏸️ Grabación en vivo pausada en Replay · Guardadas: **{n_grabadas}**")
        elif grabar_senales:
            st.caption(
                f"🟢 Grabación en vivo activa ({_fmt_alc_cap(grabar_vivo_alcance, grabar_vivo_tickers)}{_fmt_dir_cap()}) · "
                f"Señales guardadas: **{n_grabadas}**"
            )
        else:
            st.caption(f"⏸️ Grabación apagada · Señales guardadas: **{n_grabadas}**")

        st.divider()

        modo_replay = bool(
            st.toggle(
                "⏪ Modo Replay",
                key="toggle_modo_replay",
                help=(
                    "Congela todos los marcos en una fecha/hora pasada sin ver datos futuros "
                    "para practicar entradas y probar parámetros. Pausa notificaciones ntfy y grabación en vivo."
                ),
            )
        )

        prev_modo_replay = bool(st.session_state.get("_prev_modo_replay_fict", False))
        replay_ficticias_pref = bool(
            st.session_state.get(
                "_mem_replay_operaciones_ficticias",
                cfg.get("replay_operaciones_ficticias", False),
            )
        )
        replay_ficticias = False

        if not modo_replay:
            # Al salir de Replay, limpiamos la clave del widget para que al reactivar Replay
            # se restaure siempre desde `_mem_replay_operaciones_ficticias` (y no quede en False).
            st.session_state.pop("chk_replay_operaciones_ficticias", None)
        else:
            datos_raw = (
                st.session_state.get("ultimo_datos_mtf_raw")
                or st.session_state.get("ultimo_datos_mtf")
            )
            instantes = obtener_instantes_disponibles(
                datos_raw, marco=marco_activo, tickers=tickers
            )
            ts_actual = None
            es_intradia = str(marco_activo) in ("5m", "15m", "1h", "4h")
            if not instantes:
                replay_ts_iso = str(st.session_state.get("replay_ts_iso", "") or "").strip() or None
                st.session_state["_replay_sidebar_pendiente"] = True
                st.caption("⏳ Esperando carga de velas para activar Replay...")
            else:
                st.session_state["_replay_sidebar_pendiente"] = False
                idx_actual = buscar_indice_instante(
                    instantes, st.session_state.get("replay_ts_iso")
                )
                ts_actual = instantes[idx_actual]
                st.session_state["replay_ts_iso"] = ts_actual.isoformat()
                replay_ts_iso = ts_actual.isoformat()

                fechas_desc = list(
                    dict.fromkeys(ts.strftime("%Y-%m-%d") for ts in reversed(instantes))
                )
                fecha_actual_str = ts_actual.strftime("%Y-%m-%d")
                hora_actual_str = ts_actual.strftime("%H:%M")

                st.session_state["replay_fecha_sel"] = (
                    fecha_actual_str if fecha_actual_str in fechas_desc else fechas_desc[0]
                )

                def _al_cambiar_fecha_replay() -> None:
                    f_sel = str(st.session_state.get("replay_fecha_sel", ""))
                    h_pref = str(st.session_state.get("replay_hora_sel", ""))
                    del_dia = [ts for ts in instantes if ts.strftime("%Y-%m-%d") == f_sel]
                    if not del_dia:
                        return
                    elegido = next(
                        (ts for ts in del_dia if ts.strftime("%H:%M") == h_pref),
                        del_dia[-1],
                    )
                    st.session_state["replay_ts_iso"] = elegido.isoformat()

                def _al_cambiar_hora_replay() -> None:
                    f_sel = str(st.session_state.get("replay_fecha_sel", ""))
                    h_sel = str(st.session_state.get("replay_hora_sel", ""))
                    elegido = next(
                        (
                            ts
                            for ts in instantes
                            if ts.strftime("%Y-%m-%d") == f_sel
                            and ts.strftime("%H:%M") == h_sel
                        ),
                        None,
                    )
                    if elegido is not None:
                        st.session_state["replay_ts_iso"] = elegido.isoformat()

                def _mover_replay_cb(nuevo_iso: str) -> None:
                    st.session_state["replay_ts_iso"] = nuevo_iso

                def _salir_replay_cb() -> None:
                    st.session_state["toggle_modo_replay"] = False

                if es_intradia:
                    horas_del_dia = [
                        ts.strftime("%H:%M")
                        for ts in instantes
                        if ts.strftime("%Y-%m-%d") == st.session_state["replay_fecha_sel"]
                    ]
                    if horas_del_dia:
                        st.session_state["replay_hora_sel"] = (
                            hora_actual_str
                            if hora_actual_str in horas_del_dia
                            else horas_del_dia[-1]
                        )
                    cf, ch = st.columns([1.25, 1.0])
                    cf.selectbox(
                        "Fecha",
                        options=fechas_desc,
                        key="replay_fecha_sel",
                        on_change=_al_cambiar_fecha_replay,
                    )
                    ch.selectbox(
                        "Hora NY",
                        options=horas_del_dia or [hora_actual_str],
                        key="replay_hora_sel",
                        on_change=_al_cambiar_hora_replay,
                    )
                else:
                    st.selectbox(
                        "Fecha",
                        options=fechas_desc,
                        key="replay_fecha_sel",
                        on_change=_al_cambiar_fecha_replay,
                    )

                pasos_salto = {
                    "5m": (12, "+1h"),
                    "15m": (4, "+1h"),
                    "1h": (6, "+1d"),
                    "4h": (2, "+1d"),
                    "1D": (5, "+1s"),
                    "1W": (4, "+1m"),
                }
                salto_n, etq_salto = pasos_salto.get(str(marco_activo), (6, "+6"))
                idx_prev = max(0, idx_actual - 1)
                idx_next = min(len(instantes) - 1, idx_actual + 1)
                idx_salto = min(len(instantes) - 1, idx_actual + salto_n)

                b1, b2, b3, b4 = st.columns([1, 1, 1.3, 1])
                b1.button(
                    "⏮️",
                    key="btn_replay_prev",
                    help="Retroceder 1 vela",
                    disabled=idx_actual <= 0,
                    use_container_width=True,
                    on_click=_mover_replay_cb,
                    args=(instantes[idx_prev].isoformat(),),
                )
                b2.button(
                    "⏭️",
                    key="btn_replay_next",
                    help="Avanzar 1 vela",
                    disabled=idx_actual >= len(instantes) - 1,
                    use_container_width=True,
                    on_click=_mover_replay_cb,
                    args=(instantes[idx_next].isoformat(),),
                )
                b3.button(
                    etq_salto,
                    key="btn_replay_jump",
                    help=f"Avanzar {salto_n} velas",
                    disabled=idx_actual >= len(instantes) - 1,
                    use_container_width=True,
                    on_click=_mover_replay_cb,
                    args=(instantes[idx_salto].isoformat(),),
                )
                b4.button(
                    "⏹️",
                    key="btn_replay_live",
                    help=(
                        "Salir de Replay y volver en vivo"
                        if grabar_retro
                        else "Disponible solo con la grabación retrospectiva activa."
                    ),
                    use_container_width=True,
                    # Solo tiene sentido al grabar en retrospectiva; si no, se sale con el interruptor de Modo Replay.
                    disabled=not grabar_retro,
                    on_click=_salir_replay_cb,
                )

                etq_ts = (
                    ts_actual.strftime("%Y-%m-%d")
                    if not es_intradia
                    else ts_actual.strftime("%Y-%m-%d %H:%M NY")
                )
                st.caption(
                    f"📍 Vela **{idx_actual + 1}/{len(instantes)}** · **{etq_ts}**"
                )

            # Gestión de sesión retrospectiva dentro de Modo Replay
            if not grabar_retro:
                # Si el usuario apagó la grabación retrospectiva en Modo Replay,
                # cancelamos la sesión para NO barrer hasta el presente al salir.
                st.session_state.pop("_retro_sesion", None)
                st.session_state.pop("_retro_barrido_pendiente", None)
                st.session_state.pop("chk_retro_definir_fin", None)
            else:
                sesion_r = st.session_state.get("_retro_sesion")
                if (
                    not isinstance(sesion_r, dict)
                    or not sesion_r.get("activa")
                    or str(sesion_r.get("marco") or "") != str(marco_activo)
                ):
                    sesion_r = {
                        "activa": True,
                        "inicio_ts_iso": replay_ts_iso or "",
                        "max_ts_iso": replay_ts_iso or "",
                        "fin_ts_iso": "",
                        "inicial_evaluada": False,
                        "marco": str(marco_activo),
                        "alcance_retro": grabar_retro_alcance,
                        "tickers_retro": list(grabar_retro_tickers),
                        "favoritos_retro": list(favoritos_radar),
                    }
                    st.session_state["_retro_sesion"] = sesion_r
                else:
                    if not sesion_r.get("inicio_ts_iso") and replay_ts_iso:
                        sesion_r["inicio_ts_iso"] = replay_ts_iso
                        sesion_r["max_ts_iso"] = replay_ts_iso
                    sesion_r["alcance_retro"] = grabar_retro_alcance
                    sesion_r["tickers_retro"] = list(grabar_retro_tickers)
                    sesion_r["favoritos_retro"] = list(favoritos_radar)

                if instantes and ts_actual is not None:
                    ini_obj = (
                        SignalHistoryManager._normalizar_ts_ny_seguro(
                            sesion_r.get("inicio_ts_iso")
                        )
                        or ts_actual
                    )
                    max_obj = (
                        SignalHistoryManager._normalizar_ts_ny_seguro(
                            sesion_r.get("max_ts_iso")
                        )
                        or ini_obj
                    )
                    if ts_actual < ini_obj:
                        st.warning(
                            "⏪ Estás retrocediendo a un instante previo al inicio de la grabación retrospectiva "
                            f"(**{ini_obj.strftime('%d/%m/%Y %H:%M')}** NY). Las señales capturadas en este punto "
                            "**no serán grabadas**. La grabación se reanudará cuando el Replay vuelva a ese instante "
                            "o uno posterior. Para grabar desde esta vela, apaga y vuelve a activar "
                            "**📼 Grabar señales retrospectivas**."
                        )

                    instantes_fin = [t for t in instantes if t >= ini_obj] or [ts_actual]
                    definir_fin = bool(
                        st.checkbox(
                            "⏱️ Definir fin de grabación retrospectiva",
                            key="chk_retro_definir_fin",
                            help=(
                                "Si lo marcas, la grabación se detendrá en ese instante (también al salir de Replay). "
                                "Si queda desmarcado, al salir de Replay completará hasta el presente."
                            ),
                        )
                    )
                    if definir_fin:
                        fin_prev_obj = SignalHistoryManager._normalizar_ts_ny_seguro(
                            sesion_r.get("fin_ts_iso")
                        )
                        if fin_prev_obj is None or fin_prev_obj < ini_obj:
                            fin_target = instantes_fin[-1]
                        else:
                            idx_fin = buscar_indice_instante(
                                instantes_fin, fin_prev_obj.isoformat()
                            )
                            fin_target = instantes_fin[idx_fin]
                        fechas_fin_desc = list(
                            dict.fromkeys(
                                t.strftime("%Y-%m-%d") for t in reversed(instantes_fin)
                            )
                        )
                        f_fin_def = fin_target.strftime("%Y-%m-%d")
                        if (
                            "retro_fin_fecha_sel" not in st.session_state
                            or st.session_state["retro_fin_fecha_sel"] not in fechas_fin_desc
                        ):
                            st.session_state["retro_fin_fecha_sel"] = (
                                f_fin_def if f_fin_def in fechas_fin_desc else fechas_fin_desc[0]
                            )
                        if es_intradia:
                            rf1, rf2 = st.columns([1.25, 1.0])
                            f_fin_sel = rf1.selectbox(
                                "Fecha fin",
                                options=fechas_fin_desc,
                                key="retro_fin_fecha_sel",
                            )
                            horas_fin = [
                                t.strftime("%H:%M")
                                for t in instantes_fin
                                if t.strftime("%Y-%m-%d") == f_fin_sel
                            ]
                            h_fin_def = fin_target.strftime("%H:%M")
                            if (
                                "retro_fin_hora_sel" not in st.session_state
                                or st.session_state["retro_fin_hora_sel"] not in horas_fin
                            ):
                                st.session_state["retro_fin_hora_sel"] = (
                                    h_fin_def if h_fin_def in horas_fin else (horas_fin[-1] if horas_fin else h_fin_def)
                                )
                            h_fin_sel = rf2.selectbox(
                                "Hora NY fin",
                                options=horas_fin or [h_fin_def],
                                key="retro_fin_hora_sel",
                            )
                            ts_fin_elig = next(
                                (
                                    t
                                    for t in instantes_fin
                                    if t.strftime("%Y-%m-%d") == f_fin_sel
                                    and t.strftime("%H:%M") == h_fin_sel
                                ),
                                instantes_fin[-1],
                            )
                        else:
                            f_fin_sel = st.selectbox(
                                "Fecha fin",
                                options=fechas_fin_desc,
                                key="retro_fin_fecha_sel",
                            )
                            ts_fin_elig = next(
                                (
                                    t
                                    for t in reversed(instantes_fin)
                                    if t.strftime("%Y-%m-%d") == f_fin_sel
                                ),
                                instantes_fin[-1],
                            )
                        retro_fin_ts_iso = ts_fin_elig.isoformat()
                        sesion_r["fin_ts_iso"] = retro_fin_ts_iso
                    else:
                        retro_fin_ts_iso = ""
                        sesion_r["fin_ts_iso"] = ""

                    fmt_etq_r = "%Y-%m-%d" if not es_intradia else "%Y-%m-%d %H:%M NY"
                    etq_max_r = max_obj.strftime(fmt_etq_r)
                    if ts_actual < max_obj:
                        st.caption(
                            f"⏪ Retrocediste en el tiempo: no se graban velas hasta superar **{etq_max_r}**."
                        )
                    elif retro_fin_ts_iso:
                        fin_obj_v = SignalHistoryManager._normalizar_ts_ny_seguro(
                            retro_fin_ts_iso
                        )
                        etq_fin_r = fin_obj_v.strftime(fmt_etq_r) if fin_obj_v is not None else retro_fin_ts_iso
                        if fin_obj_v is not None and ts_actual >= fin_obj_v:
                            st.caption(
                                f"🏁 Límite de grabación alcanzado (**{etq_fin_r}**)."
                            )
                        else:
                            st.caption(
                                f"📼 Máx. grabada: **{etq_max_r}** · Fin: **{etq_fin_r}**"
                            )
                    else:
                        st.caption(
                            f"📼 Máx. grabada: **{etq_max_r}** · Sin fin (al salir de Replay completará hasta el presente)."
                        )

                    if "chk_retro_volver_vivo" not in st.session_state:
                        st.session_state["chk_retro_volver_vivo"] = bool(
                            st.session_state.get("_mem_retro_volver_vivo", False)
                        )

                    def _sync_mem_retro_volver_vivo() -> None:
                        st.session_state["_mem_retro_volver_vivo"] = bool(
                            st.session_state.get("chk_retro_volver_vivo", False)
                        )

                    st.checkbox(
                        "🔴 Volver a en vivo al salir de la grabación",
                        key="chk_retro_volver_vivo",
                        on_change=_sync_mem_retro_volver_vivo,
                        help=(
                            "Si lo marcas, al salir de Modo Replay (terminada la grabación retrospectiva) "
                            "se activa automáticamente 🔴 Grabar señales en vivo. "
                            "Si queda desmarcado, la grabación en vivo conserva el estado que tenía antes de entrar en Replay."
                        ),
                    )
                    st.session_state["_mem_retro_volver_vivo"] = bool(
                        st.session_state.get("chk_retro_volver_vivo", False)
                    )

            def _sync_mem_replay_ficticias() -> None:
                st.session_state["_mem_replay_operaciones_ficticias"] = bool(
                    st.session_state.get("chk_replay_operaciones_ficticias", False)
                )

            if (not prev_modo_replay) or ("chk_replay_operaciones_ficticias" not in st.session_state):
                st.session_state["chk_replay_operaciones_ficticias"] = replay_ficticias_pref
            replay_ficticias = bool(
                st.checkbox(
                    "🧪 Habilitar operaciones ficticias (Backtesting)",
                    key="chk_replay_operaciones_ficticias",
                    on_change=_sync_mem_replay_ficticias,
                    help=(
                        "Permite abrir, gestionar y cerrar operaciones simuladas usando las velas y la hora "
                        "del Modo Replay. Todas quedarán marcadas como 🧪 Ficticia en tablas, gráficos y diario, "
                        "sin afectar tu límite de pérdida diaria ni tu capital real."
                    ),
                )
            )
            st.session_state["_mem_replay_operaciones_ficticias"] = replay_ficticias
            if replay_ficticias:
                en_ultima_vela_rep = bool(
                    instantes and idx_actual >= len(instantes) - 1
                )
                if en_ultima_vela_rep:
                    st.warning(
                        "⚠️ Estás en la **última vela disponible** del Replay: retrocede en **Fecha / Hora NY** "
                        "(o pulsa **⏮️**) antes de abrir una operación ficticia para poder avanzar velas (**⏭️ / +1h**) y ver su PnL."
                    )
                else:
                    st.caption(
                        "🧪 **Backtesting activo:** abre una posición y avanza con **⏭️ / +1h** para ver evolucionar su PnL."
                    )

        st.session_state["_prev_modo_replay_fict"] = modo_replay

    grabar_efectivo = False if modo_replay else grabar_senales
    cfg["grabar_senales"] = grabar_senales
    cfg["grabar_vivo_alcance"] = grabar_vivo_alcance
    cfg["grabar_vivo_tickers"] = list(grabar_vivo_tickers)
    cfg["grabar_retro_alcance"] = grabar_retro_alcance
    cfg["grabar_retro_tickers"] = list(grabar_retro_tickers)
    cfg["grabar_direccion"] = grabar_direccion
    cfg["modo_replay"] = modo_replay
    cfg["replay_ts_iso"] = replay_ts_iso or ""
    cfg["replay_operaciones_ficticias"] = bool(
        st.session_state.get("_mem_replay_operaciones_ficticias", replay_ficticias_pref)
    )
    return {
        "grabar_senales": grabar_efectivo,
        "grabar_vivo_alcance": grabar_vivo_alcance,
        "grabar_vivo_tickers": list(grabar_vivo_tickers),
        "grabar_retrospectiva": bool(modo_replay and grabar_retro),
        "grabar_retro_alcance": grabar_retro_alcance,
        "grabar_retro_tickers": list(grabar_retro_tickers),
        "grabar_direccion": grabar_direccion,
        "retro_fin_ts_iso": retro_fin_ts_iso if (modo_replay and grabar_retro) else "",
        "modo_replay": modo_replay,
        "replay_ts_iso": replay_ts_iso,
        "replay_operaciones_ficticias": bool(modo_replay and replay_ficticias),
    }