"""🎯 Alertas de precio desde la API: lectura de precios/niveles rápidos y CRUD seguro, sin Streamlit.

Reutiliza las mismas validaciones de precio y niveles rápidos que `ui/sidebar_alertas_ntfy.py`, persiste
en `user_config.csv`, sincroniza la foto del motor (`motor_estado`), marca `config_externa` para Streamlit
y olvida el historial de disparo en disco (`ntfy_estado.olvidar_alerta_precio`) al editar, reactivar o borrar.

Este módulo NO importa streamlit ni ui/.
"""
from __future__ import annotations

import copy
from datetime import datetime
import uuid
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from nucleo import config_persistencia, motor_estado, ntfy_estado, pares, saltos

_TZ_NY = ZoneInfo("America/New_York")
CONDICIONES_VALIDAS = (">=", "<=")
MARCOS = ("5m", "15m", "1h", "4h", "1D", "1W")


class ErrorAlerta(ValueError):
    """Error de validación de una alerta de precio (status HTTP 422 o 404)."""

    def __init__(self, mensaje: str, *, status: int = 422):
        super().__init__(mensaje)
        self.status = status


def _ahora_ny_str() -> str:
    return datetime.now(_TZ_NY).strftime("%Y-%m-%d %H:%M NY")


def _datos_mtf_desde_paquete(paquete: dict | None) -> dict:
    """Combina velas intradía y diarias publicadas por el motor en el formato `{ticker: {marco: df}}`."""
    if not isinstance(paquete, dict):
        return {}
    intra = paquete.get("intra") if isinstance(paquete.get("intra"), dict) else {}
    diario = paquete.get("diario") if isinstance(paquete.get("diario"), dict) else {}
    salida: dict = {}
    for tk in set(intra) | set(diario):
        tk_u = str(tk).strip().upper()
        if not tk_u:
            continue
        info: dict = {}
        if isinstance(intra.get(tk), dict):
            info.update(intra[tk])
        if isinstance(diario.get(tk), dict):
            info.update(diario[tk])
        if info:
            salida[tk_u] = info
    return salida


def obtener_ultimo_precio(paquete: dict | None, ticker: str) -> float | None:
    """Último precio de cierre publicado por el motor para `ticker`."""
    tk_u = str(ticker or "").strip().upper()
    if not tk_u or not isinstance(paquete, dict):
        return None
    cuadro = paquete.get("cuadro")
    if isinstance(cuadro, pd.DataFrame) and not cuadro.empty and "Ticker" in cuadro.columns:
        sub = cuadro[cuadro["Ticker"].astype(str).str.strip().str.upper() == tk_u]
        if not sub.empty:
            for col in ("Precio", "Ultimo_Precio", "Close"):
                if col in sub.columns:
                    try:
                        val = float(sub.iloc[-1][col])
                        if np.isfinite(val) and val > 0:
                            return val
                    except (TypeError, ValueError):
                        pass
    datos_mtf = _datos_mtf_desde_paquete(paquete)
    info = datos_mtf.get(tk_u)
    if isinstance(info, dict):
        for marco in MARCOS:
            df = info.get(marco)
            if isinstance(df, pd.DataFrame) and not df.empty and "Close" in df.columns:
                serie = pd.to_numeric(df["Close"], errors="coerce").dropna()
                if not serie.empty:
                    val = float(serie.iloc[-1])
                    if np.isfinite(val) and val > 0:
                        return val
    return None


def condicion_se_cumple(condicion: str, precio_obj: float, precio_actual: float | None) -> bool:
    if precio_actual is None or precio_actual <= 0:
        return True
    cond = str(condicion).strip()
    if cond == ">=":
        return float(precio_actual) >= float(precio_obj)
    if cond == "<=":
        return float(precio_actual) <= float(precio_obj)
    return True


def _precio(precio: float, ticker: str) -> str:
    return pares.texto(precio, ticker) if pares.clase(ticker) else f"${precio:.2f}"


def obtener_niveles_rapidos(
    paquete: dict | None, ticker: str, marco: str, precio_actual: float | None, cfg: dict | None = None
) -> list[dict]:
    """Niveles clave (Máx/Mín/Cierre ayer, PM, semanal) + VWAP/EMA9/EMA21 para alertas en 1 clic."""
    if precio_actual is None or not np.isfinite(precio_actual) or precio_actual <= 0.0:
        return []
    tk_u = str(ticker or "").strip().upper()
    datos_mtf = _datos_mtf_desde_paquete(paquete)
    info_tk = datos_mtf.get(tk_u)
    if not isinstance(info_tk, dict):
        return []

    marco_str = str(marco or "5m").strip()
    if marco_str not in MARCOS:
        marco_str = "5m"
    niveles_raw: dict[str, float] = {}

    try:
        from intraday_advisor import MultiTimeframeIntradayAdvisor

        niv_clave = MultiTimeframeIntradayAdvisor.extraer_niveles_clave(info_tk, marco_str, tk_u)
        if isinstance(niv_clave, dict):
            niveles_raw.update(niv_clave)
    except Exception:
        pass

    df_m = info_tk.get(marco_str)
    if not isinstance(df_m, pd.DataFrame) or df_m.empty:
        for alt in MARCOS:
            cand = info_tk.get(alt)
            if isinstance(cand, pd.DataFrame) and not cand.empty:
                df_m = cand
                break

    if isinstance(df_m, pd.DataFrame) and not df_m.empty:
        df_m = saltos.velas(df_m, saltos.activo(cfg, marco_str))
        etq_vwap = "Ref Vol (20)" if marco_str in ("4h", "1D", "1W") else "VWAP"
        for col, nombre in (("VWAP", etq_vwap), ("EMA_9", "EMA 9"), ("EMA_21", "EMA 21")):
            if col in df_m.columns:
                serie = pd.to_numeric(df_m[col], errors="coerce").dropna()
                if not serie.empty:
                    val = float(serie.iloc[-1])
                    if np.isfinite(val) and val > 0.0:
                        niveles_raw[nombre] = pares.redondear(val, tk_u)

    opciones: list[dict] = []
    for nombre, val in niveles_raw.items():
        try:
            nivel_f = pares.redondear(val, tk_u)
        except (TypeError, ValueError):
            continue
        if not np.isfinite(nivel_f) or nivel_f <= 0.0:
            continue
        if abs(nivel_f - float(precio_actual)) < pares.paso_precio(precio_actual, tk_u):
            continue
        cond = ">=" if nivel_f > float(precio_actual) else "<="
        opciones.append(
            {
                "nombre": str(nombre),
                "precio": nivel_f,
                "condicion": cond,
                "etiqueta": f"{nombre} ({cond} {_precio(nivel_f, tk_u)})",
            }
        )
    return opciones


def estado_alertas(cfg: dict, paquete: dict | None, *, ticker: str | None = None, marco: str = "5m") -> dict:
    """Devuelve estado actual de alertas, precios disponibles y niveles rápidos del ticker elegido."""
    tickers_cfg = [str(t).strip().upper() for t in (cfg.get("tickers") or []) if str(t).strip()]
    activas = list(cfg.get("alertas_precio_activas") or [])
    disparadas = list(cfg.get("alertas_precio_disparadas") or [])
    tks_alertas = [str(a.get("ticker", "")).strip().upper() for a in (*activas, *disparadas) if a.get("ticker")]
    opciones = list(dict.fromkeys([*tickers_cfg, *tks_alertas])) or ["SPY"]
    tk_sel = str(ticker or opciones[0]).strip().upper()
    if tk_sel not in opciones:
        opciones.append(tk_sel)

    precio_sel = obtener_ultimo_precio(paquete, tk_sel)
    niveles = obtener_niveles_rapidos(paquete, tk_sel, marco, precio_sel, cfg)
    foto = motor_estado.leer_foto_config() or {}
    pausadas = [str(x) for x in (foto.get("alertas_pausadas_ids") or [])]

    return {
        "ntfy_alertas_precio": bool(cfg.get("ntfy_alertas_precio", True)),
        "ntfy_movil_alertas": bool(cfg.get("ntfy_movil_alertas", True)),
        "browser_notif_alertas": bool(cfg.get("browser_notif_alertas", False)),
        "activas": activas,
        "disparadas": disparadas,
        "pausadas_ids": pausadas,
        "opciones_ticker": opciones,
        "ticker_seleccionado": tk_sel,
        "precio_actual": pares.exacto(precio_sel, tk_sel) if precio_sel is not None else None,
        "niveles_rapidos": niveles,
    }


def _sincronizar_foto_alertas(cfg: dict, *, pausar_id: tuple[str, bool] | None = None) -> None:
    foto = motor_estado.leer_foto_config()
    if not isinstance(foto, dict) or not isinstance(foto.get("params"), dict):
        return
    foto = dict(foto)
    params = copy.deepcopy(foto["params"])
    params["alertas_precio_activas"] = copy.deepcopy(cfg.get("alertas_precio_activas") or [])
    params["alertas_precio_disparadas"] = copy.deepcopy(cfg.get("alertas_precio_disparadas") or [])
    foto["params"] = params
    if pausar_id is not None:
        aid, pausar = pausar_id
        actuales = set(str(x) for x in (foto.get("alertas_pausadas_ids") or []))
        if pausar:
            actuales.add(aid)
        else:
            actuales.discard(aid)
        foto["alertas_pausadas_ids"] = sorted(actuales)
    motor_estado.guardar_foto_config(foto)


def crear_alerta(
    ticker: str,
    condicion: str,
    precio_objetivo: float,
    *,
    nivel: str = "",
    paquete: dict | None = None,
) -> dict:
    from nucleo import config_escritura

    tk_u = str(ticker or "").strip().upper()
    cond = str(condicion or "").strip()
    if not tk_u:
        raise ErrorAlerta("Debes indicar un ticker.")
    if cond not in CONDICIONES_VALIDAS:
        raise ErrorAlerta("Condición inválida: usa '>=' o '<='.")
    try:
        precio_f = pares.exacto(precio_objetivo, tk_u)
    except (TypeError, ValueError) as exc:
        raise ErrorAlerta("El precio objetivo debe ser un número válido.") from exc
    if not np.isfinite(precio_f) or precio_f <= 0:
        raise ErrorAlerta("El precio objetivo debe ser mayor que 0.")

    precio_act = obtener_ultimo_precio(paquete, tk_u)
    if precio_act is None or precio_act <= 0:
        raise ErrorAlerta(
            f"No se pudo crear la alerta de {tk_u}: no hay un precio actual disponible para validar que la condición no esté activa."
        )
    if condicion_se_cumple(cond, precio_f, precio_act):
        raise ErrorAlerta(
            f"No se creó {tk_u} ({cond} {_precio(precio_f, tk_u)}): el precio actual ({_precio(precio_act, tk_u)}) ya cumple la condición."
        )

    with config_escritura._LOCK:
        cfg = config_persistencia.cargar_configuracion()
        activas = list(cfg.get("alertas_precio_activas") or [])
        if nivel:
            ya_existe = any(
                str(x.get("ticker", "")).strip().upper() == tk_u
                and str(x.get("condicion", "")).strip() == cond
                and abs(float(x.get("precio_objetivo", 0.0)) - precio_f) < 0.005
                for x in activas
            )
            if ya_existe:
                raise ErrorAlerta(f"Ya existe una alerta activa para {tk_u} ({cond} {_precio(precio_f, tk_u)}).")

        nueva = {
            "id": f"alerta_{uuid.uuid4().hex[:8]}",
            "ticker": tk_u,
            "condicion": cond,
            "precio_objetivo": precio_f,
            "nivel": str(nivel or "").strip(),
            "creada_en": _ahora_ny_str(),
            "disparada_en": "",
            "precio_disparo": None,
        }
        activas.append(nueva)
        cfg["alertas_precio_activas"] = activas
        config_persistencia.guardar_configuracion(cfg)
        _sincronizar_foto_alertas(cfg)
        motor_estado.marcar_config_externa("api")
    return nueva


def editar_alerta(
    alerta_id: str,
    condicion: str,
    precio_objetivo: float,
    *,
    mantener_pausada: bool = False,
    paquete: dict | None = None,
) -> dict:
    from nucleo import config_escritura

    aid = str(alerta_id or "").strip()
    cond = str(condicion or "").strip()
    if cond not in CONDICIONES_VALIDAS:
        raise ErrorAlerta("Condición inválida: usa '>=' o '<='.")
    try:
        precio_f = float(precio_objetivo)
    except (TypeError, ValueError) as exc:
        raise ErrorAlerta("El precio objetivo debe ser un número válido.") from exc
    if not np.isfinite(precio_f) or precio_f <= 0:
        raise ErrorAlerta("El precio objetivo debe ser mayor que 0.")

    with config_escritura._LOCK:
        cfg = config_persistencia.cargar_configuracion()
        activas = list(cfg.get("alertas_precio_activas") or [])
        disparadas = list(cfg.get("alertas_precio_disparadas") or [])

        es_activa = any(str(a.get("id")) == aid for a in activas)
        es_disparada = any(str(a.get("id")) == aid for a in disparadas)
        if not es_activa and not es_disparada:
            raise ErrorAlerta(f"Alerta no encontrada: {aid}", status=404)

        lista = activas if es_activa else disparadas
        objetivo = next(a for a in lista if str(a.get("id")) == aid)
        tk_u = str(objetivo.get("ticker", "")).strip().upper()
        precio_f = pares.exacto(precio_f, tk_u)
        if precio_f <= 0:
            raise ErrorAlerta("El precio objetivo debe ser mayor que 0.")

        if not (es_activa and mantener_pausada):
            precio_act = obtener_ultimo_precio(paquete, tk_u)
            if precio_act is None or precio_act <= 0:
                raise ErrorAlerta(
                    f"No se guardaron los cambios de {tk_u}: no hay un precio actual disponible para validar la condición."
                )
            if condicion_se_cumple(cond, precio_f, precio_act):
                raise ErrorAlerta(
                    f"No se guardó {tk_u} ({cond} {_precio(precio_f, tk_u)}): el precio actual ({_precio(precio_act, tk_u)}) ya cumple la condición."
                )

        actualizada = {**objetivo, "condicion": cond, "precio_objetivo": precio_f}
        if es_activa:
            cfg["alertas_precio_activas"] = [actualizada if str(a.get("id")) == aid else a for a in activas]
        else:
            cfg["alertas_precio_disparadas"] = [actualizada if str(a.get("id")) == aid else a for a in disparadas]

        config_persistencia.guardar_configuracion(cfg)
        ntfy_estado.olvidar_alerta_precio(aid)
        _sincronizar_foto_alertas(cfg, pausar_id=(aid, bool(es_activa and mantener_pausada)))
        motor_estado.marcar_config_externa("api")
    return actualizada


def reactivar_alerta(alerta_id: str, *, paquete: dict | None = None) -> dict:
    from nucleo import config_escritura

    aid = str(alerta_id or "").strip()
    with config_escritura._LOCK:
        cfg = config_persistencia.cargar_configuracion()
        activas = list(cfg.get("alertas_precio_activas") or [])
        disparadas = list(cfg.get("alertas_precio_disparadas") or [])
        objetivo = next((d for d in disparadas if str(d.get("id")) == aid), None)
        if objetivo is None:
            raise ErrorAlerta(f"Alerta disparada no encontrada: {aid}", status=404)

        tk_u = str(objetivo.get("ticker", "")).strip().upper()
        cond = str(objetivo.get("condicion", ">=")).strip()
        precio_f = float(objetivo.get("precio_objetivo", 0.0))
        precio_act = obtener_ultimo_precio(paquete, tk_u)
        if precio_act is None or precio_act <= 0:
            raise ErrorAlerta(
                f"No se pudo validar el precio actual de {tk_u}. Espera a que carguen los datos y vuelve a intentar."
            )
        if condicion_se_cumple(cond, precio_f, precio_act):
            raise ErrorAlerta(
                f"No se reactivó {tk_u} ({cond} {_precio(precio_f, tk_u)}): el precio actual ({_precio(precio_act, tk_u)}) sigue cumpliendo la condición."
            )

        reactivada = {**objetivo, "disparada_en": "", "precio_disparo": None}
        cfg["alertas_precio_disparadas"] = [d for d in disparadas if str(d.get("id")) != aid]
        cfg["alertas_precio_activas"] = [*activas, reactivada]
        config_persistencia.guardar_configuracion(cfg)
        ntfy_estado.olvidar_alerta_precio(aid)
        _sincronizar_foto_alertas(cfg, pausar_id=(aid, False))
        motor_estado.marcar_config_externa("api")
    return reactivada


def borrar_alerta(alerta_id: str) -> bool:
    from nucleo import config_escritura

    aid = str(alerta_id or "").strip()
    with config_escritura._LOCK:
        cfg = config_persistencia.cargar_configuracion()
        activas = list(cfg.get("alertas_precio_activas") or [])
        disparadas = list(cfg.get("alertas_precio_disparadas") or [])
        nuevas_act = [a for a in activas if str(a.get("id")) != aid]
        nuevas_disp = [d for d in disparadas if str(d.get("id")) != aid]
        if len(nuevas_act) == len(activas) and len(nuevas_disp) == len(disparadas):
            raise ErrorAlerta(f"Alerta no encontrada: {aid}", status=404)
        cfg["alertas_precio_activas"] = nuevas_act
        cfg["alertas_precio_disparadas"] = nuevas_disp
        config_persistencia.guardar_configuracion(cfg)
        ntfy_estado.olvidar_alerta_precio(aid)
        _sincronizar_foto_alertas(cfg, pausar_id=(aid, False))
        motor_estado.marcar_config_externa("api")
    return True
