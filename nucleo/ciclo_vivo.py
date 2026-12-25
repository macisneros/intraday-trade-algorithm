"""
Un ciclo en vivo sin interfaz: descargar velas → evaluar → grabar señales → avisar por ntfy.

Usa exactamente las mismas funciones que la interfaz (descarga, evaluador, grabación y
notificador) con la última configuración que la interfaz dejó guardada (nucleo.motor_estado).
"""
from __future__ import annotations

import logging
import time
import types
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from nucleo import alcance_sector, motor_estado

TZ_NY = ZoneInfo("America/New_York")
_log = logging.getLogger("motor")

_ENTORNO_LISTO = False
_SESION_MOTOR: dict = {}


class _SesionSinInterfaz(dict):
    """Sustituto de st.session_state para correr fuera de Streamlit (vive mientras viva el motor)."""


def preparar_entorno_sin_interfaz() -> None:
    """
    Prepara el proceso del motor fuera de Streamlit.
    Solo se llama desde motor.py (nunca dentro de la interfaz).
    """
    global _ENTORNO_LISTO
    if _ENTORNO_LISTO:
        return
    for nombre in (
        "streamlit",
        "streamlit.runtime",
        "streamlit.runtime.caching",
        "streamlit.runtime.scriptrunner_utils.script_run_context",
        "streamlit.runtime.state.session_state_proxy",
    ):
        logging.getLogger(nombre).setLevel(logging.ERROR)
    for nombre in list(logging.root.manager.loggerDict):
        if nombre.startswith("streamlit"):
            logging.getLogger(nombre).setLevel(logging.ERROR)

    _ENTORNO_LISTO = True


def _config_descarga(params: dict) -> list:
    """Lo que determina qué velas se descargan (debe coincidir con la interfaz para reutilizarlas)."""
    import config

    return [
        str(params.get("periodo", "")),
        bool(params.get("horario_extendido", False)),
        bool(params.get("solo_velas_cerradas", getattr(config, "EVALUAR_SOLO_VELAS_CERRADAS", True))),
    ]


def _unir_marcos(requeridos, intra: dict, diario: dict) -> dict:
    datos_mtf: dict[str, dict[str, pd.DataFrame]] = {}
    for tk in requeridos:
        combinado: dict[str, pd.DataFrame] = {}
        if isinstance(intra.get(tk), dict):
            combinado.update(intra[tk])
        if isinstance(diario.get(tk), dict):
            combinado.update(diario[tk])
        if combinado:
            datos_mtf[tk] = combinado
    return datos_mtf


def _tickers_con_posicion() -> list[str]:
    """Activos con posición abierta (real o ficticia), estén o no en el Radar."""
    try:
        from positions_manager import PositionManager

        return sorted(
            {
                str(p.get("ticker", "")).strip().upper()
                for p in PositionManager.cargar_posiciones()
                if str(p.get("estado", "")).upper() == "ABIERTA"
            }
            - {""}
        )
    except Exception:
        return []


def tickers_requeridos(params: dict, foto: dict | None = None) -> list[str]:
    """Activos que se descargan: los de la lista + posiciones abiertas + alertas de precio activas + SPY.

    Los de posiciones y alertas van siempre, aunque los quites del Radar: sin velas no se vigilarían su Stop ni sus
    avisos. No aparecen en el Cuadro ni generan señales (eso solo mira la lista)."""
    # Mismo orden que ui/market_service.py (activos ordenados + extras + SPY): el Cuadro sale idéntico.
    tickers = sorted({str(t).strip().upper() for t in (params.get("tickers") or []) if str(t).strip()})
    extras = [str(t).strip().upper() for t in ((foto or {}).get("extra_tickers") or []) if str(t).strip()]
    alertas = sorted(
        {
            str(a.get("ticker") or "").strip().upper()
            for a in (params.get("alertas_precio_activas") or [])
            if isinstance(a, dict)
        }
        - {""}
    )
    return list(dict.fromkeys(tickers + extras + _tickers_con_posicion() + alertas + ["SPY"]))


# Respaldo de velas intradía: cuánto pueden ir por detrás de los demás activos (6 velas de 5m = 30 min).
MAX_VELAS_RESPALDO = 6


def _atraso_velas(marcos, referencia: pd.DataFrame) -> int | None:
    """Velas de 5m que le faltan a `marcos` respecto a `referencia`; None si no tiene velas de 5m."""
    df = marcos.get("5m") if isinstance(marcos, dict) else None
    if not isinstance(df, pd.DataFrame) or df.empty:
        return None
    try:
        return int((referencia.index > df.index[-1]).sum())
    except TypeError:
        return None


def _completar_intradia(intra: dict, requeridos, previa: dict, config_desc: list) -> dict:
    """Rellena con sus velas anteriores los activos que Yahoo no devolvió en esta descarga.

    Sin ellas, el activo desaparecería del Cuadro y dejarían de vigilarse su Stop y sus avisos. Solo valen velas con
    la misma configuración y hasta `MAX_VELAS_RESPALDO` por detrás de los demás (así también sirven las del cierre
    anterior en la apertura). En cada bloque se vuelve a pedir el activo."""
    faltan = [t for t in requeridos if t not in intra]
    if not faltan:
        return intra
    nuevas = [m["5m"] for m in intra.values() if isinstance(m.get("5m"), pd.DataFrame) and not m["5m"].empty]
    if not nuevas:
        return intra
    referencia = max(nuevas, key=lambda d: d.index[-1])

    elegidas: dict[str, tuple[int, dict]] = {}

    def _buscar(fuente) -> None:
        if not isinstance(fuente, dict) or fuente.get("config") != config_desc or not fuente.get("intra"):
            return
        for t in faltan:
            marcos = fuente["intra"].get(t)
            atraso = _atraso_velas(marcos, referencia)
            if atraso is not None and atraso <= MAX_VELAS_RESPALDO and (t not in elegidas or atraso < elegidas[t][0]):
                elegidas[t] = (atraso, marcos)

    _buscar(previa)
    if any(t not in elegidas or elegidas[t][0] > 1 for t in faltan):
        # Motor recién abierto o descarga pedida desde la app: las últimas velas publicadas.
        meta = motor_estado.leer_meta_datos_vivo() or {}
        if meta.get("id"):
            _buscar(motor_estado.leer_datos_vivo(str(meta["id"])))
    sin_respaldo = [t for t in faltan if t not in elegidas]
    _log.warning(
        "Yahoo no devolvió velas intradía de %s%s%s.",
        ", ".join(faltan),
        f"; se usan las anteriores para {', '.join(elegidas)}" if elegidas else "",
        f"; sin velas: {', '.join(sin_respaldo)}" if sin_respaldo else "",
    )
    return {**intra, **{t: m for t, (_, m) in elegidas.items()}}


def descargar_datos(
    params: dict, memoria: dict, requeridos: list[str] | None = None, slot: int | None = None
) -> dict:
    """Descarga intradía (una vez por bloque de sincronización) y diario/semanal (cacheado por bloque,
    como la interfaz)."""
    import config
    from market_data import YFinanceMultiTimeframeHandler

    if requeridos is None:
        requeridos = tickers_requeridos(params)
    proveedor = YFinanceMultiTimeframeHandler()
    previa = memoria.get("ultima_descarga") or {}
    config_desc = _config_descarga(params)
    if (
        slot is not None
        and previa.get("slot") == int(slot)
        and previa.get("config") == config_desc
        and set(requeridos) <= set(previa.get("requeridos") or ())
        and previa.get("intra")
    ):
        # Reevaluación dentro del mismo bloque (p. ej. al cambiar el marco o la confluencia): mismas
        # velas que la última publicación, que son las que usa la interfaz. Volver a descargar daría
        # velas corregidas por Yahoo y avisos distintos de lo que muestra la tabla.
        intra = previa["intra"]
    else:
        # Descargas en bruto (una por horario: regular y extendido) guardadas durante el bloque de
        # sincronización en curso: volver a un horario ya descargado o cambiar «solo velas cerradas» no
        # descarga otra vez. Con el bloque siguiente (vela nueva) se descarga de nuevo.
        from sync_scheduler import calcular_slot_sincronizacion

        intervalo = int(getattr(config, "SYNC_INTERVALO_SEG", 300))
        buffer_seg = int(params.get("sync_buffer_seg", getattr(config, "SYNC_BUFFER_CIERRE_SEG", 15)))
        buffer_seg = max(0, min(buffer_seg, max(0, intervalo - 1)))
        slot_raw = calcular_slot_sincronizacion(time.time(), intervalo_seg=intervalo, buffer_seg=buffer_seg)
        cache_raw = memoria.get("raw_5m")
        if not isinstance(cache_raw, dict) or cache_raw.get("slot_bloque") != slot_raw:
            cache_raw = {}
        raw_dict: dict = dict(cache_raw.get("datos") or {})
        intra = proveedor.descargar_intradia_mtf(
            requeridos,
            periodo=str(params.get("periodo", "5d")),
            incluir_extendido=bool(params.get("horario_extendido", False)),
            solo_velas_cerradas=bool(
                params.get("solo_velas_cerradas", getattr(config, "EVALUAR_SOLO_VELAS_CERRADAS", True))
            ),
            ahora_ny=datetime.now(TZ_NY),
            usar_threads=True,
            incluir_spy=False,
            cache_raw=raw_dict,
        ) or {}
        memoria["raw_5m"] = {"slot_bloque": slot_raw, "datos": raw_dict}
        if not intra:
            # Yahoo no devolvió nada: no se publica y queda lo último que había (el motor avisa de que no
            # consiguió descargar velas) en vez de vaciar el Cuadro.
            return {}
        intra = _completar_intradia(intra, requeridos, previa, config_desc)

    ttl_diario = max(60, int(getattr(config, "TTL_HISTORICO_DIARIO_SEG", 1800)))
    bloque = int(time.time() // ttl_diario)
    cache_d = memoria.get("diario")
    mismo_bloque = isinstance(cache_d, dict) and cache_d.get("bloque") == bloque
    # Velas diarias del bloque anterior: respaldo si Yahoo no devuelve las de algún activo.
    respaldo_d = dict(cache_d.get("data") or {}) if isinstance(cache_d, dict) else {}
    if mismo_bloque and set(requeridos) <= set(cache_d.get("tickers", ())):
        diario = cache_d["data"]
    else:
        # En el mismo bloque solo se piden los activos que faltan (p. ej. los que Yahoo no devolvió
        # la vez anterior); los demás se reutilizan.
        base = dict(cache_d.get("data") or {}) if mismo_bloque else {}
        ok_previos = set(cache_d.get("tickers", ())) if mismo_bloque else set()
        pedir = [t for t in requeridos if t not in ok_previos]
        nuevo = proveedor.descargar_diario_semanal(pedir, usar_threads=True, incluir_spy=False) or {}
        diario = {**base, **nuevo}

        def _sin_1d(lista):
            return [t for t in lista if "1D" not in (diario.get(t) or {})]

        faltan = _sin_1d(pedir)
        if faltan:
            # La descarga en lote a veces deja activos sin velas diarias (límite de Yahoo): un reintento
            # sin hilos. Sin 1D no hay niveles de ayer/semana/mes ni análisis en 1D para ese activo.
            # Si no llegó ninguno, Yahoo no responde: no se insiste hasta el siguiente ciclo.
            reintento = (
                proveedor.descargar_diario_semanal(faltan, usar_threads=False, incluir_spy=False) or {}
                if nuevo or len(pedir) == 1
                else {}
            )
            diario.update({t: v for t, v in reintento.items() if "1D" in (v or {})})
            faltan = _sin_1d(faltan)
            if faltan:
                # Sin 1D el activo se evaluaría sin el contexto diario y su veredicto cambiaría solo por el
                # fallo de Yahoo: se usan las velas diarias anteriores mientras tanto.
                con_respaldo = [t for t in faltan if "1D" in (respaldo_d.get(t) or {})]
                for t in con_respaldo:
                    diario[t] = respaldo_d[t]
                _log.warning(
                    "Sin velas diarias (1D) para %s: se reintentará en el siguiente ciclo%s.",
                    ", ".join(faltan),
                    f" (se usan las anteriores para {', '.join(con_respaldo)})" if con_respaldo else "",
                )
        # Solo cuentan como descargados los que tienen 1D: los demás se vuelven a pedir en el próximo ciclo.
        memoria["diario"] = {
            "bloque": bloque,
            "tickers": tuple(t for t in requeridos if "1D" in (diario.get(t) or {}) and t not in faltan) + tuple(
                t for t in ok_previos if t not in requeridos
            ),
            "data": diario,
        }
    misma = intra is previa.get("intra")
    memoria["ultima_descarga"] = {
        "intra": intra,
        "diario": diario,
        "bloque_diario": bloque,
        "descargado_en": previa.get("descargado_en", time.time()) if misma else time.time(),
        "slot": None if slot is None else int(slot),
        "config": config_desc,
        "requeridos": tuple(requeridos),
    }
    return _unir_marcos(requeridos, intra, diario)


def publicar_velas_silencioso(
    params: dict,
    foto: dict | None = None,
    memoria: dict | None = None,
) -> dict:
    """Descarga velas actuales y las publica en `datos_vivo.pkl` SIN grabar señales ni enviar ntfy.

    Usado por `POST /api/refrescar` y por `motor.py` cuando arranca fuera de horario con datos
    incompletos del último día hábil (misma experiencia que Streamlit al abrir en fin de semana).
    """
    import uuid
    import config
    from nucleo import motor_estado
    from nucleo.market_service import MarketDataService
    from sync_scheduler import calcular_slot_sincronizacion

    mem = memoria if isinstance(memoria, dict) else {}
    foto_eff = foto if isinstance(foto, dict) else {}
    requeridos = tickers_requeridos(params, foto_eff)
    intervalo = int(getattr(config, "SYNC_INTERVALO_SEG", 300))
    buffer_seg = int(params.get("sync_buffer_seg", getattr(config, "SYNC_BUFFER_CIERRE_SEG", 15)))
    buffer_seg = max(0, min(buffer_seg, max(0, intervalo - 1)))
    slot = calcular_slot_sincronizacion(time.time(), intervalo_seg=intervalo, buffer_seg=buffer_seg)

    datos_mtf = descargar_datos(params, mem, requeridos=requeridos, slot=None)
    if not datos_mtf:
        return {"ok": False, "n_tickers": 0, "datos_id": None}

    estado_ui = dict(foto_eff.get("estado_ui") or {})
    try:
        cuadros = MarketDataService.construir_advisor_y_tableros(
            params=params, datos_mtf=datos_mtf, estado_ui=estado_ui
        )
    except Exception:
        cuadros = None

    desc = mem.get("ultima_descarga") or {}
    nuevo_id = uuid.uuid4().hex
    paquete = {
        "id": nuevo_id,
        "slot": int(slot),
        "config": _config_descarga(params),
        "tickers": list(requeridos),
        "intra": desc.get("intra") or {},
        "diario": desc.get("diario") or {},
        "bloque_diario": desc.get("bloque_diario"),
        "descargado_en": desc.get("descargado_en", time.time()),
        "firma_eval": foto_eff.get("firma_eval"),
        "estado_ui": estado_ui,
        "cuadros": cuadros,
    }
    if not motor_estado.publicar_datos_vivo(paquete):
        paquete["cuadros"] = None
        motor_estado.publicar_datos_vivo(paquete)
    return {"ok": True, "n_tickers": len(datos_mtf), "datos_id": nuevo_id}


def _mercado_abierto_para_avisos(params: dict, ahora_ny: datetime | None = None) -> bool:
    """Sesión regular (o extendida si está activada), con 5 min de gracia para la última vela."""
    from sync_scheduler import es_mercado_abierto_ny

    return es_mercado_abierto_ny(
        ahora_ny or datetime.now(TZ_NY), incluir_extendido=bool(params.get("horario_extendido", False))
    )


def marcos_vigilados(params: dict) -> list[str]:
    """Marcos cuyas señales se notifican. Sin la opción guardada (configuración anterior), el que se ve."""
    vigilados = params.get("ntfy_marcos_vigilados")
    if vigilados is None:
        return [str(params.get("marco", "5m"))]
    return [str(m) for m in vigilados if str(m).strip()]


def params_notif_de_marco(params: dict, marco: str) -> dict:
    """Params con los ajustes de notificación propios de `marco` (activos, tipo de señal, si avisa
    señales y movimientos). Los del marco que se ve ya están en params."""
    if str(marco) == str(params.get("marco")):
        return params
    from nucleo import ajustes_notificaciones, config_por_marco

    propio = config_por_marco.normalizar_ntfy(params.get(config_por_marco.CLAVE_NTFY)).get(str(marco))
    # Sin ajustes propios vale lo que enseña la pantalla (p. ej. sus movimientos fuertes salen apagados).
    return {**params, **(propio or ajustes_notificaciones.valores_de_marco(params, str(marco)))}


def firma_notificaciones(foto: dict) -> str:
    """A quién y qué se avisa: canales, interruptor maestro, casillas, alcances, tipos y activos de señales,
    desaceleración y quiebres, divergencias, posiciones, alertas de precio y movimientos fuertes (con su
    dirección y % mínimo), de cada marco vigilado. Si cambian en la interfaz, el motor reevalúa sin esperar
    al siguiente cierre de vela."""
    import json

    from nucleo import alcances_avisos, config_por_marco

    foto = foto or {}
    params = foto.get("params") or {}
    generales = (
        "ntfy_activo",
        "ntfy_movil_senales",
        "browser_notif_senales",
        "ntfy_marcos_vigilados",
        "ntfy_alertar_resumen",
        "ntfy_alertar_desaceleracion",
        "ntfy_alertar_posiciones",
        "ntfy_aviso_divergencia",
        "deteccion_divergencia_activa",
        "ntfy_alertas_precio",
        "ntfy_movil_alertas",
        "browser_notif_alertas",
        "ntfy_mov_pct",
        *alcances_avisos.CLAVES_CFG,
    )
    partes: list = [{k: params.get(k) for k in generales}]
    for m in marcos_vigilados(params):
        p = params_notif_de_marco(params, m)
        partes.append([m, {k: p.get(k) for k in (*config_por_marco.CLAVES_NTFY_MARCO, "ntfy_mov_pct")}])
    texto = json.dumps(partes, sort_keys=True, default=str)
    if "Solo favoritos" in texto:
        # Con «Solo favoritos» en algún aviso, cambiar la lista de favoritos también cuenta.
        texto += json.dumps(sorted(foto.get("favoritos_ntfy") or []))
    return texto


def firma_eval_vigilados(foto: dict) -> str:
    """Firma de evaluación de todos los marcos vigilados (incluidos los que no se están viendo en la
    interfaz) y del `estado_ui` relevante (ponderación, búsqueda 1D, objetivo +R…). Así, cambiar
    Ajustes Avanzados o Stop/R:R de cualquier marco vigilado hace que el motor reevalúe en ~3 s."""
    import json

    foto = foto or {}
    params = foto.get("params") or {}
    estado_ui = {
        k: v
        for k, v in (foto.get("estado_ui") or {}).items()
        if not str(k).startswith("_")
    }
    vigilados: dict[str, str] = {}
    for m in marcos_vigilados(params):
        ev = evaluacion_de_marco(params, foto, m)
        if ev is not None:
            vigilados[m] = ev[2]
    return json.dumps(
        {"estado_ui": estado_ui, "vigilados": vigilados},
        sort_keys=True,
        default=str,
        ensure_ascii=False,
    )


def avisar_movimientos(notificador, params: dict, datos_mtf: dict) -> int:
    """Movimientos fuertes de cada marco vigilado que tenga el aviso encendido. Los marcos con la misma
    dirección y activos se miden juntos, así si varios se cumplen a la vez llega un solo aviso."""
    import json

    grupos: dict[str, tuple[dict, list[str]]] = {}
    for m in marcos_vigilados(params):
        p = params_notif_de_marco(params, m)
        if not p.get("ntfy_mov_activo"):
            continue
        clave = json.dumps(
            [
                p.get("ntfy_mov_direccion"),
                p.get("ntfy_mov_alcance"),
                sorted(p.get("ntfy_mov_tickers") or []),
                sorted(p.get("ntfy_mov_sectores") or []),
            ],
            default=str,
        )
        grupos.setdefault(clave, (p, []))[1].append(m)
    total = 0
    for p, marcos in grupos.values():
        total += int(
            notificador.procesar_movimientos_fuertes(
                datos_mtf, {**p, "ntfy_mov_activo": True, "ntfy_mov_marcos": marcos}
            )
            or 0
        )
    return total


def _permitidos_para_grabar(foto: dict, params: dict):
    """Activos que se graban en vivo (None: todos). Por sector se resuelve en cada ciclo: el Radar o el sector de un
    activo nuevo pueden haber cambiado desde que se guardó la foto."""
    if params.get("grabar_vivo_alcance") == alcance_sector.POR_SECTOR:
        return set(alcance_sector.filtrar(params.get("tickers"), params.get("grabar_vivo_sectores")))
    return foto.get("tickers_permitidos_vivo")


def tickers_notificables(params: dict, foto: dict) -> set[str] | None:
    """Activos de los que pueden llegar avisos con estos ajustes de notificación (señales,
    desaceleración y divergencia). None: todos."""
    favoritos = {str(t).strip().upper() for t in (foto.get("favoritos_ntfy") or [])}
    marco = str(params.get("marco", "5m"))
    avisos = []
    if params.get("ntfy_alertar_senales", True):
        reglas = params.get("ntfy_reglas_tickers") if isinstance(params.get("ntfy_reglas_tickers"), dict) else {}
        avisos.append((params.get("ntfy_alcance"), [*(params.get("ntfy_tickers_especificos") or []), *reglas], params.get("ntfy_sectores")))
    if params.get("ntfy_alertar_desaceleracion", True) and params.get("deteccion_desaceleracion_activa", True):
        avisos.append((params.get("ntfy_desac_alcance"), params.get("ntfy_desac_tickers") or [], params.get("ntfy_desac_sectores")))
    import config as _config

    if (
        params.get("ntfy_aviso_divergencia", False)
        and params.get("deteccion_divergencia_activa", True)
        and marco in tuple(getattr(_config, "DIVERGENCIA_MARCOS_VISIBLES", ("5m",)))
    ):
        avisos.append((params.get("ntfy_diverg_alcance"), params.get("ntfy_diverg_tickers") or [], params.get("ntfy_diverg_sectores")))
    total: set[str] = set()
    for alcance, especificos, sectores in avisos:
        alcance = str(alcance or "General")
        if alcance == "Solo favoritos":
            total |= favoritos
        elif alcance == "Activos específicos":
            total |= {str(t).strip().upper() for t in especificos}
        elif alcance == alcance_sector.POR_SECTOR:
            total |= set(alcance_sector.filtrar(params.get("tickers"), sectores))
        else:
            return None
    return total


def evaluacion_de_marco(params: dict, foto: dict, marco: str) -> tuple[dict, dict, str] | None:
    """(params, estado_ui, firma) para evaluar `marco` con sus propios ajustes: los compartidos son los
    actuales y los de evaluación, los guardados de ese marco. None si ese marco aún no tiene ajustes
    guardados (se guardan al visitarlo en la interfaz)."""
    import json

    from nucleo import ajustes_avanzados, config_por_marco
    from nucleo.esquema_heatmaps_macro import estilo_activo

    estado_ui = dict(foto.get("estado_ui") or {})
    if marco == str(params.get("marco")):
        ent = {"params": {k: v for k, v in params.items() if config_por_marco.es_clave_eval(k)}, "estado_ui": {}}
        params_m = dict(params)
    else:
        ent = config_por_marco.normalizar_eval(params.get("eval_por_marco")).get(marco)
        if not ent:
            return None
        params_m = {**params, **ent["params"], "marco": marco, "estilo_marco": estilo_activo(marco)}
        # Activos, tipo de señal y avisos de las notificaciones de ese marco.
        params_m.update(config_por_marco.normalizar_ntfy(params.get(config_por_marco.CLAVE_NTFY)).get(marco) or {})
        # No arrastrar pesos ni búsqueda 1D del marco visible hacia otros marcos vigilados.
        estado_base = {k: v for k, v in estado_ui.items() if k not in ajustes_avanzados._ESTADO_UI}
        estado_ui = {**estado_base, **ent["estado_ui"]}
        # Solo se evalúan los activos que ese marco puede notificar (el marco que se ve se evalúa entero
        # porque la tabla lo necesita).
        notificables = tickers_notificables(params_m, foto)
        if notificables is not None:
            params_m["tickers"] = [t for t in params_m.get("tickers") or [] if t in notificables]
    firma = json.dumps(
        {"params": ent["params"], "estado_ui": {k: v for k, v in estado_ui.items() if not str(k).startswith("_")}},
        sort_keys=True,
        default=str,
        ensure_ascii=False,
    )
    return params_m, estado_ui, firma


def motor_envia_alertas_precio(params: dict, tema: str) -> bool:
    """El motor dispara las alertas de precio si van al móvil (la interfaz solo las concilia)."""
    return bool(
        params.get("ntfy_alertas_precio", True) and params.get("ntfy_movil_alertas", True) and str(tema or "").strip()
    )


def _avisar_alertas_precio(notificador, foto: dict, params: dict, marco: str, datos_mtf: dict, cuadro_ind) -> int:
    """Alertas de precio aunque la interfaz esté cerrada. Usa la lista que guardó la interfaz; las ya
    disparadas quedan en el historial compartido y la interfaz las pasa a «disparadas»."""
    ss = notificador._sesion()
    ss["alertas_precio_activas"] = list(params.get("alertas_precio_activas") or [])
    ss["alertas_precio_disparadas"] = []
    ss["alertas_pausadas_ids"] = list(foto.get("alertas_pausadas_ids") or [])
    ss["alerta_editando_id"] = foto.get("alerta_editando_id")
    # Se relee del disco en cada ciclo: la interfaz pudo reactivar o borrar alertas.
    ss.pop("ntfy_historial_alertas_precio", None)
    return int(
        notificador.procesar_alertas_precio(marco=marco, datos_mtf=datos_mtf, cuadro_ind=cuadro_ind) or 0
    )


def navegador_sin_movil(params: dict, tema: str) -> tuple[bool, bool]:
    """(señales, alertas de precio) que el motor deja para el navegador porque no van al móvil.

    En Streamlit la propia interfaz avisaba en el navegador; la app web no evalúa nada, así que con el móvil
    apagado (o sin topic) el motor los anota en el historial con el canal 🌐 y la web los muestra. Con el móvil
    encendido no hace falta: la web repite lo que llega al móvil, como el espejo de Streamlit."""
    con_tema = bool(str(tema or "").strip())
    senales = bool(
        params.get("ntfy_activo", True)
        and params.get("browser_notif_senales", False)
        and not (params.get("ntfy_movil_senales", True) and con_tema)
    )
    alertas = bool(
        params.get("ntfy_alertas_precio", True)
        and params.get("browser_notif_alertas", False)
        and not (params.get("ntfy_movil_alertas", True) and con_tema)
    )
    return senales, alertas


def _crear_notificador(foto: dict, params: dict):
    from nucleo.notificador_ntfy import NtfyNotifierBase

    nav_senales, nav_alertas = navegador_sin_movil(params, str(foto.get("ntfy_tema") or ""))
    return NtfyNotifierBase(
        tema=str(foto.get("ntfy_tema") or "").strip(),
        alcance=str(params.get("ntfy_alcance", "General")),
        favoritos=list(foto.get("favoritos_ntfy") or []),
        tickers_especificos=params.get("ntfy_tickers_especificos", []),
        tipo_senal=str(params.get("ntfy_tipo_senal", "Ambas")),
        reglas_tickers=params.get("ntfy_reglas_tickers", {}),
        sectores=params.get("ntfy_sectores"),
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
        modo_async=False,  # el motor es su propio proceso: puede enviar de forma directa
        ntfy_movil_senales=bool(params.get("ntfy_movil_senales", True)),
        ntfy_movil_alertas=bool(params.get("ntfy_movil_alertas", True)),
        browser_senales=nav_senales,
        browser_alertas=nav_alertas,
        navegador_en_historial=True,
        ruta_historial=str(motor_estado.ruta_historial_ntfy_motor()),
        ruta_historial_posiciones=str(motor_estado.ruta_historial_posiciones_movil()),
        sesion=_SESION_MOTOR,
    )


def _avisar_posiciones(
    notificador, params: dict, advisor, cuadro_est, marco: str, datos_mtf: dict, foto: dict | None = None
) -> int:
    """SL, TP, +1R, condición de salida y desaceleración de las posiciones abiertas reales. Solo avisa: no
    cierra ni modifica ninguna."""
    if not notificador.alertar_posiciones or not notificador.puede_entregar_senales:
        return 0
    from positions_manager import PositionManager
    from nucleo.market_service import MarketDataService

    todas = PositionManager.cargar_posiciones()
    abiertas = [
        p
        for p in todas
        if str(p.get("estado", "")).upper() == "ABIERTA" and not p.get("ficticia")
    ]
    if not abiertas:
        return 0

    def asesor_de_marco(marco_p: str):
        ev = evaluacion_de_marco(params, foto or {}, marco_p)
        return None if ev is None else MarketDataService.construir_advisor(ev[0], ev[1], datos_mtf=datos_mtf)

    evaluaciones = PositionManager.evaluar_posiciones_abiertas(
        abiertas,
        datos_mtf,
        cuadro_est=cuadro_est,
        motor_por_tk_marco=MarketDataService.evaluar_motor_para_posiciones(
            advisor=advisor,
            posiciones=abiertas,
            datos_mtf_raw=datos_mtf,
            cuadro_est_activo=cuadro_est,
            marco_activo=marco,
            asesor_de_marco=asesor_de_marco,
        ),
        marco_cuadro=marco,
        tickers_radar=[str(t).strip().upper() for t in (params.get("tickers") or []) if str(t).strip()],
    )
    from nucleo import salida_escalonada

    fracc = bool(params.get("permitir_fraccionadas", False))
    # La salida por partes solo se sugiere con 💼 Gestión de Riesgo activada.
    por_partes = bool(params.get("gestion_riesgo_activa", True))
    for ev in evaluaciones:
        if por_partes and isinstance(ev, dict) and ev.get("listo_breakeven"):
            ev["aviso_salida_escalonada"] = salida_escalonada.texto_aviso_1r(
                ev, fraccionadas=fracc, parciales=salida_escalonada.parciales_de(todas, ev)
            )
    # Se relee del disco: la interfaz pudo enviar avisos mientras el motor no estaba disponible.
    clave = "ntfy_posiciones_movil"
    notificador._sesion().pop(clave, None)
    return int(notificador.procesar_posiciones_abiertas(evaluaciones, marco=marco, estado_key=clave) or 0)


def ejecutar_ciclo(memoria: dict) -> dict:
    """Corre un ciclo completo. Devuelve un resumen (para el registro del motor)."""
    from signal_history import SignalHistoryManager
    from nucleo.market_service import MarketDataService

    foto = motor_estado.leer_foto_config()
    if not foto or not isinstance(foto.get("params"), dict):
        return {"estado": "sin_config", "detalle": "Abre la interfaz una vez para que guarde la configuración."}

    import config
    from sync_scheduler import calcular_slot_sincronizacion

    params = dict(foto["params"])
    params["modo_replay"] = False
    marco = str(params.get("marco", "5m"))
    intervalo = int(getattr(config, "SYNC_INTERVALO_SEG", 300))
    buffer_seg = int(params.get("sync_buffer_seg", getattr(config, "SYNC_BUFFER_CIERRE_SEG", 15)))
    buffer_seg = max(0, min(buffer_seg, intervalo - 1))
    slot = calcular_slot_sincronizacion(time.time(), intervalo_seg=intervalo, buffer_seg=buffer_seg)
    requeridos = tickers_requeridos(params, foto)
    datos_mtf = descargar_datos(params, memoria, requeridos, slot=slot)
    if not datos_mtf:
        return {"estado": "sin_datos"}

    estado_ui_eval = dict(foto.get("estado_ui") or {})
    advisor, cuadro_ind, cuadro_est = MarketDataService.construir_advisor_y_tableros(
        params=params,
        datos_mtf=datos_mtf,
        estado_ui=estado_ui_eval,
    )

    # Publicar velas + Cuadro para que la interfaz no tenga que volver a descargar ni evaluar.
    desc = memoria.get("ultima_descarga") or {}
    paquete = {
        "id": uuid.uuid4().hex,
        "slot": int(slot),
        "config": _config_descarga(params),
        "tickers": list(requeridos),
        "intra": desc.get("intra") or {},
        "diario": desc.get("diario") or {},
        "bloque_diario": desc.get("bloque_diario"),
        "descargado_en": desc.get("descargado_en", time.time()),
        # El Cuadro solo es reutilizable con la misma configuración de evaluación de la interfaz
        "firma_eval": foto.get("firma_eval"),
        "estado_ui": dict(foto.get("estado_ui") or {}),
        "cuadros": (advisor, cuadro_ind, cuadro_est),
    }
    if not motor_estado.publicar_datos_vivo(paquete):
        paquete["cuadros"] = None  # p. ej. si el asesor no se puede guardar: se publican solo las velas
        motor_estado.publicar_datos_vivo(paquete)

    resumen = {"estado": "ok", "marco": marco, "activos": len(datos_mtf), "grabadas": 0, "ntfy": 0}

    if bool(params.get("grabar_senales", False)):
        try:
            resumen["grabadas"] = int(
                SignalHistoryManager.registrar_senales_desde_cuadro(
                    cuadro_est=cuadro_est,
                    marco=marco,
                    datos_mtf=datos_mtf,
                    cuadro_ind=cuadro_ind,
                    grabar_activo=True,
                    claves_suprimidas=foto.get("claves_suprimidas"),
                    params=params,
                    origen="En vivo",
                    tickers_permitidos=_permitidos_para_grabar(foto, params),
                )
                or 0
            )
        except Exception:
            # Un fallo al grabar no debe dejar el ciclo sin avisos.
            _log.exception("Grabación de señales con error")

    tema = str(foto.get("ntfy_tema") or "").strip()
    if not _mercado_abierto_para_avisos(params):
        # Con el mercado cerrado no se forman velas nuevas: un cambio de veredicto solo puede venir de
        # datos que Yahoo corrige o no devuelve, así que no se avisa (se sigue evaluando y publicando).
        resumen["ntfy_pausado"] = "mercado_cerrado"
        return resumen
    nav_senales, nav_alertas = navegador_sin_movil(params, tema)
    if not tema and not (nav_senales or nav_alertas):
        return resumen
    notificador = _crear_notificador(foto, params)
    # Cada aviso por separado: si uno falla, los demás se envían igual en este ciclo.
    if motor_envia_alertas_precio(params, tema) or nav_alertas:
        try:
            resumen["ntfy_alertas_precio"] = _avisar_alertas_precio(
                notificador, foto, params, marco, datos_mtf, cuadro_ind
            )
        except Exception:
            _log.exception("Alertas de precio (ntfy) con error")
    if not bool(params.get("ntfy_activo", True)):
        return resumen
    # Señales de cada marco vigilado, evaluado con sus propios ajustes. Solo se calculan estos marcos
    # (el que se ve ya está calculado para la tabla).
    resumen["ntfy"] = 0
    resumen["ntfy_avisos"] = 0
    resumen["marcos_vigilados"] = []
    vigilados = marcos_vigilados(params)
    for marco_v in vigilados:
        try:
            evaluacion = evaluacion_de_marco(params, foto, marco_v)
            if evaluacion is None:
                _log.warning("El marco %s no tiene ajustes guardados: se vigilará al visitarlo en la interfaz.", marco_v)
                continue
            params_v, estado_ui_v, firma_v = evaluacion
            if marco_v == marco:
                cuadro_v = cuadro_est
                notificador_v = notificador
            else:
                if not params_v.get("tickers"):
                    # Con sus ajustes de notificación, ese marco no puede avisar de ningún activo.
                    continue
                notificador_v = _crear_notificador(foto, params_v)
                _, _, cuadro_v = MarketDataService.construir_advisor_y_tableros(
                    params=params_v, datos_mtf=datos_mtf, estado_ui=estado_ui_v
                )
            resumen["marcos_vigilados"].append(marco_v)
        except Exception:
            _log.exception("Evaluación del marco vigilado %s con error", marco_v)
            continue
        try:
            resumen["ntfy"] += int(
                notificador_v.procesar_cuadro(
                    cuadro_v,
                    marco=marco_v,
                    datos_mtf=datos_mtf,
                    firma_eval=firma_v,
                    mercado_abierto=True,
                    marcos_vigilados=vigilados,
                )
                or 0
            )
            notificador_v.enviar_resumen_si_toca(cuadro_v, marco_v)
        except Exception:
            _log.exception("Señales y resumen (ntfy) de %s con error", marco_v)
        try:
            resumen["ntfy_avisos"] += int(
                notificador_v.procesar_avisos_pestana3(cuadro_v, marco=marco_v, datos_mtf=datos_mtf) or 0
            )
        except Exception:
            _log.exception("Avisos de la pestaña 4 (ntfy) de %s con error", marco_v)
    try:
        resumen["ntfy_movimientos"] = avisar_movimientos(notificador, params, datos_mtf)
    except Exception:
        _log.exception("Avisos de movimientos fuertes (ntfy) con error")
    try:
        resumen["ntfy_posiciones"] = _avisar_posiciones(
            notificador, params, advisor, cuadro_est, marco, datos_mtf, foto
        )
    except Exception:
        _log.exception("Avisos de posiciones (ntfy) con error")
    return resumen
