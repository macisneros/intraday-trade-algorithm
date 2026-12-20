"""Pestaña «Notificaciones» fija en el borde derecho: abre el historial de notificaciones y permite borrarlas."""

from datetime import datetime
import html
import re
from zoneinfo import ZoneInfo

import streamlit as st

from ui import historial_notificaciones as historial

_TZ_NY = ZoneInfo("America/New_York")
_POR_PAGINA = 50
_ICONO_CANAL = {"movil": "📱", "navegador": "🌐"}

_CSS = """
<style>
/* Los envoltorios no ocupan sitio: abrir el panel no mueve la página. */
[data-testid="stLayoutWrapper"]:has(> .st-key-notif_pestana),
[data-testid="stLayoutWrapper"]:has(> .st-key-notif_panel) { position: absolute; }
.st-key-notif_pestana {
    position: fixed; right: 6px; top: 42vh; z-index: 999992; width: auto !important;
}
.st-key-notif_pestana button {
    writing-mode: vertical-rl; min-height: 0; width: auto; padding: 0.8rem 0.35rem;
    border-radius: 10px 0 0 10px; border-right: none; background: #262730; color: #fafafa;
    box-shadow: -2px 2px 10px rgba(0, 0, 0, 0.35);
}
.st-key-notif_pestana button p { white-space: nowrap; }
.st-key-notif_panel {
    position: fixed; right: 0; top: 0; bottom: 0; z-index: 999991;
    width: min(370px, calc(100vw - 44px)) !important; padding: 1rem 1rem 2rem 1rem;
    overflow-y: auto; overflow-x: hidden; flex-wrap: nowrap;
    background: #1b1c22; color: #fafafa; border-left: 1px solid rgba(250, 250, 250, 0.15);
    box-shadow: -8px 0 24px rgba(0, 0, 0, 0.4);
}
.st-key-notif_panel > * { flex-shrink: 0; }
.notif-titulo { font-size: 0.88rem; font-weight: 600; line-height: 1.3; overflow-wrap: anywhere; }
.notif-cuerpo { font-size: 0.8rem; line-height: 1.4; opacity: 0.85; white-space: pre-line; overflow-wrap: anywhere; }
.notif-hora { font-size: 0.72rem; opacity: 0.6; }
/* Avisos largos: las primeras líneas y un desplegable con el resto (no recarga la app). */
.notif-mas summary { cursor: pointer; list-style: none; color: #8ab4f8; opacity: 1; margin: 0.1rem 0; }
.notif-mas summary::-webkit-details-marker { display: none; }
.notif-mas summary:hover { text-decoration: underline; }
.notif-mas .ver-menos, .notif-mas[open] .ver-mas { display: none; }
.notif-mas[open] .ver-menos { display: inline; }
.notif-bloque + .notif-bloque { margin-top: 0.5rem; }
/* Encabezados que agrupan activos («Terminadas en esta vela (2):»…): resaltados. */
.notif-grupo {
    display: block; font-weight: 700; color: #fcd34d; opacity: 1;
    border-left: 3px solid #fcd34d; padding-left: 0.4rem; margin-bottom: 0.15rem;
}
.notif-nueva { color: #ff6b6b; }
</style>
"""
# Con el panel abierto, la pestaña y las tarjetas flotantes se corren para no taparlo.
_CSS_ABIERTO = """
<style>
.st-key-notif_pestana { right: min(370px, calc(100vw - 44px)); }
@media (min-width: 800px) { #warren-toast-stack { right: 420px !important; } }
</style>
"""


def _iconos_canales(canales_txt: str) -> str:
    """🌐 si salió en la web; 📱 si llegó al móvil, o 📵 si el móvil la rechazó (ntfy falló o llegó a su
    límite) y ningún reintento llegó."""
    canales = set(str(canales_txt or "").split(","))
    iconos = []
    if "navegador" in canales:
        iconos.append(_ICONO_CANAL["navegador"])
    if "movil" in canales:
        iconos.append(_ICONO_CANAL["movil"])
    elif historial.CANAL_SIN_MOVIL in canales:
        iconos.append("📵")
    return " ".join(iconos)


# Un aviso con más líneas que esto en su lista (p. ej. un resumen de señales) se muestra colapsado.
_LINEAS_SIN_COLAPSAR = 8
_LINEAS_VISIBLES = 6
# Encabezado de un grupo de activos: una línea corta que acaba en «:» (p. ej. «Terminadas en esta vela (2):»).
_RE_ENCABEZADO = re.compile(r"^[^\n]{3,80}:$")
_RE_GRUPO_EN_LINEA = re.compile(
    r"^(Terminadas en esta vela:|Ya no vigentes con estos ajustes:|Siguen vigentes, pero ya no se avisan:) (.+)$"
)


def _cuerpo(f: dict, activos_filtro) -> str:
    """Texto de la notificación, por bloques (separados por una línea en blanco). Un bloque puede
    empezar con un encabezado que agrupa activos («Terminadas en esta vela (2):»), que se resalta. Si
    un bloque tiene muchas líneas, se ven las primeras y el resto va en un desplegable, que se abre solo
    si contiene un activo filtrado. Si el aviso nombra varios activos, resalta los filtrados."""
    resaltar = len(f.get("activos") or []) >= 2 and bool(activos_filtro)
    patron = (
        "|".join(re.escape(html.escape(a)) for a in sorted(activos_filtro, key=len, reverse=True))
        if resaltar
        else ""
    )
    re_activo = re.compile(rf"(?<![\w.-])({patron})(?![\w.-])") if patron else None

    def _html(texto: str) -> str:
        t = html.escape(texto)
        return re_activo.sub(r"<mark><b>\1</b></mark>", t) if re_activo else t

    bloques: list[list[str]] = [[]]
    for linea in str(f["mensaje"]).split("\n"):
        if linea.strip():
            bloques[-1].append(linea)
        elif bloques[-1]:
            bloques.append([])
    partes = []
    for bloque in (b for b in bloques if b):
        html_bloque = ""
        lineas = bloque
        if len(bloque) > 1 and _RE_ENCABEZADO.match(bloque[0]):
            html_bloque += f'<span class="notif-grupo">{_html(bloque[0])}</span>'
            lineas = bloque[1:]
        elif _RE_GRUPO_EN_LINEA.match(bloque[0]):
            # Formato antiguo: «Grupo: A, B, C» en una sola línea.
            m = _RE_GRUPO_EN_LINEA.match(bloque[0])
            html_bloque += f'<span class="notif-grupo">{_html(m.group(1))}</span>'
            lineas = [m.group(2), *bloque[1:]]
        if len(lineas) <= _LINEAS_SIN_COLAPSAR:
            html_bloque += _html("\n".join(lineas))
        else:
            visibles, ocultas = lineas[:_LINEAS_VISIBLES], lineas[_LINEAS_VISIBLES:]
            # Filtrando por un activo que está entre las ocultas: se abre solo.
            abierto = bool(re_activo and re_activo.search(html.escape("\n".join(ocultas))))
            html_bloque += (
                _html("\n".join(visibles))
                + f'<details class="notif-mas"{" open" if abierto else ""}><summary>'
                f'<span class="ver-mas">▾ Ver {len(ocultas)} más</span><span class="ver-menos">▴ Ver menos</span>'
                f"</summary>{_html(chr(10).join(ocultas))}</details>"
            )
        partes.append(f'<div class="notif-bloque">{html_bloque}</div>')
    return "".join(partes)


def _hora(creada: float) -> str:
    momento = datetime.fromtimestamp(creada, _TZ_NY)
    if momento.date() == datetime.now(_TZ_NY).date():
        return f"Hoy {momento:%H:%M} NY"
    return f"{momento:%d/%m/%Y %H:%M} NY"


def _alternar() -> None:
    ss = st.session_state
    ss["_notif_abierto"] = not ss.get("_notif_abierto", False)
    if ss["_notif_abierto"]:
        ss["_notif_visto_al_abrir"] = historial.resumen()["visto"]
        ss["_notif_limite"] = _POR_PAGINA


def _ver_mas() -> None:
    st.session_state["_notif_limite"] = st.session_state.get("_notif_limite", _POR_PAGINA) + _POR_PAGINA


def _quitar_filtros() -> None:
    st.session_state["_notif_filtros"] = {"tipos": [], "marcos": [], "activos": [], "fecha": "Todas"}


def _tomar_filtro(campo: str) -> None:
    ss = st.session_state
    ss["_notif_filtros"] = {**ss["_notif_filtros"], campo: ss.get(f"ui_notif_{campo}")}
    ss["_notif_limite"] = _POR_PAGINA


def _render_filtros(filas: list[dict]) -> list[dict]:
    """Filtros por tipo, activo y fecha. La elección vive en `_notif_filtros`: se conserva al cerrar el panel
    y se olvida al recargar la página, para no ocultar avisos por un filtro olvidado."""
    ss = st.session_state
    if "_notif_filtros" not in ss:
        _quitar_filtros()
    f = ss["_notif_filtros"]
    f.setdefault("marcos", [])

    ss["ui_notif_tipos"] = list(f["tipos"] or [])
    st.pills(
        "Tipo:",
        options=list(historial.TIPOS),
        selection_mode="multi",
        key="ui_notif_tipos",
        on_change=_tomar_filtro,
        args=("tipos",),
    )
    ss["ui_notif_marcos"] = list(f["marcos"] or [])
    st.pills(
        "Marco temporal:",
        options=list(historial.MARCOS),
        selection_mode="multi",
        key="ui_notif_marcos",
        on_change=_tomar_filtro,
        args=("marcos",),
        help="Los avisos sin marco (SL/TP de posiciones) solo se ven sin este filtro.",
    )
    # Un activo elegido sigue en la lista aunque ya no le queden notificaciones.
    ss["ui_notif_activos"] = list(f["activos"] or [])
    st.multiselect(
        "Activo:",
        options=sorted({a for x in filas for a in (x.get("activos") or [])} | set(f["activos"] or [])),
        key="ui_notif_activos",
        placeholder="Todos",
        on_change=_tomar_filtro,
        args=("activos",),
    )
    ss["ui_notif_fecha"] = f["fecha"]
    st.radio(
        "Fecha:",
        options=list(historial.FECHAS),
        key="ui_notif_fecha",
        horizontal=True,
        on_change=_tomar_filtro,
        args=("fecha",),
    )
    return historial.filtrar(filas, f["tipos"], f["activos"], f["fecha"], marcos=f["marcos"])


@st.fragment(run_every=20)
def render_panel_notificaciones() -> None:
    """Es un fragmento: abrir, cerrar o borrar no vuelve a calcular el resto de la app."""
    ss = st.session_state
    abierto = bool(ss.get("_notif_abierto", False))
    if abierto:
        historial.marcar_vistas()
    # Último aviso que cuenta este dibujo: si después llegan más, la app se refresca (ver app.py).
    ss["_notif_panel_ultimo_id"] = historial.ultimo_id()
    datos = historial.resumen()

    st.html(_CSS + (_CSS_ABIERTO if abierto else ""))
    with st.container(key="notif_pestana"):
        nuevas = f" ({datos['nuevas']})" if datos["nuevas"] else ""
        st.button(
            "✕ Cerrar" if abierto else f"Notificaciones{nuevas}",
            key="btn_notif_pestana",
            on_click=_alternar,
        )
    if not abierto:
        return

    limite = int(ss.get("_notif_limite", _POR_PAGINA))
    todas = historial.listar()
    with st.container(key="notif_panel"):
        slot_titulo = st.empty()
        if not todas:
            slot_titulo.markdown("**🔔 Historial de notificaciones** (0)")
            st.caption("Todavía no hay notificaciones. Aquí aparecerán las que se envíen desde ahora.")
            return
        filas = _render_filtros(todas)
        filtros = ss["_notif_filtros"]
        filtrando = bool(
            filtros["tipos"] or filtros.get("marcos") or filtros["activos"] or filtros["fecha"] != "Todas"
        )
        cuenta = f"{len(filas)} de {len(todas)}" if filtrando else str(len(todas))
        slot_titulo.markdown(f"**🔔 Historial de notificaciones** ({cuenta})")
        if not filtrando:
            st.button(
                "🗑️ Borrar todas",
                key="btn_notif_borrar_todas",
                use_container_width=True,
                on_click=historial.borrar_hasta,
                args=(todas[0]["id"],),
            )
        else:
            col_borrar, col_quitar = st.columns(2, gap="small")
            col_borrar.button(
                f"🗑️ Borrar {'esta' if len(filas) == 1 else 'estas'} {len(filas)}",
                key="btn_notif_borrar_filtradas",
                use_container_width=True,
                disabled=not filas,
                on_click=historial.borrar,
                args=tuple(f["id"] for f in filas),
            )
            col_quitar.button(
                "Quitar filtros", key="btn_notif_quitar_filtros", use_container_width=True, on_click=_quitar_filtros
            )
            if not filas:
                st.caption("Ninguna notificación coincide con estos filtros.")
        visto = int(ss.get("_notif_visto_al_abrir", 0))
        for f in filas[:limite]:
            col_txt, col_x = st.columns([6, 1], gap="small")
            canales = _iconos_canales(f["canales"])
            nueva = '<span class="notif-nueva">● Nueva</span> · ' if f["id"] > visto else ""
            col_txt.html(
                f'<div class="notif-titulo">{html.escape(f["titulo"])}</div>'
                f'<div class="notif-cuerpo">{_cuerpo(f, filtros["activos"])}</div>'
                f'<div class="notif-hora">{nueva}{_hora(f["creada"])} · {canales}</div>'
            )
            col_x.button(
                "✕",
                key=f"btn_notif_borrar_{f['id']}",
                help="Borrar esta notificación",
                type="tertiary",
                on_click=historial.borrar,
                args=(f["id"],),
            )
        if len(filas) > limite:
            st.button("Ver más", key="btn_notif_mas", use_container_width=True, on_click=_ver_mas)
