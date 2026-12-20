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

from nucleo import config_persistencia, config_por_marco, motor_estado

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
    "sync_buffer_seg": ("int", 5, 60, 5),
    "horario_extendido": ("bool",),
    "periodo": ("opcion", ("5d", "10d", "1mo", "60d")),
    # 💼 Gestión de Riesgo (lo que es tuyo, no del marco)
    "gestion_riesgo_activa": ("bool",),
    "capital": ("float", 500.0, 5_000_000.0, None),
    "riesgo_pct": ("float", 0.1, 15.0, None),  # en % como el control (0.5 = 0,5 %)
    "exposicion_max_pct": ("float", 10.0, 100.0, 5.0),
    "permitir_fraccionadas": ("bool",),
    "limite_perdida_diaria_activo": ("bool",),
    "limite_perdida_diaria_tipo": ("opcion", ("%", "$")),
    "limite_perdida_diaria_valor": ("float", 0.1, 1_000_000.0, None),
    "limite_perdidas_seguidas": ("int", 0, 20, 1),
    "limite_perdida_incluir_flotante": ("bool",),
}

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
        raise ValueError(f"debe estar entre {minimo:g} y {maximo:g}")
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
    """Lista de tickers en mayúsculas, sin repetidos ni vacíos, en el orden dado."""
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
    if not vistos:
        raise ErrorCambios({"tickers": "el radar necesita al menos un activo"})
    return vistos


def validar_cambios(compartidos: dict | None, stop: dict | None, marco_stop: str | None) -> tuple[dict, dict]:
    """Valida y normaliza. Lanza ErrorCambios con un mensaje por clave si algo no es válido."""
    errores: dict[str, str] = {}
    ok_comp: dict = {}
    ok_stop: dict = {}
    for k, v in (compartidos or {}).items():
        if k == "tickers":
            try:
                ok_comp["tickers"] = normalizar_tickers(v)
            except ErrorCambios as e:
                errores.update(e.errores)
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
    if errores:
        raise ErrorCambios(errores)
    return ok_comp, ok_stop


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
    from nucleo.firmas_eval import CLAVES_IGNORAR_EVAL

    def _snap(p):
        return {k: v for k, v in p.items() if k not in CLAVES_IGNORAR_EVAL}

    a = json.dumps(_snap(params_antes), sort_keys=True, default=str)
    b = json.dumps(_snap(params_despues), sort_keys=True, default=str)
    if a == b or firma_antes is None:
        return firma_antes
    return b


def _actualizar_foto_motor(comp: dict, marco_stop: str | None, stop: dict) -> bool:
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
        else:
            params[k] = copy.deepcopy(v)
    if stop and marco_stop:
        _aplicar_stop_a_config(params, marco_stop, stop, marco_vigente=str(params.get("marco", "")))
    foto = dict(foto)
    foto["params"] = params
    foto["firma_eval"] = _firma_eval_nueva(antes, params, foto.get("firma_eval"))
    motor_estado.guardar_foto_config(foto)
    return True


def aplicar_cambios(
    compartidos: dict | None = None,
    stop: dict | None = None,
    marco_stop: str | None = None,
) -> dict:
    """Valida, guarda en el archivo de configuración, avisa al motor y a Streamlit. Devuelve un resumen.

    Lanza ErrorCambios si algún valor no es válido (en ese caso no se guarda nada).
    """
    comp, stp = validar_cambios(compartidos, stop, marco_stop)
    if not comp and not stp:
        return {"guardado": False, "claves": [], "motor_avisado": False}
    with _LOCK:
        cfg = config_persistencia.cargar_configuracion()
        cfg.update(copy.deepcopy(comp))
        if stp:
            _aplicar_stop_a_config(cfg, str(marco_stop), stp, marco_vigente=str(cfg.get("marco", "")))
        config_persistencia.guardar_configuracion(cfg)
        motor_avisado = _actualizar_foto_motor(comp, marco_stop, stp)
        motor_estado.marcar_config_externa("api")
    return {
        "guardado": True,
        "claves": sorted([*comp, *stp]),
        "motor_avisado": motor_avisado,
    }
