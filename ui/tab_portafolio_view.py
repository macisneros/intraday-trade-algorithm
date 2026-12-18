"""Pestaña 2️⃣ Portafolio: arma un portafolio diversificado por sectores con los activos que tienen veredicto."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from ui import portafolio_sectores as ps
from ui.sidebar_helpers import expander_persistente
from ui.table_controls import (
    aplicar_orden_tabla,
    contenedor_sin_orden_cabecera,
    evaluar_filtros_tabla,
    render_controles_tabla,
)
from ui.ticker_cache import cargar_preferencias_grafico_disco, guardar_preferencia_grafico_disco

MARCOS = ("5m", "15m", "1h", "4h", "1D", "1W")
MAX_POR_SECTOR = (1, 2, 3, 4, 5)
MAX_POR_SECTOR_TXT = tuple(str(n) for n in MAX_POR_SECTOR)
# Columnas del menú de orden y filtro (el Veredicto no: en el portafolio ya está filtrado por la Dirección).
COLS_MENU = ("Ticker", "Sector", "Confluencia", "Precio", "Acciones", "Inversión $", "SL", "TP", "Riesgo $",
             "Peso del riesgo")
_GLOBAL = "global"

# Elección canónica (fuera de los widgets) → clave en disco y valor por defecto.
_PREFS = {
    "port_direccion": ("Solo compras", lambda v: v if v in ps.DIRECCIONES else "Solo compras"),
    "port_marco": (_GLOBAL, lambda v: v if v in (_GLOBAL, *MARCOS) else _GLOBAL),
    "port_max_sector": ("1", lambda v: v if v in MAX_POR_SECTOR_TXT else "1"),
    "port_indices": ("0", lambda v: "1" if v == "1" else "0"),
}

_AYUDA_DIRECCION = (
    "Qué veredictos entran en el portafolio:\n\n"
    "- **Solo compras** · activos en COMPRA (posiciones largas).\n"
    "- **Solo ventas** · activos en VENTA (posiciones cortas).\n"
    "- **Compras y ventas** · ambos. Una compra y una venta del mismo sector se compensan en parte.\n\n"
    "Los estados DESACELERANDO, ESPERAR y NEUTRAL nunca entran."
)
_AYUDA_MARCO = (
    "Con qué marco se toman los veredictos. «Marco global» usa el del menú lateral, el mismo del Cuadro de la "
    "pestaña 1. Otro marco se evalúa aparte, con tu misma configuración. Para un portafolio que dure más de unas "
    "horas, 1D o 1W tienen más sentido: en 5m los veredictos cambian en minutos."
)
_AYUDA_MAX = "Cuántos activos puede aportar cada sector. Si hay más con veredicto, entran los de mayor Confluencia."
_AYUDA_INDICES = (
    "SPY, QQQ, DIA, IWM y similares no son un sector: siguen al mercado entero (QQQ, sobre todo a la "
    "tecnología). Desactivados, no entran en el portafolio."
)


def _cargar_preferencias() -> None:
    ss = st.session_state
    if ss.get("_port_prefs_cargadas"):
        return
    disco = cargar_preferencias_grafico_disco()
    for clave, (defecto, validar) in _PREFS.items():
        ss[clave] = validar(str(disco.get(clave, defecto)))
    ss["_port_prefs_cargadas"] = True


def _tomar(clave: str, widget: str, a_texto=str) -> None:
    valor = a_texto(st.session_state.get(widget))
    st.session_state[clave] = valor
    guardar_preferencia_grafico_disco(clave, valor)


def _anadir_al_radar() -> None:
    elegidos = list(st.session_state.get("port_sugeridos_sel") or [])
    if not elegidos:
        return
    from ui.state_manager import IntradayStateManager

    st.session_state["input_nuevo_ticker"] = ", ".join(elegidos)
    IntradayStateManager.procesar_enter_ticker()
    st.session_state["port_sugeridos_sel"] = []
    st.session_state["_port_msg_radar"] = st.session_state.get("ticker_feedback")
    # Esta pestaña se redibuja como fragmento: hay que redibujar también el menú lateral, o su lista de
    # 📡 Activos en Radar seguiría mostrando la anterior y, al tocarla, quitaría los activos recién añadidos.
    st.session_state["_port_rerun_app"] = True


def _precio(datos_mtf: dict, tk: str, marco: str) -> float | None:
    info = datos_mtf.get(tk) if isinstance(datos_mtf, dict) else None
    for m in (marco, "5m"):
        df = (info or {}).get(m)
        if isinstance(df, pd.DataFrame) and not df.empty and "Close" in df.columns:
            try:
                return float(df["Close"].iloc[-1])
            except (TypeError, ValueError):
                return None
    return None


def _cuadro_en_marco(marco, marco_activo, cuadro_est, advisor, datos_mtf, tickers, cache_key) -> pd.DataFrame | None:
    """El Cuadro del marco pedido: el de la app si coincide; si no, se evalúa y se guarda mientras no cambien
    los datos ni la configuración."""
    if marco == marco_activo:
        return cuadro_est
    if advisor is None or not isinstance(datos_mtf, dict):
        return None
    clave = (tuple(cache_key or ()), marco)
    guardado = st.session_state.get("_port_cuadro_cache")
    if isinstance(guardado, tuple) and len(guardado) == 2 and guardado[0] == clave:
        return guardado[1]
    with st.spinner(f"Evaluando los veredictos en {marco}…"):
        _, cuadro = advisor.generar_tableros(datos_mtf, list(tickers), marco=marco)
    st.session_state["_port_cuadro_cache"] = (clave, cuadro)
    return cuadro


def _fmt_dinero(v) -> str:
    return "-" if v is None or pd.isna(v) else f"${v:,.2f}"


class TabPortafolioView:
    def render(
        self,
        *,
        params: dict,
        datos_mtf: dict,
        cuadro_est: pd.DataFrame | None,
        advisor_activo,
        cache_key_tableros: tuple | None,
        tickers_radar: list[str],
        modo_replay: bool = False,
    ) -> None:
        ss = st.session_state
        if ss.pop("_port_rerun_app", False):
            try:
                st.rerun(scope="app")
            except TypeError:
                st.rerun()
        _cargar_preferencias()
        marco_activo = str(params.get("marco", "5m"))

        st.subheader("💼 Portafolio diversificado por sectores")
        st.caption(
            "Elige, en cada sector, los activos de tu radar con veredicto y mayor Confluencia. Solo propone: no abre "
            "posiciones. Cantidad, SL, TP y riesgo salen de tu 💼 Gestión de Riesgo. No es recomendación de inversión."
        )

        ss["ui_port_direccion"] = ss["port_direccion"]
        st.radio(
            "Dirección", ps.DIRECCIONES, key="ui_port_direccion", horizontal=True, help=_AYUDA_DIRECCION,
            on_change=_tomar, args=("port_direccion", "ui_port_direccion"),
        )
        ss["ui_port_marco"] = ss["port_marco"]
        c2, c3, c4 = st.columns([1.5, 1.1, 1.4], vertical_alignment="bottom")
        c2.selectbox(
            "Marco del veredicto", (_GLOBAL, *MARCOS), key="ui_port_marco", help=_AYUDA_MARCO,
            format_func=lambda m: f"Marco global ({marco_activo})" if m == _GLOBAL else m,
            on_change=_tomar, args=("port_marco", "ui_port_marco"),
        )
        ss["ui_port_max_sector"] = int(ss["port_max_sector"])
        c3.selectbox(
            "Máx. por sector", MAX_POR_SECTOR, key="ui_port_max_sector", help=_AYUDA_MAX,
            on_change=_tomar, args=("port_max_sector", "ui_port_max_sector"),
        )
        ss["ui_port_indices"] = ss["port_indices"] == "1"
        c4.checkbox(
            "Incluir índices", key="ui_port_indices", help=_AYUDA_INDICES,
            on_change=_tomar, args=("port_indices", "ui_port_indices", lambda v: "1" if v else "0"),
        )

        tickers = [str(t).strip().upper() for t in tickers_radar if str(t).strip()]
        if not tickers:
            st.info("Agrega activos a 📡 Activos en Radar para armar un portafolio.")
            return

        with st.spinner("Consultando el sector de cada activo…"):
            sectores = ps.obtener_sectores(tickers)

        marco = marco_activo if ss["port_marco"] == _GLOBAL else ss["port_marco"]
        try:
            cuadro = _cuadro_en_marco(
                marco, marco_activo, cuadro_est, advisor_activo, datos_mtf, tickers, cache_key_tableros
            )
        except Exception as exc:  # una evaluación fallida no debe tumbar la app
            st.warning(f"No se pudieron evaluar los veredictos en {marco}: {exc}")
            return

        res = ps.armar_portafolio(
            cuadro,
            sectores,
            direccion=ss["port_direccion"],
            max_por_sector=int(ss["port_max_sector"]),
            incluir_indices=ss["port_indices"] == "1",
            precios={tk: _precio(datos_mtf, tk, marco) for tk in tickers},
            capital=params.get("capital"),
        )
        r = res["resumen"]
        gestion = bool(params.get("gestion_riesgo_activa", True))

        if modo_replay:
            st.caption("⏪ Modo Replay: el portafolio usa los veredictos del instante que estás reviviendo.")

        m1, m2, m3, m4 = st.columns(4)
        ayuda_activos = f"{r['n_candidatos']} activos del radar tienen un veredicto en la dirección elegida."
        if gestion:
            ayuda_activos += (
                " Con 💼 Gestión de Riesgo activa, un activo del que tu capital no alcanza para comprar al menos una "
                "acción (por tu riesgo por operación o tu exposición máxima) pasa a ESPERAR y no entra."
            )
        m1.metric("Activos", r["n_activos"], help=ayuda_activos)
        m2.metric("Sectores", f"{len(r['sectores_cubiertos'])} de {len(ps.SECTORES)}")
        pct = r["riesgo_pct_cuenta"]
        m3.metric(
            "Riesgo total",
            _fmt_dinero(r["riesgo_total"]) if gestion else "-",
            delta=f"{pct:.2f}% de la cuenta" if gestion and pct is not None else None,
            delta_color="off",
            delta_arrow="off",
            help="Lo que perderías si todas las posiciones tocaran su SL a la vez.",
        )
        m4.metric("Capital necesario", _fmt_dinero(r["inversion_total"]) if gestion else "-")

        if r["n_activos"] == 0:
            nombre = {"Solo compras": "COMPRA", "Solo ventas": "VENTA"}.get(ss["port_direccion"], "COMPRA ni VENTA")
            st.info(
                f"Ahora ningún activo del radar está en {nombre} en {marco}. El portafolio no se rellena con activos "
                "sin veredicto: vuelve a mirar cuando cambien las señales, prueba otro marco o añade activos de otros "
                "sectores al radar."
            )
        else:
            df = res["filas"].drop(columns=["Dirección"]).copy()  # el Veredicto ya dice si es compra o venta
            if gestion and r["riesgo_total"]:
                df["Peso del riesgo"] = df["Riesgo $"] / r["riesgo_total"] * 100
            if not gestion:
                df = df.drop(columns=["Acciones", "Inversión $", "SL", "TP", "Riesgo $"], errors="ignore")
            cols_menu = [c for c in COLS_MENU if c in df.columns]
            render_controles_tabla(df, key="portafolio", columnas=cols_menu)
            mascara = evaluar_filtros_tabla(df, key="portafolio", columnas=cols_menu)
            df = aplicar_orden_tabla(df.loc[mascara], key="portafolio", columnas=cols_menu)
            if len(df) < r["n_activos"]:
                st.caption(
                    f"Mostrando {len(df)} de {r['n_activos']} activos por el filtro de la tabla. Las cifras de "
                    "arriba son del portafolio completo."
                )
            with contenedor_sin_orden_cabecera("portafolio"):
                st.dataframe(
                    df,
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "Ticker": st.column_config.TextColumn(width="small"),
                        "Veredicto": st.column_config.TextColumn(width="small"),
                        "Confluencia": st.column_config.NumberColumn(format="%+.2f", width="small"),
                        "Precio": st.column_config.NumberColumn(format="$%.2f"),
                        "Acciones": st.column_config.NumberColumn(format="%g"),
                        "Inversión $": st.column_config.NumberColumn(format="$%.2f"),
                        "SL": st.column_config.NumberColumn(format="$%.2f"),
                        "TP": st.column_config.NumberColumn(format="$%.2f"),
                        "Riesgo $": st.column_config.NumberColumn(format="$%.2f"),
                        "Peso del riesgo": st.column_config.ProgressColumn(
                            format="%.0f%%", min_value=0, max_value=100,
                            help="Parte del riesgo total que aporta cada activo.",
                        ),
                    },
                )
            if not gestion:
                st.caption("Activa 💼 Gestión de Riesgo para ver cantidad, SL, TP y riesgo de cada activo.")

            avisos = []
            if len(r["sectores_cubiertos"]) < 3:
                n_sec = len(r["sectores_cubiertos"])
                avisos.append(
                    f"Solo {n_sec} {'sector' if n_sec == 1 else 'sectores'} con veredicto: la diversificación es baja."
                    if n_sec
                    else "Ningún sector con veredicto: los activos elegidos son índices o no tienen sector."
                )
            for s in r["concentrados"]:
                avisos.append(f"**{s}** concentra el {r['pct_por_sector'][s]:.0f}% del riesgo del portafolio.")
            if gestion and r["supera_capital"]:
                avisos.append(
                    f"Abrir todo requiere {_fmt_dinero(r['inversion_total'])}, más que tu capital "
                    f"({_fmt_dinero(params.get('capital'))}): tendrías que elegir solo algunos."
                )
            for a in avisos:
                st.warning(a)
            if ss["port_direccion"] == "Compras y ventas" and gestion and r["riesgo_total"]:
                st.caption(
                    f"Riesgo en compras: {_fmt_dinero(r['riesgo_compras'])} · en ventas: "
                    f"{_fmt_dinero(r['riesgo_ventas'])}."
                    + (
                        f" En {', '.join(r['sectores_mixtos'])} hay compra y venta a la vez: se compensan en parte."
                        if r["sectores_mixtos"]
                        else ""
                    )
                )
            st.caption(
                "Sectores distintos no siempre se mueven distinto: en una caída general del mercado, las compras de "
                "todos los sectores suelen bajar juntas."
            )

        descartados = res["descartados"]
        if isinstance(descartados, pd.DataFrame) and not descartados.empty:
            with expander_persistente(
                f"Con veredicto pero fuera del portafolio ({len(descartados)})", key="exp_port_fuera", short_id="pfu"
            ):
                with contenedor_sin_orden_cabecera("portafolio_fuera"):
                    st.dataframe(
                        descartados[["Ticker", "Sector", "Veredicto", "Confluencia", "Motivo"]],
                        hide_index=True,
                        width="stretch",
                        column_config={"Confluencia": st.column_config.NumberColumn(format="%+.2f")},
                    )

        self._render_radar_por_sector(tickers, sectores)

    @staticmethod
    def _render_radar_por_sector(tickers: list[str], sectores: dict[str, str]) -> None:
        ss = st.session_state
        grupos: dict[str, list[str]] = {}
        for tk in tickers:
            grupos.setdefault(sectores.get(tk, ps.SIN_SECTOR), []).append(tk)
        faltan = [s for s in ps.SECTORES if s not in grupos]
        with expander_persistente(
            f"📡 Tu radar por sectores · {len(ps.SECTORES) - len(faltan)} de {len(ps.SECTORES)}",
            key="exp_port_radar",
            short_id="prs",
        ):
            orden = [*ps.SECTORES, ps.INDICES, ps.SIN_SECTOR]
            filas = [
                {"Sector": s, "Activos": ", ".join(grupos[s]), "N": len(grupos[s])} for s in orden if s in grupos
            ]
            filas += [{"Sector": s, "Activos": ", ".join(v), "N": len(v)} for s, v in grupos.items() if s not in orden]
            with contenedor_sin_orden_cabecera("portafolio_radar"):
                st.dataframe(pd.DataFrame(filas), hide_index=True, width="stretch")
            if not faltan:
                return
            st.markdown(f"**Sectores sin activos en tu radar:** {', '.join(faltan)}")
            sugeridos = ps.sugerencias_para_sectores(faltan, tickers)
            opciones = [tk for s in faltan for tk in sugeridos.get(s, [])]
            sector_de = {tk: s for s in faltan for tk in sugeridos.get(s, [])}
            if opciones:
                st.multiselect(
                    "Añadir al radar",
                    opciones,
                    key="port_sugeridos_sel",
                    format_func=lambda tk: f"{tk} · {sector_de.get(tk, '')}",
                    placeholder="Elige activos de los sectores que faltan…",
                    help=(
                        "Ejemplos líquidos de cada sector: su ETF sectorial (XLF, XLE…) y dos acciones grandes. Son "
                        "ejemplos para cubrir sectores, no una recomendación. Se añaden a 📡 Activos en Radar y se "
                        "descargan desde el siguiente refresco."
                    ),
                )
                st.button("➕ Añadir al radar", key="btn_port_anadir_radar", on_click=_anadir_al_radar)
            msg = ss.pop("_port_msg_radar", None)
            if isinstance(msg, (tuple, list)) and len(msg) == 2:
                (st.success if msg[0] == "success" else st.warning if msg[0] == "warning" else st.info)(msg[1])
