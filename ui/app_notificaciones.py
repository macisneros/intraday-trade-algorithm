"""Coordinación de sincronización con motor.py y despacho de notificaciones desde la UI."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st

from nucleo import motor_estado
from nucleo.ciclo_vivo import avisar_movimientos, marcos_vigilados as _marcos_vigilados
from nucleo.coordinacion_motor import (
    construir_foto_config_motor,
    resolver_politica_notificaciones_ui,
)
from sync_scheduler import es_mercado_abierto_ny
from ui import retro_background
from ui.notifications_ntfy import NtfyNotifier


def resolver_tema_ntfy(params: dict) -> str:
    tema_secret = ""
    try:
        tema_secret = str(st.secrets.get("NTFY_TOPIC", ""))
    except Exception:
        tema_secret = ""
    return str(params.get("ntfy_tema") or tema_secret).strip()


def sincronizar_motor_segundo_plano(
    params: dict,
    tickers_perm_vivo,
    guardar_foto: bool = True,
    firma_eval: str | None = None,
    extra_tickers=None,
) -> bool:
    """Guarda la configuración para motor.py y devuelve si el motor está corriendo."""
    try:
        from ui.sidebar_presets import cambio_externo_sin_aplicar

        if guardar_foto and cambio_externo_sin_aplicar():
            # La app React cambió ajustes y esta sesión aún no los recargó: no se pisa la foto del motor.
            guardar_foto = False
        if guardar_foto:
            favoritos_ntfy = list(
                dict.fromkeys(
                    str(t).strip().upper()
                    for t in st.session_state.get(
                        "multiselect_favoritos_ejecucion",
                        st.session_state.get("favoritos_ejecucion", []),
                    )
                    if str(t).strip()
                )
            )
            foto = construir_foto_config_motor(
                params,
                estado_ui={
                    k: st.session_state[k]
                    for k in retro_background.CLAVES_ESTADO_EVALUADOR
                    if k in st.session_state
                },
                tickers_perm_vivo=tickers_perm_vivo,
                claves_suprimidas=st.session_state.get("_senales_suprimidas"),
                ntfy_tema=resolver_tema_ntfy(params),
                favoritos_ntfy=favoritos_ntfy,
                firma_eval=firma_eval,
                extra_tickers=extra_tickers,
                alertas_pausadas_ids=st.session_state.get("alertas_pausadas_ids", []),
                alerta_editando_id=st.session_state.get("alerta_editando_id"),
            )
            motor_estado.guardar_foto_config(foto)
        salud = motor_estado.salud_motor()
    except Exception:
        salud = {"activo": False, "sano": False, "motivo": ""}
    # Solo se le cede la grabación y el ntfy de señales si el motor está encendido Y funciona.
    activo = bool(salud.get("sano"))
    # Siempre se reserva el hueco en el sidebar (vacío si el motor no corre): el auto-refresco
    # (fragmento) no puede escribir en el sidebar en un sitio que la última ejecución completa
    # no ocupó, p. ej. si el motor arrancó después de cargar la página.
    hueco_motor = st.sidebar.empty()
    if activo:
        hueco_motor.caption(
            "🛰️ **Motor en segundo plano activo:** él graba las señales en vivo y envía las "
            "notificaciones ntfy de señales y posiciones, aunque cierres esta ventana."
        )
    elif salud.get("activo"):
        hueco_motor.warning(
            f"⚠️ **El motor está encendido pero {salud.get('motivo') or 'no funciona bien'}.** "
            "Mientras tanto esta ventana graba las señales y envía los avisos. Revisa `.motor/motor.log`."
        )
    return activo


def procesar_notificaciones(
    params: dict,
    marco_activo: str,
    datos_mtf: dict,
    cuadro_ind: pd.DataFrame,
    cuadro_est: pd.DataFrame,
    evaluaciones_pos: list[dict] | None = None,
    cierres_auto_pos: list[dict] | None = None,
    motor_vivo: bool = False,
    firma_eval: str | None = None,
) -> None:
    ntfy_activo = bool(params.get("ntfy_activo", True))
    ntfy_alertas_precio = bool(params.get("ntfy_alertas_precio", True))
    st.session_state["_notif_espejo_movil"] = False
    if not ntfy_activo and not ntfy_alertas_precio:
        return

    tema_ntfy = resolver_tema_ntfy(params)
    ntfy_alcance = str(params.get("ntfy_alcance", "General"))
    ntfy_tipo_senal = str(params.get("ntfy_tipo_senal", "Ambas"))
    ntfy_tickers_esp = params.get("ntfy_tickers_especificos", [])
    ntfy_reglas_tickers = params.get("ntfy_reglas_tickers", {})
    favoritos_actuales = list(
        dict.fromkeys(
            str(t).strip().upper()
            for t in st.session_state.get(
                "multiselect_favoritos_ejecucion",
                st.session_state.get("favoritos_ejecucion", []),
            )
            if str(t).strip()
        )
    )

    pol = resolver_politica_notificaciones_ui(params, motor_vivo=motor_vivo, tema_ntfy=tema_ntfy)
    espejo_movil = pol["espejo_movil"]
    st.session_state["_notif_espejo_movil"] = pol["notif_espejo_movil"]

    # Al móvil envía la interfaz solo si el motor no está; entonces usa el registro que comparte con él.
    # Al salir de ese modo se olvida la copia en memoria, para releer lo que el motor vaya enviando.
    posiciones_al_movil = pol["posiciones_al_movil"]
    if not posiciones_al_movil:
        st.session_state.pop("ntfy_posiciones_movil", None)

    notificador = NtfyNotifier(
        **(
            {"ruta_historial_posiciones": str(motor_estado.ruta_historial_posiciones_movil())}
            if posiciones_al_movil
            else {}
        ),
        tema=tema_ntfy,
        alcance=ntfy_alcance,
        favoritos=favoritos_actuales,
        tickers_especificos=ntfy_tickers_esp,
        tipo_senal=ntfy_tipo_senal,
        reglas_tickers=ntfy_reglas_tickers,
        alertar_senales=bool(params.get("ntfy_alertar_senales", True)),
        alertar_resumen=bool(params.get("ntfy_alertar_resumen", True)),
        alcances_avisos=params,
        registrar_historial=True,
        alertar_desaceleracion=bool(
            params.get("ntfy_alertar_desaceleracion", True)
            and params.get("deteccion_desaceleracion_activa", True)
        ),
        alertar_posiciones=bool(params.get("ntfy_alertar_posiciones", True)),
        aviso_divergencia=bool(
            params.get("ntfy_aviso_divergencia", False)
            and params.get("deteccion_divergencia_activa", True)
        ),
        modo_async=True,
        # Con el motor activo, él envía las señales por ntfy (la interfaz solo al navegador)
        ntfy_movil_senales=bool(params.get("ntfy_movil_senales", True)) and not motor_vivo,
        ntfy_movil_alertas=bool(params.get("ntfy_movil_alertas", True)),
        browser_senales=bool(params.get("browser_notif_senales", False)) and not espejo_movil,
        browser_sonido_senales=True,
        browser_alertas=bool(params.get("browser_notif_alertas", False)),
        browser_sonido_alertas=True,
    )

    if ntfy_alertas_precio:
        alertas_disparadas_ahora = notificador.procesar_alertas_precio(
            marco=marco_activo,
            datos_mtf=datos_mtf,
            cuadro_ind=cuadro_ind,
            params_guardar=params,
            # Con el motor activo, él las dispara aunque esta ventana esté cerrada; aquí solo se
            # pasan a «disparadas» las que ya envió.
            solo_conciliar=pol["solo_conciliar_alertas"],
        )

        if alertas_disparadas_ahora > 0:
            try:
                st.rerun(scope="app")
            except TypeError:
                st.rerun()

    if ntfy_activo:
        mercado_abierto_ahora = es_mercado_abierto_ny(
            datetime.now(ZoneInfo("America/New_York")),
            incluir_extendido=bool(params.get("horario_extendido", False)),
        )
        # Fuera del horario que ves (regular o extendido) no se avisa de señales, desaceleraciones ni
        # movimientos: se evalúa y se anota en silencio, así al abrir no llegan avisos atrasados.
        notificador.silencioso = not mercado_abierto_ahora
        # Sin el motor solo se puede vigilar el marco que se está viendo (el único que se calcula aquí).
        if marco_activo in _marcos_vigilados(params):
            notificador.procesar_cuadro(
                cuadro_est,
                marco=marco_activo,
                datos_mtf=datos_mtf,
                firma_eval=firma_eval,
                mercado_abierto=mercado_abierto_ahora,
            )
            # Resumen de señales vigentes: al cambiar ajustes, volver al marco, reactivar señales o abrir.
            notificador.enviar_resumen_si_toca(cuadro_est, marco_activo)
            # Avisos de la pestaña 4 (⚡ quiebre, 🔀 divergencia, 🐢 Impulso frenando) según sus casillas.
            try:
                notificador.procesar_avisos_pestana3(
                    cuadro_est,
                    marco=marco_activo,
                    datos_mtf=datos_mtf,
                )
            except Exception:
                pass
        # ⚡ Subidas y caídas fuertes (con sus propios activos y marcos).
        try:
            avisar_movimientos(notificador, params, datos_mtf)
        except Exception:
            pass
        notificador.silencioso = False
        # Al activar el navegador ya no se sueltan de golpe las señales vigentes: el móvil no las recibe.
        st.session_state.pop("_browser_notif_recien_activado", None)
        if evaluaciones_pos:
            notificador.procesar_posiciones_abiertas(
                evaluaciones_pos,
                marco=marco_activo,
                estado_key=(
                    "ntfy_posiciones_movil" if posiciones_al_movil else "ntfy_posiciones_enviadas"
                ),
            )
        if cierres_auto_pos:
            # Los cierres automáticos los hace esta ventana, no el motor: van al móvil desde aquí
            # (y el navegador los repite desde el historial, como el resto).
            if espejo_movil:
                notificador.ntfy_movil_senales = True
            notificador.procesar_cierres_automaticos_posiciones(
                cierres_auto_pos,
            )
