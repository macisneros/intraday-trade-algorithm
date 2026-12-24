"""Cambios de ajustes hechos fuera de Streamlit (API / app React), sin Streamlit.

Valida cada valor con los mismos límites que los controles de la barra lateral, lo guarda en el archivo
de configuración igual que Streamlit (los ajustes de stop y el R:R son propios de cada marco), pone al día
la foto que lee el motor (para que reevalúe en ~3 s) y deja una marca para que las sesiones de Streamlit
abiertas recarguen sus ajustes en lugar de pisar el cambio.

Este módulo NO importa streamlit ni ui/.
"""
from __future__ import annotations

import copy
import json
import re
import threading

from nucleo import alcance_sector, config_persistencia, config_por_marco, motor_estado

MARCOS = ("5m", "15m", "1h", "4h", "1D", "1W")

_LOCK = threading.Lock()


class ErrorCambios(ValueError):
    """Algún valor no es válido; `errores` tiene un mensaje por clave."""

    def __init__(self, errores: dict[str, str]):
        super().__init__("; ".join(f"{k}: {v}" for k, v in errores.items()))
        self.errores = errores


def _metodos_sl() -> tuple[str, ...]:
    from stop_loss_calculator import METODOS_SL_VALIDOS

    return tuple(METODOS_SL_VALIDOS)


# clave: (tipo, mínimo, máximo, paso u opciones). Mismos límites que los controles de Streamlit.
CAMPOS_COMPARTIDOS: dict[str, tuple] = {
    # ⚙️ Configuración
    "auto_refresh": ("bool",),
    "auto_guardar_config": ("bool",),
    "solo_velas_cerradas": ("bool",),
    "sync_buffer_seg": ("int", 5, 60, 1),
    "horario_extendido": ("bool",),
    "cache_precargada": ("bool",),
    "modo_interfaz": ("opcion", ("Avanzado", "Básico")),
    "periodo": ("opcion", ("5d", "10d", "1mo", "60d")),
    # 💼 Gestión de Riesgo (lo que es tuyo, no del marco)
    "gestion_riesgo_activa": ("bool",),
    "capital": ("float", 1.0, 5_000_000.0, None),  # una pérdida puede dejarlo en muy poco: siempre se puede corregir
    "riesgo_pct": ("float", 0.1, 15.0, None),  # en % como el control (0.5 = 0,5 %)
    "exposicion_max_pct": ("float", 10.0, 100.0, 1.0),
    "permitir_fraccionadas": ("bool",),
    "limite_perdida_diaria_activo": ("bool",),
    "limite_perdida_diaria_tipo": ("opcion", ("%", "$")),
    "limite_perdida_diaria_valor": ("float", 0.1, 1_000_000.0, None),
    "limite_perdidas_seguidas": ("int", 0, 20, 1),
    "limite_operaciones_dia": ("int", 0, 50, 1),
    "pausa_perdidas_seguidas": ("int", 0, 20, 1),
    "pausa_minutos": ("int", 5, 240, 1),
    "escalonar_con_probabilidad": ("bool",),
    "pct_riesgo_correlacionado": ("int", 0, 100, 1),
    "limite_perdida_incluir_flotante": ("bool",),
    # 🎯 Alertas de precio (interruptores compartidos)
    "ntfy_alertas_precio": ("bool",),
    "ntfy_movil_alertas": ("bool",),
    "browser_notif_alertas": ("bool",),
    "browser_sonido_alertas": ("bool",),
    # 📹 Registro de señales (configuración compartida)
    "grabar_senales": ("bool",),
    "grabar_vivo_alcance": ("opcion", ("Todos los activos", "Favoritos", "Activos específicos", "Por sector")),
    "grabar_direccion": ("opcion", ("Ambos", "Compras", "Ventas")),
    "grabar_retro_alcance": ("opcion", ("Todos los activos", "Favoritos", "Activos específicos", "Por sector")),
    # 🗺️ Filtros de Mapas de calor
    "filtro_filas_modo": ("opcion", ("Todos los activos", "Solo favoritos", "Activos en específico", "Por sector")),
    "hm_filtro_estados_activo": ("bool",),
    "hm_orden_metricas": (
        "opcion",
        (
            "Sin ordenamiento",
            "Mayor cantidad de métricas en verde",
            "Menor cantidad de métricas en verde",
            "Mayor cantidad de métricas en rojo",
            "Menor cantidad de métricas en rojo",
            "Mayor cantidad de métricas en gris",
            "Menor cantidad de métricas en gris",
        ),
    ),
}

CLAVES_VISTAS = (
    "ticker",
    "contexto",
    "mtf",
    "estructura",
    "gestion_riesgo",
    "volumen",
    "veredicto",
    "metricas",
    "ocultar_cuadro_ejecucion",
    "ocultar_favoritos",
)

# Stop Loss y R:R: propios de cada marco (nucleo.config_por_marco.CLAVES_STOP).
CAMPOS_STOP: dict[str, tuple] = {
    "ratio_rr": ("float", 0.5, 10.0, 0.5),
    "metodo_sl": ("metodo_sl",),
    "mult_atr_sl": ("float", 0.25, 6.0, None),
    "piso_sl_pct": ("float", 0.0, 10_000.0, None),
    "tipo_piso_sl": ("opcion", ("%", "$")),
    "sl_pct_fijo": ("float", 0.05, 10.0, None),
    "lookback_estructura_sl": ("int", 5, 100, 1),
    "mult_rango_sl": ("float", 0.25, 4.0, None),
    "delta_sl_valor": ("float", 0.0, 10_000.0, None),
    "tipo_delta_sl": ("opcion", ("%", "$")),
}

# (valor, su unidad, máximo cuando la unidad es «%»): un tope diario del 500 % no saltaría nunca.
_MAXIMOS_EN_PCT = (
    ("limite_perdida_diaria_valor", "limite_perdida_diaria_tipo", 100.0),
    ("piso_sl_pct", "tipo_piso_sl", 50.0),
    ("delta_sl_valor", "tipo_delta_sl", 50.0),
)

_REGEX_TICKER = re.compile(r"^[A-Z0-9][A-Z0-9.\-=^]{0,14}$")


def _validar_valor(clave: str, spec: tuple, valor):
    tipo = spec[0]
    if tipo == "bool":
        if not isinstance(valor, bool):
            raise ValueError("debe ser verdadero o falso")
        return valor
    if tipo == "opcion":
        if valor not in spec[1]:
            raise ValueError(f"valores válidos: {', '.join(spec[1])}")
        return valor
    if tipo == "metodo_sl":
        if valor not in _metodos_sl():
            raise ValueError("método de Stop Loss desconocido")
        return valor
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise ValueError("debe ser un número")
    num = float(valor)
    if num != num or num in (float("inf"), float("-inf")):
        raise ValueError("debe ser un número finito")
    _, minimo, maximo, paso = spec
    if num < minimo - 1e-9 or num > maximo + 1e-9:
        raise ValueError(f"debe estar entre {minimo:,.10g} y {maximo:,.10g}")
    if paso:
        pasos = (num - minimo) / paso
        if abs(pasos - round(pasos)) > 1e-6:
            raise ValueError(f"debe ir en pasos de {paso:g}")
    if tipo == "int":
        if abs(num - round(num)) > 1e-9:
            raise ValueError("debe ser un número entero")
        return int(round(num))
    return round(num, 6)


def normalizar_tickers(raw) -> list[str]:
    """Lista de tickers en mayúsculas, sin repetidos ni vacíos, en el orden dado. Vacía: el Radar se queda sin activos."""
    if not isinstance(raw, (list, tuple)):
        raise ErrorCambios({"tickers": "debe ser una lista"})
    vistos: list[str] = []
    malos = []
    for t in raw:
        tk = str(t or "").strip().upper()
        if not tk:
            continue
        if not _REGEX_TICKER.match(tk):
            malos.append(tk)
            continue
        if tk not in vistos:
            vistos.append(tk)
    if malos:
        raise ErrorCambios({"tickers": f"formato inválido: {', '.join(malos)}"})
    return vistos


def _normalizar_tickers_opcionales(clave: str, raw) -> list[str]:
    if not isinstance(raw, (list, tuple)):
        raise ErrorCambios({clave: "debe ser una lista"})
    vistos: list[str] = []
    malos = []
    for t in raw:
        tk = str(t or "").strip().upper()
        if not tk:
            continue
        if not _REGEX_TICKER.match(tk):
            malos.append(tk)
            continue
        if tk not in vistos:
            vistos.append(tk)
    if malos:
        raise ErrorCambios({clave: f"formato inválido: {', '.join(malos)}"})
    return vistos


def _validar_vistas(raw) -> dict[str, bool]:
    if not isinstance(raw, dict):
        raise ValueError("debe ser un objeto de vistas")
    salida: dict[str, bool] = {}
    for k, v in raw.items():
        if k not in CLAVES_VISTAS:
            raise ValueError(f"vista desconocida: {k}")
        if not isinstance(v, bool):
            raise ValueError(f"{k}: debe ser verdadero o falso")
        salida[k] = v
    return salida


def validar_cambios(compartidos: dict | None, stop: dict | None, marco_stop: str | None) -> tuple[dict, dict]:
    """Valida y normaliza. Lanza ErrorCambios con un mensaje por clave si algo no es válido."""
    errores: dict[str, str] = {}
    ok_comp: dict = {}
    ok_stop: dict = {}
    from nucleo import ajustes_notificaciones, contexto_macro

    macro = {k: v for k, v in (compartidos or {}).items() if k in contexto_macro.CLAVES}
    if macro:
        ok_macro, err_macro = contexto_macro.validar(macro, config_persistencia.cargar_configuracion())
        ok_comp.update(ok_macro)
        errores.update(err_macro)
    notif_gen = {k: v for k, v in (compartidos or {}).items() if k in ajustes_notificaciones.CLAVES_GENERALES}
    if notif_gen:
        ok_ng, err_ng = ajustes_notificaciones.validar_generales(notif_gen)
        ok_comp.update(ok_ng)
        errores.update(err_ng)
    for k, v in (compartidos or {}).items():
        if k in contexto_macro.CLAVES or k in ajustes_notificaciones.CLAVES_GENERALES:
            continue
        if k == "tickers":
            try:
                ok_comp["tickers"] = normalizar_tickers(v)
            except ErrorCambios as e:
                errores.update(e.errores)
            continue
        if k in ("grabar_vivo_tickers", "grabar_retro_tickers", "favoritos_ejecucion", "filtro_filas_especificos"):
            try:
                ok_comp[k] = _normalizar_tickers_opcionales(k, v)
            except ErrorCambios as e:
                errores.update(e.errores)
            continue
        if k in ("grabar_vivo_sectores", "grabar_retro_sectores", "filtro_filas_sectores"):
            try:
                ok_comp[k] = alcance_sector.validar(v)
            except ValueError as e:
                errores[k] = str(e)
            continue
        if k == "hm_subconjuntos_estados":
            from nucleo.esquema_heatmaps_macro import normalizar_subconjuntos_hm

            ok_comp[k] = normalizar_subconjuntos_hm(v)
            continue
        if k == "vistas":
            try:
                ok_comp["vistas"] = _validar_vistas(v)
            except ValueError as e:
                errores["vistas"] = str(e)
            continue
        if k.startswith("tc_"):
            from nucleo.esquema_tablas import CLAVE_CFG_A_TABLA_KEY, normalizar_estado_menu_tabla

            if k not in CLAVE_CFG_A_TABLA_KEY:
                errores[k] = "tabla desconocida"
            else:
                ok_comp[k] = normalizar_estado_menu_tabla(v)
            continue
        spec = CAMPOS_COMPARTIDOS.get(k)
        if spec is None:
            errores[k] = "este ajuste no se puede cambiar desde aquí"
            continue
        try:
            ok_comp[k] = _validar_valor(k, spec, v)
        except ValueError as e:
            errores[k] = str(e)
    if stop:
        if marco_stop not in MARCOS:
            errores["marco"] = f"marco inválido; valores válidos: {', '.join(MARCOS)}"
        for k, v in stop.items():
            spec = CAMPOS_STOP.get(k)
            if spec is None:
                errores[k] = "este ajuste no es del stop del marco"
                continue
            try:
                ok_stop[k] = _validar_valor(k, spec, v)
            except ValueError as e:
                errores[k] = str(e)
    _revisar_maximos_en_pct(ok_comp, ok_stop, marco_stop, errores)
    if errores:
        raise ErrorCambios(errores)
    return ok_comp, ok_stop


def _revisar_maximos_en_pct(comp: dict, stop: dict, marco_stop: str | None, errores: dict[str, str]) -> None:
    """El máximo de un valor con unidad depende de ella, y puede llegar solo uno de los dos: el otro es el guardado."""
    cfg: dict | None = None
    for valor, unidad, maximo in _MAXIMOS_EN_PCT:
        cambios = stop if valor in CAMPOS_STOP else comp
        if valor not in cambios and unidad not in cambios:
            continue
        if cfg is None:
            cfg = config_persistencia.cargar_configuracion()
        guardado = cfg
        if cambios is stop:
            guardado = {**cfg, **config_por_marco.normalizar(cfg.get(config_por_marco.CLAVE_CFG)).get(str(marco_stop), {})}
        juntos = {**guardado, **cambios}
        if juntos.get(unidad) == "%" and float(juntos.get(valor) or 0.0) > maximo + 1e-9:
            errores[valor] = f"en % no puede pasar de {maximo:g}"


def _completar_stop(valores: dict, base: dict) -> dict:
    """Valores derivados que Streamlit guarda junto al stop (piso_sl_valor, delta_sl_pct)."""
    v = dict(valores)
    if "piso_sl_pct" in v:
        v["piso_sl_valor"] = v["piso_sl_pct"]
    if "delta_sl_valor" in v or "tipo_delta_sl" in v:
        delta = float(v.get("delta_sl_valor", base.get("delta_sl_valor", 0.0)) or 0.0)
        tipo = str(v.get("tipo_delta_sl", base.get("tipo_delta_sl", "%")) or "%")
        v["delta_sl_pct"] = delta if tipo == "%" else 0.0
    return v


def _aplicar_stop_a_config(cfg: dict, marco: str, stop: dict, *, marco_vigente: str) -> None:
    """Pone el stop de `marco` donde Streamlit lo guarda: su entrada por marco, la del motor y, si es el
    marco que se está viendo, también los valores de primer nivel."""
    if marco == marco_vigente:
        from nucleo import ajustes_avanzados

        ajustes_avanzados.fijar_otros_marcos(cfg, marco_vigente)
    por_marco = config_por_marco.normalizar(cfg.get(config_por_marco.CLAVE_CFG))
    if marco not in por_marco:
        # Sin entrada propia aún: parte de los valores actuales (como hace Streamlit la primera vez).
        por_marco[marco] = {k: copy.deepcopy(cfg[k]) for k in config_por_marco.CLAVES_POR_MARCO if k in cfg}
    valores = _completar_stop(stop, {**cfg, **por_marco[marco]})
    por_marco[marco].update(copy.deepcopy(valores))
    cfg[config_por_marco.CLAVE_CFG] = por_marco

    ev = config_por_marco.normalizar_eval(cfg.get(config_por_marco.CLAVE_EVAL))
    if marco in ev:
        ev[marco]["params"].update(copy.deepcopy(valores))
        cfg[config_por_marco.CLAVE_EVAL] = ev
    if marco == marco_vigente:
        cfg.update(copy.deepcopy(valores))


def _firma_eval_nueva(params_antes: dict, params_despues: dict, firma_antes):
    """La firma de evaluación solo cambia si cambió algo que cuenta para evaluar (como en Streamlit)."""
    from nucleo import eventos_macro
    from nucleo.firmas_eval import CLAVES_IGNORAR_EVAL

    def _snap(p):
        return {k: v for k, v in eventos_macro.para_firma(p).items() if k not in CLAVES_IGNORAR_EVAL}

    a = json.dumps(_snap(params_antes), sort_keys=True, default=str)
    b = json.dumps(_snap(params_despues), sort_keys=True, default=str)
    if a == b:
        return firma_antes
    return b


def _tickers_permitidos_vivo(params: dict) -> list[str] | None:
    """Resuelve los activos permitidos para grabación en vivo (None = todos, lista = filtro activo)."""
    from signal_history import SignalHistoryManager

    perm = SignalHistoryManager.resolver_tickers_permitidos_grabacion(
        str(params.get("grabar_vivo_alcance", "Todos los activos") or "Todos los activos"),
        tickers_especificos=params.get("grabar_vivo_tickers") or [],
        favoritos=params.get("favoritos_ejecucion") or [],
        sectores=params.get("grabar_vivo_sectores"),
        radar=params.get("tickers"),
    )
    return None if perm is None else sorted(perm)


def _actualizar_foto_motor(
    comp: dict,
    marco_stop: str | None,
    stop: dict,
    avanzados: dict | None = None,
    marco_avanzados: str | None = None,
    notificaciones: dict | None = None,
    marco_notificaciones: str | None = None,
) -> bool:
    """Pone los cambios en la foto que lee el motor. False si aún no existe (la interfaz nunca se abrió)."""
    foto = motor_estado.leer_foto_config()
    if not isinstance(foto, dict) or not isinstance(foto.get("params"), dict):
        return False
    params = copy.deepcopy(foto["params"])
    antes = copy.deepcopy(params)
    for k, v in comp.items():
        if k == "riesgo_pct":
            # En la foto (como en params de Streamlit) el riesgo va en tanto por uno.
            params["riesgo_pct"] = float(v) / 100.0
            params["riesgo_pct_ui"] = float(v)
        elif k == "vistas":
            params["vistas"] = {**(params.get("vistas") if isinstance(params.get("vistas"), dict) else {}), **v}
        elif k == "ntfy_mov_pct":
            actual_pct = params.get("ntfy_mov_pct") if isinstance(params.get("ntfy_mov_pct"), dict) else {}
            params["ntfy_mov_pct"] = {**actual_pct, **v}
        else:
            params[k] = copy.deepcopy(v)
    if stop and marco_stop:
        _aplicar_stop_a_config(params, marco_stop, stop, marco_vigente=str(params.get("marco", "")))
    foto = dict(foto)
    if "favoritos_ejecucion" in comp:
        foto["favoritos_ntfy"] = list(comp["favoritos_ejecucion"])
    if any(k in comp for k in ("grabar_senales", "grabar_vivo_alcance", "grabar_vivo_tickers", "grabar_vivo_sectores", "favoritos_ejecucion", "tickers")):
        foto["tickers_permitidos_vivo"] = _tickers_permitidos_vivo(params)
    if comp.get("grabar_senales") is True and not bool(antes.get("grabar_senales", False)):
        foto["claves_suprimidas"] = set()
    if avanzados and marco_avanzados:
        from nucleo import ajustes_avanzados

        vigente = str(params.get("marco", ""))
        elegidos = ajustes_avanzados.aplicar_a_config(
            params, marco_avanzados, avanzados, marco_vigente=vigente, foto=True
        )
        if marco_avanzados == vigente:
            # Ponderación y búsqueda en 1D: el evaluador las lee del estado de la interfaz.
            foto["estado_ui"] = {**dict(foto.get("estado_ui") or {}), **ajustes_avanzados.estado_ui(elegidos)}
    if "ntfy_marcos_vigilados" in comp:
        from nucleo import ajustes_notificaciones

        ajustes_notificaciones.fijar_marcos_vigilados(params)
    if notificaciones and marco_notificaciones:
        from nucleo import ajustes_notificaciones

        ajustes_notificaciones.aplicar_a_config(
            params, marco_notificaciones, notificaciones, marco_vigente=str(params.get("marco", ""))
        )
    elif "ntfy_marcos_vigilados" in comp:
        from nucleo import ajustes_notificaciones

        ajustes_notificaciones.recomputar_mov_marcos(params)
    foto["params"] = params
    foto["firma_eval"] = _firma_eval_nueva(antes, params, foto.get("firma_eval"))
    motor_estado.guardar_foto_config(foto)
    return True


def aplicar_cambios(
    compartidos: dict | None = None,
    stop: dict | None = None,
    marco_stop: str | None = None,
    avanzados: dict | None = None,
    marco_avanzados: str | None = None,
    notificaciones: dict | None = None,
    marco_notificaciones: str | None = None,
) -> dict:
    """Valida, guarda en el archivo de configuración, avisa al motor y a Streamlit. Devuelve un resumen.

    Lanza ErrorCambios si algún valor no es válido (en ese caso no se guarda nada).
    """
    from nucleo import ajustes_avanzados, ajustes_notificaciones

    errores: dict[str, str] = {}
    try:
        comp, stp = validar_cambios(compartidos, stop, marco_stop)
    except ErrorCambios as e:
        errores.update(e.errores)
        comp, stp = {}, {}
    avz: dict = {}
    if avanzados:
        if marco_avanzados not in MARCOS:
            errores["marco_avanzados"] = f"marco inválido; valores válidos: {', '.join(MARCOS)}"
        try:
            avz = ajustes_avanzados.validar(avanzados)
        except ajustes_avanzados.ErrorAvanzados as e:
            errores.update(e.errores)
    ntf: dict = {}
    if notificaciones:
        if marco_notificaciones not in MARCOS:
            errores["marco_notificaciones"] = f"marco inválido; valores válidos: {', '.join(MARCOS)}"
        try:
            ntf = ajustes_notificaciones.validar_marco(notificaciones)
        except ajustes_notificaciones.ErrorNotificaciones as e:
            errores.update(e.errores)
    if errores:
        raise ErrorCambios(errores)
    if not comp and not stp and not avz and not ntf:
        return {"guardado": False, "claves": [], "motor_avisado": False}
    with _LOCK:
        cfg = config_persistencia.cargar_configuracion()
        if "tickers" in comp:
            # Lo que sale del Radar deja de ser favorito: si no, al volver a agregarlo reaparecería marcado.
            quedan, estaban = set(comp["tickers"]), set(cfg.get("tickers") or [])
            favoritos = list(cfg.get("favoritos_ejecucion") or [])
            nuevos = [t for t in comp.get("favoritos_ejecucion", [f for f in favoritos if f in estaban]) if t in quedan]
            if nuevos != favoritos or "favoritos_ejecucion" in comp:
                comp["favoritos_ejecucion"] = nuevos
        # Básico ⇄ Avanzado: cada modo guarda su propio «Estilo» (nucleo/perfiles_modo.py); activos, marco,
        # dinero y avisos son comunes a los dos.
        if "modo_interfaz" in comp:
            from nucleo import perfiles_modo

            if perfiles_modo.cambiar_modo(cfg, str(comp.pop("modo_interfaz")), _cargar_marco_en_cfg):
                for k, v in comp.items():
                    cfg[k] = copy.deepcopy(v)
                config_persistencia.guardar_configuracion(cfg)
                foto = motor_estado.leer_foto_config()
                motor_avisado = isinstance(foto, dict) and isinstance(foto.get("params"), dict)
                if motor_avisado:
                    motor_estado.guardar_foto_config(foto_desde_config(cfg, foto))
                motor_estado.marcar_config_externa("api")
                return {"guardado": True, "claves": sorted(["modo_interfaz", *comp]), "motor_avisado": bool(motor_avisado)}
        if avz:
            from nucleo import perfiles_modo

            if (
                cfg.get("modo_interfaz") == "Básico"
                and marco_avanzados in perfiles_modo.marcos_con_avanzado(cfg)
                and any(k in perfiles_modo.CLAVES_ESTILO for k in avz)
            ):
                raise ErrorCambios(
                    {"estilo": f"{marco_avanzados} usa la configuración del modo avanzado; desactívala para elegir un estilo"}
                )
        if "eventos_macro" in comp:
            from nucleo import calendario_macro

            calendario_macro.anotar_quitados(cfg.get("eventos_macro"), comp["eventos_macro"])
        for k, v in comp.items():
            if k == "vistas":
                base_vistas = cfg.get("vistas") if isinstance(cfg.get("vistas"), dict) else {}
                cfg["vistas"] = {**base_vistas, **v}
            elif k == "ntfy_mov_pct":
                base_pct = cfg.get("ntfy_mov_pct") if isinstance(cfg.get("ntfy_mov_pct"), dict) else {}
                cfg["ntfy_mov_pct"] = {**base_pct, **v}
            else:
                cfg[k] = copy.deepcopy(v)
        if stp:
            _aplicar_stop_a_config(cfg, str(marco_stop), stp, marco_vigente=str(cfg.get("marco", "")))
        if avz:
            ajustes_avanzados.aplicar_a_config(cfg, str(marco_avanzados), avz, marco_vigente=str(cfg.get("marco", "")))
        if "ntfy_marcos_vigilados" in comp:
            ajustes_notificaciones.fijar_marcos_vigilados(cfg)
        if ntf:
            ajustes_notificaciones.aplicar_a_config(
                cfg, str(marco_notificaciones), ntf, marco_vigente=str(cfg.get("marco", ""))
            )
        elif "ntfy_marcos_vigilados" in comp:
            ajustes_notificaciones.recomputar_mov_marcos(cfg)
        config_persistencia.guardar_configuracion(cfg)
        motor_avisado = _actualizar_foto_motor(
            comp, marco_stop, stp, avz, marco_avanzados, ntf, marco_notificaciones
        )
        motor_estado.marcar_config_externa("api")
    return {
        "guardado": True,
        "claves": sorted([*comp, *stp, *avz, *ntf]),
        "motor_avisado": motor_avisado,
    }


def copiar_ajustes_entre_marcos(origen: str, destino: str) -> dict:
    """Copia Stop Loss/R:R, Ajustes Avanzados y Notificaciones de un marco a otro."""
    from nucleo import ajustes_avanzados, ajustes_notificaciones

    if origen not in MARCOS or destino not in MARCOS:
        raise ValueError(f"Marcos inválidos; valores válidos: {', '.join(MARCOS)}")
    if origen == destino:
        raise ValueError("El marco origen y destino deben ser distintos.")

    with _LOCK:
        cfg = config_persistencia.cargar_configuracion()
        vigente = str(cfg.get("marco", "5m") or "5m")

        por_m = config_por_marco.normalizar(cfg.get("config_por_marco"))
        bloque_o = por_m.get(origen) if isinstance(por_m.get(origen), dict) else {}
        stp = {k: copy.deepcopy(bloque_o.get(k, cfg.get(k))) for k in config_por_marco.CLAVES_STOP if k in bloque_o or k in cfg}
        avz = ajustes_avanzados.valores_de_marco(cfg, origen)
        ntf = ajustes_notificaciones.valores_de_marco(cfg, origen)

        if stp:
            _aplicar_stop_a_config(cfg, destino, stp, marco_vigente=vigente)
        if avz:
            ajustes_avanzados.aplicar_a_config(cfg, destino, avz, marco_vigente=vigente)
        if ntf:
            ajustes_notificaciones.aplicar_a_config(cfg, destino, ntf, marco_vigente=vigente)

        comp_copia: dict = {}
        mov_pct = cfg.get("ntfy_mov_pct") if isinstance(cfg.get("ntfy_mov_pct"), dict) else {}
        if origen in mov_pct:
            mov_pct = dict(mov_pct)
            mov_pct[destino] = mov_pct[origen]
            cfg["ntfy_mov_pct"] = mov_pct
            comp_copia["ntfy_mov_pct"] = mov_pct

        config_persistencia.guardar_configuracion(cfg)
        motor_avisado = _actualizar_foto_motor(comp_copia, destino, stp, avz, destino, ntf, destino)
        motor_estado.marcar_config_externa("api")

    return {
        "ok": True,
        "origen": origen,
        "destino": destino,
        "motor_avisado": motor_avisado,
        "mensaje": f"✅ Ajustes de {origen} copiados a {destino}.",
    }


def _guardar_eval_de_marco(cfg: dict, marco: str) -> None:
    """`eval_por_marco[marco]` con los ajustes de evaluación del primer nivel (el marco vigente), en el
    formato que entrega la barra lateral (como `ui/config_por_marco` al guardar el marco que se ve)."""
    from nucleo import ajustes_avanzados

    tmp = copy.deepcopy(cfg)
    elegidos = ajustes_avanzados.aplicar_a_config(tmp, marco, {}, marco_vigente=marco, foto=True)
    ev = config_por_marco.normalizar_eval(cfg.get(config_por_marco.CLAVE_EVAL))
    ev[marco] = {
        "params": {k: copy.deepcopy(v) for k, v in tmp.items() if config_por_marco.es_clave_eval(k)},
        "estado_ui": ajustes_avanzados.estado_ui(elegidos),
    }
    cfg[config_por_marco.CLAVE_EVAL] = ev


def cambiar_marco_vigente(nuevo: str) -> dict:
    """⏱️ Marco Temporal Global: lo guarda y carga los ajustes propios de ese marco (como Streamlit al
    cambiar el selector): stop y R:R, 🔧 Ajustes Avanzados y 🔔 Notificaciones del marco pasan al primer
    nivel. Antes guarda los del marco anterior en su entrada si aún no la tenía, para no perderlos."""
    nuevo = str(nuevo or "").strip()
    if nuevo not in MARCOS:
        raise ValueError(f"marco inválido; valores válidos: {', '.join(MARCOS)}")
    with _LOCK:
        cfg = config_persistencia.cargar_configuracion()
        previo = str(cfg.get("marco", "") or "")
        if previo == nuevo:
            return {"ok": True, "marco": nuevo, "cambiado": False, "motor_avisado": False}
        _cargar_marco_en_cfg(cfg, nuevo)

        config_persistencia.guardar_configuracion(cfg)
        foto = motor_estado.leer_foto_config()
        motor_avisado = isinstance(foto, dict) and isinstance(foto.get("params"), dict)
        if motor_avisado:
            motor_estado.guardar_foto_config(foto_desde_config(cfg, foto))
        motor_estado.marcar_config_externa("api")
    return {"ok": True, "marco": nuevo, "cambiado": True, "motor_avisado": bool(motor_avisado)}


def usar_avanzado_en_basico(marco: str, activo: bool) -> dict:
    """Modo básico: usar en `marco` los filtros del modo avanzado (o volver al «Estilo» que tenía)."""
    from nucleo import perfiles_modo

    with _LOCK:
        cfg = config_persistencia.cargar_configuracion()
        cambiado = perfiles_modo.usar_avanzado_en_marco(cfg, marco, activo)
        motor_avisado = False
        if cambiado:
            config_persistencia.guardar_configuracion(cfg)
            foto = motor_estado.leer_foto_config()
            motor_avisado = isinstance(foto, dict) and isinstance(foto.get("params"), dict)
            if motor_avisado:
                motor_estado.guardar_foto_config(foto_desde_config(cfg, foto))
            motor_estado.marcar_config_externa("api")
    return {"guardado": cambiado, "claves": ["basico_marcos_avanzado"] if cambiado else [], "motor_avisado": motor_avisado}


def _cargar_marco_en_cfg(cfg: dict, nuevo: str) -> None:
    """Pone `nuevo` como marco vigente en `cfg` y carga al primer nivel sus ajustes propios."""
    from nucleo import ajustes_notificaciones

    ajustes_notificaciones.fijar_marcos_vigilados(cfg)
    previo = str(cfg.get("marco", "") or "")
    por_marco = config_por_marco.normalizar(cfg.get(config_por_marco.CLAVE_CFG))
    por_ntfy = config_por_marco.normalizar_ntfy(cfg.get(config_por_marco.CLAVE_NTFY))
    actuales = {k: copy.deepcopy(cfg[k]) for k in config_por_marco.CLAVES_POR_MARCO if k in cfg}
    ntfy_actuales = {k: copy.deepcopy(cfg[k]) for k in config_por_marco.CLAVES_NTFY_MARCO if k in cfg}
    if previo in MARCOS:
        por_marco.setdefault(previo, copy.deepcopy(actuales))
        por_ntfy.setdefault(previo, copy.deepcopy(ntfy_actuales))
        # Como Streamlit al dejar un marco: el motor guarda con qué ajustes evaluarlo, para seguir
        # vigilándolo en 🔔 Notificaciones aunque ya no sea el que se ve.
        _guardar_eval_de_marco(cfg, previo)
    # Un marco sin ajustes propios empieza con los actuales (igual que la primera vez en Streamlit).
    por_marco.setdefault(nuevo, copy.deepcopy(actuales))
    por_ntfy.setdefault(nuevo, copy.deepcopy(ntfy_actuales))
    cfg.update(copy.deepcopy(por_marco[nuevo]))
    cfg.update(copy.deepcopy(por_ntfy[nuevo]))
    cfg[config_por_marco.CLAVE_CFG] = por_marco
    cfg[config_por_marco.CLAVE_NTFY] = por_ntfy
    cfg["marco"] = nuevo


def sumar_al_capital(delta: float) -> tuple[float, float]:
    """💰 Suma (o resta) el resultado de un cierre al capital de 💼 Gestión de Riesgo. Devuelve (antes, después).

    No pasa por los límites del control: una pérdida puede dejarlo por debajo del mínimo que se puede escribir."""
    with _LOCK:
        antes = float(config_persistencia.cargar_configuracion().get("capital") or 0.0)
        despues = max(1.0, round(antes + float(delta), 2))
        config_persistencia.guardar_claves({"capital": despues})
        _actualizar_foto_motor({"capital": despues}, None, {})
        motor_estado.marcar_config_externa("api")
    return antes, despues


def foto_desde_config(cfg: dict, foto: dict) -> dict:
    """Foto del motor para una configuración completa del archivo (restablecer o deshacer un Chunckie).

    El archivo guarda los 🔧 Ajustes Avanzados como los eligió el usuario; la foto lleva los valores que
    entrega la barra lateral (efectivos) y el `estado_ui` de ponderación y búsqueda en 1D, que el evaluador lee
    antes que `params`. Sin esto el motor seguiría evaluando con interruptores o pesos de antes.
    """
    from nucleo import ajustes_avanzados

    params_n = copy.deepcopy(cfg)
    if "riesgo_pct" in params_n:
        r_ui = float(params_n["riesgo_pct"])
        params_n["riesgo_pct_ui"] = r_ui
        params_n["riesgo_pct"] = r_ui / 100.0
    foto_n = dict(foto)
    vigente = str(params_n.get("marco", "") or "")
    if vigente in MARCOS:
        elegidos = ajustes_avanzados.aplicar_a_config(params_n, vigente, {}, marco_vigente=vigente, foto=True)
        foto_n["estado_ui"] = {**dict(foto.get("estado_ui") or {}), **ajustes_avanzados.estado_ui(elegidos)}
    if isinstance(params_n.get("favoritos_ejecucion"), list):
        foto_n["favoritos_ntfy"] = list(params_n["favoritos_ejecucion"])
    foto_n["tickers_permitidos_vivo"] = _tickers_permitidos_vivo(params_n)
    antes = foto.get("params") if isinstance(foto.get("params"), dict) else {}
    foto_n["params"] = params_n
    foto_n["firma_eval"] = _firma_eval_nueva(copy.deepcopy(antes), params_n, foto.get("firma_eval"))
    return foto_n


def restablecer_valores_por_defecto(*, conservar_tickers: bool = True) -> dict:
    """Restablece la configuración a valores por defecto conservando siempre `ntfy_tema` y el capital (y opcionalmente tickers)."""
    from nucleo import config_schema

    with _LOCK:
        actual = config_persistencia.cargar_configuracion()
        defecto = copy.deepcopy(config_schema._valores_por_defecto())
        if actual.get("ntfy_tema"):
            defecto["ntfy_tema"] = actual["ntfy_tema"]
        # El capital es el saldo de tu cuenta (lo mueven los cierres), no un ajuste.
        if actual.get("capital"):
            defecto["capital"] = actual["capital"]
        # Las fechas que agregó la app no son un ajuste tuyo: se quedan.
        from nucleo.eventos_macro import conservar_automaticos

        defecto["eventos_macro"] = conservar_automaticos(defecto.get("eventos_macro"), actual.get("eventos_macro"))
        if conservar_tickers and "tickers" in actual:
            defecto["tickers"] = list(actual["tickers"])
        if actual.get("favoritos_ejecucion") and conservar_tickers:
            defecto["favoritos_ejecucion"] = [t for t in actual["favoritos_ejecucion"] if t in defecto["tickers"]]
        config_persistencia.guardar_configuracion(defecto)
        foto = motor_estado.leer_foto_config()
        motor_avisado = False
        if isinstance(foto, dict) and isinstance(foto.get("params"), dict):
            foto_reset = foto_desde_config(defecto, foto)
            foto_reset["alertas_pausadas_ids"] = []
            foto_reset["ntfy_tema"] = str(defecto.get("ntfy_tema", "") or "")
            motor_estado.guardar_foto_config(foto_reset)
            motor_avisado = True
        motor_estado.marcar_config_externa("api")

    return {
        "ok": True,
        "motor_avisado": motor_avisado,
        "mensaje": "✅ Configuración restablecida a valores por defecto.",
    }
