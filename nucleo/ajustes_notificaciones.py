"""🔔 Notificaciones desde la API: lectura normalizada, validación y guardado por marco, sin Streamlit.

Las preferencias generales (canales, marcos vigilados, casillas maestras, alcance de posiciones y % mínimo
por marco) son compartidas. Los activos y reglas de señales, desaceleración, divergencia y movimientos
fuertes son propios de cada marco (`ntfy_por_marco[marco]` y primer nivel si es el marco vigente).
Nunca lee ni escribe `ntfy_tema` (secreto).

Este módulo NO importa streamlit ni ui/.
"""
from __future__ import annotations

import copy
import re

from nucleo import alcance_sector, alcances_avisos, config_por_marco, movimientos_fuertes

MARCOS = ("5m", "15m", "1h", "4h", "1D", "1W")
ALCANCES_SENAL = alcances_avisos.ALCANCES
TIPOS_SENAL = ("Ambas", "Solo COMPRA", "Solo VENTA")

_REGEX_TICKER = re.compile(r"^[A-Z0-9][A-Z0-9.\-=^]{0,14}$")

CLAVES_GENERALES = frozenset({
    "ntfy_activo",
    "ntfy_movil_senales",
    "browser_notif_senales",
    "browser_sonido_senales",
    "ntfy_marcos_vigilados",
    "ntfy_alertar_resumen",
    "ntfy_alertar_desaceleracion",
    "ntfy_aviso_divergencia",
    "ntfy_alertar_posiciones",
    "ntfy_pos_alcance",
    "ntfy_pos_tickers",
    "ntfy_pos_sectores",
    "ntfy_mov_pct",
})

CLAVES_MARCO = frozenset(config_por_marco.CLAVES_NTFY_MARCO)


class ErrorNotificaciones(ValueError):
    """Algún ajuste de notificaciones no es válido; `errores` tiene un mensaje por clave."""

    def __init__(self, errores: dict[str, str]):
        super().__init__("; ".join(f"{k}: {v}" for k, v in errores.items()))
        self.errores = errores


def _normalizar_tickers_opcionales(raw) -> list[str]:
    if not isinstance(raw, (list, tuple)):
        raise ValueError("debe ser una lista de tickers")
    vistos: list[str] = []
    malos: list[str] = []
    for item in raw:
        tk = str(item or "").strip().upper()
        if not tk:
            continue
        if not _REGEX_TICKER.match(tk):
            malos.append(tk)
            continue
        if tk not in vistos:
            vistos.append(tk)
    if malos:
        raise ValueError(f"formato inválido: {', '.join(malos)}")
    return vistos


def _normalizar_reglas(raw) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise ValueError("debe ser un mapa de ticker a tipo de señal")
    salida: dict[str, str] = {}
    malos: list[str] = []
    for k, v in raw.items():
        tk = str(k or "").strip().upper()
        if not tk:
            continue
        if not _REGEX_TICKER.match(tk):
            malos.append(tk)
            continue
        regla = str(v or "Ambas").strip()
        if regla not in TIPOS_SENAL:
            raise ValueError(f"{tk}: valores válidos: {', '.join(TIPOS_SENAL)}")
        salida[tk] = regla
    if malos:
        raise ValueError(f"formato inválido: {', '.join(malos)}")
    return salida


def _marcos_vigilados_cfg(cfg: dict) -> list[str]:
    if "ntfy_marcos_vigilados" in cfg and isinstance(cfg.get("ntfy_marcos_vigilados"), (list, tuple)):
        elegidos = {str(m).strip() for m in cfg["ntfy_marcos_vigilados"]}
        return [m for m in MARCOS if m in elegidos]
    marco_vig = str(cfg.get("marco", "5m") or "5m")
    return [marco_vig if marco_vig in MARCOS else "5m"]


def valores_generales(cfg: dict) -> dict:
    """Ajustes compartidos de 🔔 Notificaciones (sin secretos)."""
    alc = alcances_avisos.normalizar_config(cfg)
    pct = movimientos_fuertes.normalizar_pct(cfg.get("ntfy_mov_pct"))
    return {
        "ntfy_activo": bool(cfg.get("ntfy_activo", True)),
        "ntfy_movil_senales": bool(cfg.get("ntfy_movil_senales", True)),
        "browser_notif_senales": bool(cfg.get("browser_notif_senales", False)),
        "browser_sonido_senales": bool(cfg.get("browser_sonido_senales", True)),
        "ntfy_marcos_vigilados": _marcos_vigilados_cfg(cfg),
        "ntfy_alertar_resumen": bool(cfg.get("ntfy_alertar_resumen", True)),
        "ntfy_alertar_desaceleracion": bool(cfg.get("ntfy_alertar_desaceleracion", True)),
        "ntfy_aviso_divergencia": bool(cfg.get("ntfy_aviso_divergencia", False)),
        "ntfy_alertar_posiciones": bool(cfg.get("ntfy_alertar_posiciones", True)),
        "ntfy_pos_alcance": alc["ntfy_pos_alcance"],
        "ntfy_pos_tickers": list(alc["ntfy_pos_tickers"]),
        "ntfy_pos_sectores": list(alc["ntfy_pos_sectores"]),
        "ntfy_mov_pct": pct,
    }


def valores_de_marco(cfg: dict, marco: str) -> dict:
    """Ajustes de 🔔 Notificaciones propios de `marco`, normalizados como en la barra lateral."""
    marco = str(marco)
    marco_vig = str(cfg.get("marco", "5m") or "5m")
    por_marco = config_por_marco.normalizar_ntfy(cfg.get(config_por_marco.CLAVE_NTFY))
    propio = por_marco.get(marco) or {}

    # Si es el marco vigente o si el marco aún no tiene entrada propia, completa desde el primer nivel;
    # si otro marco ya tiene su propia entrada, no hereda claves del primer nivel del marco vigente.
    fuente = {**cfg, **propio} if (marco == marco_vig or not propio) else dict(propio)

    alcance = str(fuente.get("ntfy_alcance") or "").strip()
    if alcance not in ALCANCES_SENAL:
        alcance = "Solo favoritos" if bool(fuente.get("ntfy_solo_favoritos", False)) else "General"
    tipo_senal = str(fuente.get("ntfy_tipo_senal") or "Ambas").strip()
    if tipo_senal not in TIPOS_SENAL:
        tipo_senal = "Ambas"

    reglas_raw = fuente.get("ntfy_reglas_tickers")
    reglas: dict[str, str] = {}
    if isinstance(reglas_raw, dict):
        for tk, r in reglas_raw.items():
            tk_u = str(tk or "").strip().upper()
            r_s = str(r or "Ambas").strip()
            if tk_u:
                reglas[tk_u] = r_s if r_s in TIPOS_SENAL else "Ambas"
    especificos_raw = fuente.get("ntfy_tickers_especificos") or []
    especificos = list(dict.fromkeys(str(t).strip().upper() for t in especificos_raw if str(t).strip()))
    for tk in especificos:
        reglas.setdefault(tk, "Ambas")
    especificos = list(reglas.keys())

    alc_av = alcances_avisos.normalizar_config(fuente)
    mov = movimientos_fuertes.normalizar_config(fuente)

    alertar_senales = bool(propio.get("ntfy_alertar_senales", cfg.get("ntfy_alertar_senales", True)))

    if "ntfy_mov_activo" in propio:
        mov_activo = bool(propio["ntfy_mov_activo"])
    elif marco == marco_vig:
        mov_activo = bool(mov["ntfy_mov_activo"])
    else:
        mov_activo = bool(mov["ntfy_mov_activo"]) and (marco in mov["ntfy_mov_marcos"])

    return {
        "ntfy_alertar_senales": alertar_senales,
        "ntfy_alcance": alcance,
        "ntfy_tipo_senal": tipo_senal,
        "ntfy_tickers_especificos": especificos,
        "ntfy_reglas_tickers": reglas,
        "ntfy_sectores": alcance_sector.normalizar(fuente.get("ntfy_sectores")),
        "ntfy_desac_alcance": alc_av["ntfy_desac_alcance"],
        "ntfy_desac_tipo": alc_av["ntfy_desac_tipo"],
        "ntfy_desac_tickers": list(alc_av["ntfy_desac_tickers"]),
        "ntfy_desac_sectores": list(alc_av["ntfy_desac_sectores"]),
        "ntfy_diverg_alcance": alc_av["ntfy_diverg_alcance"],
        "ntfy_diverg_tipo": alc_av["ntfy_diverg_tipo"],
        "ntfy_diverg_tickers": list(alc_av["ntfy_diverg_tickers"]),
        "ntfy_diverg_sectores": list(alc_av["ntfy_diverg_sectores"]),
        "ntfy_mov_activo": mov_activo,
        "ntfy_mov_direccion": mov["ntfy_mov_direccion"],
        "ntfy_mov_alcance": mov["ntfy_mov_alcance"],
        "ntfy_mov_tickers": list(mov["ntfy_mov_tickers"]),
        "ntfy_mov_sectores": list(mov["ntfy_mov_sectores"]),
    }


def marcos_sin_ajustes_motor(cfg: dict, marcos: list[str] | None = None) -> list[str]:
    """Marcos vigilados sin entrada en `eval_por_marco` (excepto el marco vigente)."""
    ev = config_por_marco.normalizar_eval(cfg.get(config_por_marco.CLAVE_EVAL))
    vigente = str(cfg.get("marco", "5m") or "5m")
    lista = marcos if marcos is not None else _marcos_vigilados_cfg(cfg)
    return [m for m in lista if m not in ev and m != vigente]


def validar_generales(cambios: dict) -> tuple[dict, dict[str, str]]:
    """Valida cambios de claves compartidas de 🔔 Notificaciones."""
    ok: dict = {}
    errores: dict[str, str] = {}
    for k, v in cambios.items():
        if k not in CLAVES_GENERALES:
            errores[k] = "ajuste de notificación desconocido"
            continue
        try:
            if k in (
                "ntfy_activo",
                "ntfy_movil_senales",
                "browser_notif_senales",
                "browser_sonido_senales",
                "ntfy_alertar_resumen",
                "ntfy_alertar_desaceleracion",
                "ntfy_aviso_divergencia",
                "ntfy_alertar_posiciones",
            ):
                if not isinstance(v, bool):
                    raise ValueError("debe ser verdadero o falso")
                ok[k] = v
            elif k == "ntfy_marcos_vigilados":
                if not isinstance(v, (list, tuple)):
                    raise ValueError("debe ser una lista de marcos")
                malos = [str(m) for m in v if str(m) not in MARCOS]
                if malos:
                    raise ValueError(f"marcos inválidos: {', '.join(malos)}")
                elegidos = {str(m) for m in v}
                ok[k] = [m for m in MARCOS if m in elegidos]
            elif k == "ntfy_pos_alcance":
                if v not in alcances_avisos.ALCANCES:
                    raise ValueError(f"valores válidos: {', '.join(alcances_avisos.ALCANCES)}")
                ok[k] = str(v)
            elif k == "ntfy_pos_tickers":
                ok[k] = _normalizar_tickers_opcionales(v)
            elif k == "ntfy_pos_sectores":
                ok[k] = alcance_sector.validar(v)
            elif k == "ntfy_mov_pct":
                if not isinstance(v, dict):
                    raise ValueError("debe ser un mapa de marco a porcentaje")
                limpio: dict[str, float] = {}
                for m, raw_val in v.items():
                    if m not in MARCOS:
                        raise ValueError(f"marco inválido: {m}")
                    if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)):
                        raise ValueError(f"{m}: debe ser un número")
                    num = float(raw_val)
                    if num != num or num in (float("inf"), float("-inf")):
                        raise ValueError(f"{m}: debe ser un número finito")
                    if num < movimientos_fuertes.PCT_MIN - 1e-9:
                        raise ValueError(f"{m}: mínimo {movimientos_fuertes.PCT_MIN:g}%")
                    paso = movimientos_fuertes.PCT_PASO
                    if abs((num - movimientos_fuertes.PCT_MIN) / paso - round((num - movimientos_fuertes.PCT_MIN) / paso)) > 1e-6:
                        raise ValueError(f"{m}: debe ir en pasos de {paso:g}%")
                    limpio[m] = round(num, 4)
                ok[k] = limpio
        except ValueError as e:
            errores[k] = str(e)
    return ok, errores


def validar_marco(cambios: dict) -> dict:
    """Valida cambios de notificaciones propios de un marco. Lanza ErrorNotificaciones si algo falla."""
    ok: dict = {}
    errores: dict[str, str] = {}
    for k, v in (cambios or {}).items():
        if k not in CLAVES_MARCO:
            errores[k] = "este ajuste no es de notificaciones por marco"
            continue
        try:
            if k in ("ntfy_alertar_senales", "ntfy_mov_activo"):
                if not isinstance(v, bool):
                    raise ValueError("debe ser verdadero o falso")
                ok[k] = v
            elif k in ("ntfy_alcance", "ntfy_desac_alcance", "ntfy_diverg_alcance"):
                if v not in ALCANCES_SENAL:
                    raise ValueError(f"valores válidos: {', '.join(ALCANCES_SENAL)}")
                ok[k] = str(v)
            elif k in ("ntfy_tipo_senal", "ntfy_desac_tipo", "ntfy_diverg_tipo"):
                if v not in TIPOS_SENAL:
                    raise ValueError(f"valores válidos: {', '.join(TIPOS_SENAL)}")
                ok[k] = str(v)
            elif k in ("ntfy_tickers_especificos", "ntfy_desac_tickers", "ntfy_diverg_tickers", "ntfy_mov_tickers"):
                ok[k] = _normalizar_tickers_opcionales(v)
            elif k in ("ntfy_sectores", "ntfy_desac_sectores", "ntfy_diverg_sectores", "ntfy_mov_sectores"):
                ok[k] = alcance_sector.validar(v)
            elif k == "ntfy_reglas_tickers":
                ok[k] = _normalizar_reglas(v)
            elif k == "ntfy_mov_direccion":
                if v not in movimientos_fuertes.DIRECCIONES_MOVIMIENTO:
                    raise ValueError(f"valores válidos: {', '.join(movimientos_fuertes.DIRECCIONES_MOVIMIENTO)}")
                ok[k] = str(v)
            elif k == "ntfy_mov_alcance":
                if v not in movimientos_fuertes.ALCANCES_MOVIMIENTO:
                    raise ValueError(f"valores válidos: {', '.join(movimientos_fuertes.ALCANCES_MOVIMIENTO)}")
                ok[k] = str(v)
        except ValueError as e:
            errores[k] = str(e)
    if errores:
        raise ErrorNotificaciones(errores)
    if "ntfy_reglas_tickers" in ok and "ntfy_tickers_especificos" not in ok:
        ok["ntfy_tickers_especificos"] = list(ok["ntfy_reglas_tickers"].keys())
    return ok


def recomputar_mov_marcos(cfg: dict) -> list[str]:
    """Calcula `ntfy_mov_marcos` a partir de los marcos vigilados con `ntfy_mov_activo=True`."""
    vigilados = _marcos_vigilados_cfg(cfg)
    por_marco = config_por_marco.normalizar_ntfy(cfg.get(config_por_marco.CLAVE_NTFY))
    marco_vig = str(cfg.get("marco", "5m") or "5m")
    activos: list[str] = []
    for m in vigilados:
        ent = por_marco.get(m)
        if isinstance(ent, dict) and "ntfy_mov_activo" in ent:
            enc = bool(ent["ntfy_mov_activo"])
        elif m == marco_vig:
            enc = bool(cfg.get("ntfy_mov_activo", False))
        else:
            enc = m in movimientos_fuertes.normalizar_marcos(cfg.get("ntfy_mov_marcos")) and bool(
                cfg.get("ntfy_mov_activo", False)
            )
        if enc:
            activos.append(m)
    cfg["ntfy_mov_marcos"] = activos
    return activos


def fijar_marcos_vigilados(cfg: dict) -> None:
    """Da entrada propia a los marcos vigilados que aún no la tienen, con lo que la pantalla enseña de ellos. Sin
    ella seguirían las notificaciones del marco que se esté viendo, y cambiarían al cambiar de marco."""
    por_marco = config_por_marco.normalizar_ntfy(cfg.get(config_por_marco.CLAVE_NTFY))
    vigente = str(cfg.get("marco", "5m") or "5m")
    faltan = [m for m in _marcos_vigilados_cfg(cfg) if m != vigente and not por_marco.get(m)]
    if faltan:
        por_marco.update({m: valores_de_marco(cfg, m) for m in faltan})
        cfg[config_por_marco.CLAVE_NTFY] = por_marco


def aplicar_a_config(cfg: dict, marco: str, cambios_marco: dict, *, marco_vigente: str) -> None:
    """Actualiza `ntfy_por_marco[marco]`, el primer nivel si `marco == marco_vigente` y `ntfy_mov_marcos`."""
    por_marco = config_por_marco.normalizar_ntfy(cfg.get(config_por_marco.CLAVE_NTFY))
    actual = valores_de_marco(cfg, marco)
    actual.update(copy.deepcopy(cambios_marco))
    if "ntfy_reglas_tickers" in cambios_marco:
        actual["ntfy_tickers_especificos"] = list(actual["ntfy_reglas_tickers"].keys())
    elif "ntfy_tickers_especificos" in cambios_marco:
        reglas = {tk: actual["ntfy_reglas_tickers"].get(tk, "Ambas") for tk in actual["ntfy_tickers_especificos"]}
        actual["ntfy_reglas_tickers"] = reglas

    # Asegura que el marco vigente conserve su copia si aún no tenía entrada propia.
    if marco_vigente in MARCOS and marco_vigente not in por_marco and marco_vigente != marco:
        por_marco[marco_vigente] = valores_de_marco(cfg, marco_vigente)

    por_marco[marco] = {k: copy.deepcopy(actual[k]) for k in config_por_marco.CLAVES_NTFY_MARCO if k in actual}
    cfg[config_por_marco.CLAVE_NTFY] = por_marco

    if marco == marco_vigente:
        cfg.update(copy.deepcopy(por_marco[marco]))
        cfg["ntfy_solo_favoritos"] = bool(actual.get("ntfy_alcance") == "Solo favoritos")

    recomputar_mov_marcos(cfg)


def tema_configurado(cfg: dict) -> bool:
    """Si hay topic de ntfy, como lo resuelve Streamlit: el guardado, el que usa el motor o `NTFY_TOPIC` de
    `.streamlit/secrets.toml`. Nunca devuelve su valor."""
    if str(cfg.get("ntfy_tema") or "").strip():
        return True
    try:
        from nucleo import motor_estado

        foto = motor_estado.leer_foto_config()
        if isinstance(foto, dict) and str(foto.get("ntfy_tema") or "").strip():
            return True
    except Exception:
        pass
    try:
        import tomllib
        from pathlib import Path

        ruta = Path(__file__).resolve().parents[1] / ".streamlit" / "secrets.toml"
        if ruta.is_file():
            return bool(str(tomllib.loads(ruta.read_text(encoding="utf-8")).get("NTFY_TOPIC", "") or "").strip())
    except Exception:
        pass
    return False


def leer_vista_marco(cfg: dict, marco: str) -> dict:
    """Payload completo para `GET /api/ajustes/notificaciones/{marco}` (sin secretos)."""
    from nucleo import ajustes_avanzados
    from positions_manager import PositionManager

    marco_vig = str(cfg.get("marco", "5m") or "5m")
    gen = valores_generales(cfg)
    avz = ajustes_avanzados.valores_de_marco(cfg, marco)
    agot = bool(avz.get("deteccion_agotamiento_activa", True))
    desac_on = agot and bool(avz.get("deteccion_desaceleracion_activa", True))
    diverg_on = agot and bool(avz.get("deteccion_divergencia_activa", True))

    try:
        posiciones = [p for p in PositionManager.cargar_posiciones() if not p.get("ficticia")]
        tickers_pos = list(PositionManager.obtener_tickers_abiertos(posiciones))
    except Exception:
        tickers_pos = []

    tickers_radar = list(dict.fromkeys(str(t).strip().upper() for t in (cfg.get("tickers") or []) if str(t).strip()))
    favoritos = list(
        dict.fromkeys(str(t).strip().upper() for t in (cfg.get("favoritos_ejecucion") or []) if str(t).strip())
    )
    # Los de posiciones abiertas van aparte: fuera del Radar solo se eligen en los avisos de posiciones.
    disponibles = list(dict.fromkeys([*tickers_radar, *favoritos]))

    return {
        "marco": marco,
        "marco_vigente": marco_vig,
        "ntfy_tema_configurado": tema_configurado(cfg),
        "deteccion_desaceleracion_activa": desac_on,
        "deteccion_divergencia_activa": diverg_on,
        "marcos_sin_ajustes": marcos_sin_ajustes_motor(cfg, gen["ntfy_marcos_vigilados"]),
        "tickers_radar": tickers_radar,
        "tickers_disponibles": disponibles,
        "tickers_posiciones": tickers_pos,
        "favoritos": favoritos,
        "generales": gen,
        "marco_valores": valores_de_marco(cfg, marco),
    }
