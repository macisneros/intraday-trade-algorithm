"""Pestaña 5️⃣: historial de señales registradas.

- `GET /api/senales`: señales grabadas con su seguimiento actual (Var %, MFE/MAE, Estado), calculado
  con las velas publicadas por el motor. No guarda nada: la interfaz Streamlit es la que congela los resultados.
- `GET /api/senales/{id}/detalle`: Contexto Macro y Ajustes Avanzados grabados con la señal.
- `PATCH /api/senales/{id}`: marca **Operada** o cambia la **Nota** (lo único editable, igual que en Streamlit).

Eliminar señales y vaciar el historial siguen en Streamlit, porque allí se evita volver a grabarlas.
"""
from __future__ import annotations

import copy
import json
import threading
import time
from collections import OrderedDict

import pandas as pd
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from api import turnos
from api.lectura_segura import leer_con_reintento, leer_paquete_datos_vivo_seguro
from api.rutas.ajustes import _exigir_origen_local
from api.rutas.radar import _silenciar_avisos_streamlit, _unir_marcos
from api.seguridad import sanear_json
from nucleo import config_escritura, config_persistencia, motor_estado
from nucleo.firmas_eval import firma_muestra
from nucleo.senales_detalle import texto_ajustes_avanzados, texto_contexto_macro

router = APIRouter(prefix="/api", tags=["senales"])

COLUMNAS = [
    "id",
    "fecha_ny",
    "hora_ny",
    "ticker",
    "marco",
    "veredicto",
    "origen",
    "precio_senal",
    "precio_actual",
    "var_pct",
    "max_favor_pct",
    "max_contra_pct",
    "estado",
    "confluencia",
    "setup",
    "regimen",
    "espacio",
    "objetivo_r",
    "metodo_r",
    "rvol",
    "contexto_macro",
    "ajustes_avanzados",
    "operada",
    "nota",
]

_CACHE: "OrderedDict[tuple, pd.DataFrame]" = OrderedDict()
_CACHE_VELAS_CAL: "OrderedDict[tuple, pd.DataFrame]" = OrderedDict()
# Los 6 marcos y algunos ajustes anteriores, para que deshacer un cambio no recalcule nada.
_MAX_VELAS_CAL = 18
_LOCK = threading.Lock()


class SenalesResponse(BaseModel):
    disponible: bool
    motivo: str = ""
    grabacion_en_vivo: bool = False
    grabacion_retrospectiva: bool = False
    velas_disponibles: bool = False
    filas: list[dict] = []


class DetalleSenal(BaseModel):
    id: str
    etiqueta: str
    con_snapshot: bool
    macro_activo: bool = True
    texto_macro: str = ""
    eventos: list[dict] = []
    texto_ajustes: str = ""


class PeticionCsv(BaseModel):
    ids: list[str]


# Mismas columnas y orden que «⬇️ Descargar CSV» de Streamlit.
COLUMNAS_CSV = [c for c in COLUMNAS if c != "id"]
COLUMNAS_CSV.insert(COLUMNAS_CSV.index("operada"), "config_snapshot")


class CambioSenal(BaseModel):
    operada: bool | None = None
    nota: str | None = None


class EliminarSenalesBody(BaseModel):
    ids: list[str] = Field(..., min_length=1)


class VaciarSenalesBody(BaseModel):
    confirmar: bool = False


def limpiar_cache_senales() -> None:
    with _LOCK:
        _CACHE.clear()
        _CACHE_VELAS_CAL.clear()


_LOCK_CALC_VELAS = turnos.Turno()


def velas_calibracion_en_cache(
    marco: str, firma_r: str, firma_m: tuple[str, str], datos_id: str | None, otro_macro: bool = False
):
    """Muestra de velas ya calculada para esta descarga o, si no, la más reciente del mismo marco, 1R y ajustes
    (sirve mientras se recalcula con la vela nueva). `firma_m`: `firmas_eval.firma_muestra`; con `otro_macro` vale
    también la de otro contexto macro. Devuelve (df | None, es_de_esta_descarga)."""
    clave = (str(marco), firma_r, firma_m, str(datos_id))
    with _LOCK:
        df_v = _CACHE_VELAS_CAL.get(clave)
        if isinstance(df_v, pd.DataFrame):
            return (df_v if not df_v.empty else None), True
        previas = list(reversed(_CACHE_VELAS_CAL))
        iguales = [k for k in previas if k[:3] == clave[:3]]
        if not iguales and otro_macro:
            iguales = [k for k in previas if k[:2] == clave[:2] and k[2][0] == firma_m[0]]
        if iguales:
            df_o = _CACHE_VELAS_CAL[iguales[0]]
            return (df_o if isinstance(df_o, pd.DataFrame) and not df_o.empty else None), False
    return None, False


def muestra_velas_calibracion(
    marco_norm: str,
    cfg_r: dict,
    datos_id,
    datos_mtf: dict,
    params_cfg: dict,
    estado_ui_cal: dict,
    foto,
    paquete,
    recalibrar: bool = False,
    invalidar_radar: bool = True,
):
    """Muestra histórica de velas actuales para calibrar (cacheada por marco, 1R, ajustes y descarga).

    La usan 5️⃣ Calibración y el Radar, para que la Prob. Éxito no dependa de haber abierto antes 5️⃣. Solo se
    recalcula con velas nuevas o con un ajuste que la cambie (`firmas_eval.firma_muestra`)."""
    from advisor.calibracion_probabilidad import CalibradorProbabilidad
    from intraday_advisor import MultiTimeframeIntradayAdvisor

    clave_v = (marco_norm, cfg_r["firma"], firma_muestra(params_cfg, estado_ui_cal, datos_mtf), str(datos_id))
    with _LOCK:
        df_velas = None if recalibrar else _CACHE_VELAS_CAL.get(clave_v)
    if df_velas is not None:
        return df_velas
    with _LOCK_CALC_VELAS:
        # Otra petición pudo calcularla mientras esperábamos.
        with _LOCK:
            df_velas = None if recalibrar else _CACHE_VELAS_CAL.get(clave_v)
        if df_velas is not None:
            return df_velas
        advisor = None
        if isinstance(foto, dict) and isinstance(paquete, dict):
            try:
                from api.rutas.radar import _tableros_de_marco

                advisor, _, _, _ = _tableros_de_marco(
                    paquete, foto, params_cfg, estado_ui_cal, datos_mtf, marco_norm
                )
            except Exception:
                advisor = None
        if advisor is None:
            adv_kwargs = {
                "filtros_combustible_activos": bool(params_cfg.get("filtros_combustible_activos", False)),
                "rvol_min_senal": float(params_cfg.get("rvol_min_senal", 1.10)),
                "rvol_min_ruptura": float(params_cfg.get("rvol_min_ruptura", 1.25)),
                "rango_orb_min_pct": float(params_cfg.get("rango_orb_min_pct", 0.25)),
                "filtro_calidad_vela": bool(params_cfg.get("filtro_calidad_vela", True)),
            }
            if params_cfg.get("umbral_veredicto") is not None:
                adv_kwargs["umbral_veredicto"] = float(params_cfg["umbral_veredicto"])
            advisor = MultiTimeframeIntradayAdvisor(**adv_kwargs)
        # La pausa por noticia es de ahora: las velas pasadas no se juzgan con ella (dejaría la muestra vacía).
        advisor = copy.copy(advisor)
        advisor.pausa_inmediata_noticia = False
        opciones = {
            "marco": marco_norm,
            "max_velas": 180,
            "mult_atr_sl": float(cfg_r["sl_cfg"].get("mult_atr_sl", 1.50)),
            "objetivo_r": cfg_r["objetivo_r"],
            "sl_cfg": cfg_r["sl_cfg"],
        }
        df_velas = None
        if not params_cfg.get("modo_replay"):
            from api import evaluacion_paralela

            df_velas = evaluacion_paralela.muestra_historica(advisor, datos_mtf, **opciones)
        if df_velas is None:
            df_velas = CalibradorProbabilidad.generar_muestra_historica_desde_mtf(
                advisor=advisor, datos_mtf=datos_mtf, **opciones
            )
        with _LOCK:
            _CACHE_VELAS_CAL[clave_v] = df_velas
            while len(_CACHE_VELAS_CAL) > _MAX_VELAS_CAL:
                _CACHE_VELAS_CAL.popitem(last=False)
        if invalidar_radar:
            _invalidar_cache_cal_radar()
    return df_velas


def _invalidar_cache_cal_radar() -> None:
    try:
        from api.rutas import radar as _radar

        with _radar._CACHE_LOCK:
            _radar._CACHE_CAL.clear()
            _radar._CACHE_RESP_RADAR.clear()
    except Exception:
        pass


def _suprimir_claves_en_foto(df_borradas: pd.DataFrame | None) -> None:
    """Registra en `foto['claves_suprimidas']` las señales borradas para que el motor/radar no las vuelva a grabar."""
    if not isinstance(df_borradas, pd.DataFrame) or df_borradas.empty:
        return
    nuevas: set[tuple[str, str, str, str]] = set()
    for _, fila in df_borradas.iterrows():
        nuevas.add(
            (
                str(fila.get("fecha_ny", "")).strip(),
                str(fila.get("marco", "")).strip(),
                str(fila.get("ticker", "")).strip().upper(),
                str(fila.get("veredicto", "")).strip().upper(),
            )
        )
    if not nuevas:
        return
    try:
        foto = motor_estado.leer_foto_config()
        if isinstance(foto, dict):
            foto_n = dict(foto)
            prev = set(foto_n.get("claves_suprimidas") or ())
            foto_n["claves_suprimidas"] = prev | nuevas
            motor_estado.guardar_foto_config(foto_n)
    except Exception:
        pass


def _formatear_cfg_r_grabada(cfg: dict) -> str:
    """Etiqueta legible de una configuración de 1R grabada (paridad con `ui/tab_historial_view.py`)."""
    metodo = str(cfg.get("metodo_sl", "-"))
    if cfg.get("_solo_metodo"):
        return f"{metodo} (parámetros no grabados)"

    def _piso() -> str:
        return f"Piso {float(cfg.get('piso_sl_pct', 0)):g}{cfg.get('tipo_piso_sl', '%')}"

    partes = [metodo]
    if metodo == "ATR + Piso mínimo":
        partes += [f"ATR×{float(cfg.get('mult_atr_sl', 0)):g}", _piso()]
    elif metodo == "Porcentaje fijo del precio":
        partes += [f"SL {float(cfg.get('sl_pct_fijo', 0)):g}%"]
    elif metodo == "Estructura reciente":
        partes += [f"Lookback {int(cfg.get('lookback_estructura_sl', 0))}", _piso()]
    elif metodo == "Rango de velas / canal":
        partes += [
            f"Lookback {int(cfg.get('lookback_estructura_sl', 0))}",
            f"Rango×{float(cfg.get('mult_rango_sl', 0)):g}",
            _piso(),
        ]
    elif metodo == "Rango ORB":
        partes += [f"ORB×{float(cfg.get('mult_rango_sl', 0)):g}", _piso()]
    elif metodo == "Bandas de volatilidad":
        partes += [_piso()]
    partes.append(f"Delta {float(cfg.get('delta_sl_valor', 0)):g}{cfg.get('tipo_delta_sl', '%')}")
    return " · ".join(partes)


def _firma(df: pd.DataFrame) -> tuple:
    return (len(df), int(pd.util.hash_pandas_object(df.astype(str), index=True).sum()))


def _evaluado(df_hist: pd.DataFrame) -> tuple[pd.DataFrame, bool]:
    """Historial con el seguimiento actual (sin persistir), reutilizado si no cambió nada en el último minuto."""
    from signal_history import SignalHistoryManager

    meta, paquete = leer_paquete_datos_vivo_seguro()
    datos_mtf = None
    datos_id = None
    if isinstance(meta, dict) and isinstance(paquete, dict):
        datos_mtf = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
        datos_id = str(meta.get("id"))
    clave = (_firma(df_hist), datos_id, int(time.time() // 60))
    with _LOCK:
        if clave in _CACHE:
            return _CACHE[clave].copy(), bool(datos_mtf)
    from api.rutas.replay import leer_estado_replay_memoria

    en_rep, _, _ = leer_estado_replay_memoria()
    df_eval = SignalHistoryManager.evaluar_historial_con_datos(
        df_hist, datos_mtf, persistir_resueltas=(not en_rep)
    )
    with _LOCK:
        _CACHE[clave] = df_eval
        while len(_CACHE) > 4:
            _CACHE.popitem(last=False)
    return df_eval.copy(), bool(datos_mtf)


@router.get("/senales", response_model=SenalesResponse)
def obtener_senales() -> SenalesResponse:
    """Señales registradas (más recientes primero) con su resultado actual."""
    from signal_history import SignalHistoryManager

    _silenciar_avisos_streamlit()
    from api.rutas.replay import leer_estado_replay_memoria, leer_grabar_retro_memoria
    from nucleo import config_persistencia

    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    modo_replay_act, _, _ = leer_estado_replay_memoria(cfg)
    params_g = (foto or {}).get("params") if isinstance(foto, dict) and isinstance(foto.get("params"), dict) else cfg
    grabando = bool(params_g.get("grabar_senales", False)) and not modo_replay_act
    grabando_retro = bool(leer_grabar_retro_memoria()) if modo_replay_act else False
    df_hist = leer_con_reintento(SignalHistoryManager.cargar_historial, por_defecto=None)
    if not isinstance(df_hist, pd.DataFrame):
        return SenalesResponse(
            disponible=False,
            motivo="No se pudo leer el historial de señales.",
            grabacion_en_vivo=grabando,
            grabacion_retrospectiva=grabando_retro,
        )
    if df_hist.empty:
        return SenalesResponse(disponible=True, grabacion_en_vivo=grabando, grabacion_retrospectiva=grabando_retro)
    df_eval, con_velas = _evaluado(df_hist)
    df_eval = df_eval.sort_values(by=["fecha_ny", "hora_ny"], ascending=[False, False]).reset_index(drop=True)
    for col, defecto in (("origen", "En vivo"), ("objetivo_r", ""), ("metodo_r", "")):
        if col not in df_eval.columns:
            df_eval[col] = defecto
    df_eval["origen"] = df_eval["origen"].fillna("En vivo")
    df_eval["operada"] = df_eval["operada"].fillna(False).astype(bool)
    df_eval["nota"] = df_eval["nota"].fillna("").astype(str)
    filas = [sanear_json(f) for f in df_eval.reindex(columns=COLUMNAS).to_dict(orient="records")]
    return SenalesResponse(
        disponible=True,
        grabacion_en_vivo=grabando,
        grabacion_retrospectiva=grabando_retro,
        velas_disponibles=con_velas,
        filas=filas,
    )


@router.get("/senales/{senal_id}/detalle", response_model=DetalleSenal)
def detalle_senal(senal_id: str) -> DetalleSenal:
    """Contexto Macro y Ajustes Avanzados que estaban activos al grabar la señal."""
    from signal_history import SignalHistoryManager

    df = leer_con_reintento(SignalHistoryManager.cargar_historial, por_defecto=None)
    if not isinstance(df, pd.DataFrame) or df.empty or senal_id not in set(df["id"].astype(str)):
        raise HTTPException(status_code=404, detail="Señal no encontrada.")
    fila = df[df["id"].astype(str) == senal_id].iloc[0]
    etiqueta = f"{fila['fecha_ny']} {fila['hora_ny']} · {fila['ticker']} ({fila['marco']}) · {fila['veredicto']} [{fila['id']}]"
    snap_raw = str(fila.get("config_snapshot", "") or "").strip()
    if not snap_raw:
        return DetalleSenal(id=senal_id, etiqueta=etiqueta, con_snapshot=False)
    try:
        snap = json.loads(snap_raw)
    except Exception:
        snap = {}
    cm = snap.get("contexto_macro", {}) if isinstance(snap, dict) else {}
    av = snap.get("ajustes_avanzados", {}) if isinstance(snap, dict) else {}
    activo = bool(cm.get("activo", True))
    return DetalleSenal(
        id=senal_id,
        etiqueta=etiqueta,
        con_snapshot=True,
        macro_activo=activo,
        texto_macro=texto_contexto_macro(cm) if activo else "",
        eventos=[sanear_json(e) for e in (cm.get("eventos_activos") or []) if isinstance(e, dict)] if activo else [],
        texto_ajustes=texto_ajustes_avanzados(av),
    )


@router.patch("/senales/{senal_id}")
def cambiar_senal(senal_id: str, cambio: CambioSenal, request: Request) -> dict:
    """Guarda Operada / Nota de una señal (leer-modificar-escribir bajo el bloqueo del historial)."""
    from signal_history import SignalHistoryManager

    _exigir_origen_local(request)
    if cambio.operada is None and cambio.nota is None:
        raise HTTPException(status_code=422, detail="Nada que cambiar.")
    if cambio.nota is not None and len(cambio.nota) > 2000:
        raise HTTPException(status_code=422, detail="La nota es demasiado larga (máx. 2000 caracteres).")
    with SignalHistoryManager.bloqueo_historial():
        df = SignalHistoryManager.cargar_historial(estricto=True)
        ids = df["id"].astype(str) if not df.empty else pd.Series(dtype=str)
        if df.empty or senal_id not in set(ids):
            raise HTTPException(status_code=404, detail="Señal no encontrada.")
        idx = df.index[ids == senal_id][0]
        hubo = False
        if cambio.operada is not None and bool(df.at[idx, "operada"]) != cambio.operada:
            df.at[idx, "operada"] = cambio.operada
            hubo = True
        if cambio.nota is not None and str(df.at[idx, "nota"]) != cambio.nota:
            df.at[idx, "nota"] = cambio.nota
            hubo = True
        if hubo:
            SignalHistoryManager.guardar_historial(df)
    return {"id": senal_id, "guardado": hubo}


@router.post("/senales/csv")
def descargar_csv(peticion: PeticionCsv, request: Request) -> Response:
    """CSV de las señales pedidas (las que se ven con los filtros), en el orden recibido."""
    from signal_history import SignalHistoryManager

    _exigir_origen_local(request)
    df_hist = leer_con_reintento(SignalHistoryManager.cargar_historial, por_defecto=None)
    if not isinstance(df_hist, pd.DataFrame) or df_hist.empty:
        df_out = pd.DataFrame(columns=COLUMNAS_CSV)
    else:
        df_eval, _ = _evaluado(df_hist)
        for col, defecto in (("origen", "En vivo"), ("objetivo_r", ""), ("metodo_r", "")):
            if col not in df_eval.columns:
                df_eval[col] = defecto
        df_eval = df_eval.set_index(df_eval["id"].astype(str), drop=False)
        ids = [i for i in dict.fromkeys(peticion.ids) if i in df_eval.index]
        df_out = df_eval.loc[ids].reindex(columns=COLUMNAS_CSV)
    return Response(
        content=df_out.to_csv(index=False).encode("utf-8"),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="historial_senales.csv"'},
    )


@router.post("/senales/eliminar")
def eliminar_senales(cuerpo: EliminarSenalesBody, request: Request) -> dict:
    """Elimina las señales seleccionadas por ID del historial."""
    from signal_history import SignalHistoryManager

    _exigir_origen_local(request)
    ids_limpios = {str(i).strip() for i in cuerpo.ids if str(i).strip()}
    if not ids_limpios:
        raise HTTPException(status_code=422, detail="Selecciona al menos una señal para eliminar.")
    try:
        df_prev = SignalHistoryManager.cargar_historial()
        if isinstance(df_prev, pd.DataFrame) and not df_prev.empty and "id" in df_prev.columns:
            _suprimir_claves_en_foto(df_prev[df_prev["id"].astype(str).isin(ids_limpios)])
    except Exception:
        pass
    eliminadas = int(SignalHistoryManager.eliminar_senales_por_id(ids_limpios))
    limpiar_cache_senales()
    _invalidar_cache_cal_radar()
    return {"ok": True, "eliminadas": eliminadas}


@router.post("/senales/vaciar")
def vaciar_senales(cuerpo: VaciarSenalesBody, request: Request) -> dict:
    """Vacía todo el historial de señales (con confirmación) y pausa la grabación en vivo y Replay."""
    from signal_history import SignalHistoryManager

    _exigir_origen_local(request)
    if not cuerpo.confirmar:
        raise HTTPException(status_code=422, detail="Debes confirmar el borrado total del historial.")
    try:
        df_prev = SignalHistoryManager.cargar_historial()
        _suprimir_claves_en_foto(df_prev)
    except Exception:
        pass
    SignalHistoryManager.limpiar_historial()
    try:
        config_escritura.aplicar_cambios(compartidos={"grabar_senales": False})
    except Exception:
        pass
    try:
        from api.rutas.replay import detener_grabar_retro_memoria

        detener_grabar_retro_memoria()
    except Exception:
        pass
    try:
        from nucleo import retro_background

        retro_background.cancelar_trabajo()
    except Exception:
        pass
    limpiar_cache_senales()
    _invalidar_cache_cal_radar()
    return {
        "ok": True,
        "mensaje": "🗑️ Historial vaciado. Se pausó la grabación para no volver a registrar las señales actuales.",
    }


class Config1RCalBody(BaseModel):
    objetivo_r_calibracion: float | None = None
    sl_cfg_calibracion: dict | None = None
    prob_ajuste_factores: bool | None = None


@router.put("/senales/calibracion/config-1r")
def guardar_config_1r_calibracion(cuerpo: Config1RCalBody, request: Request) -> dict:
    """Persiste `objetivo_r_calibracion` y `sl_cfg_calibracion` cuando Gestión de Riesgo está desactivada."""
    from advisor.calibracion_probabilidad import normalizar_multiplo_r, normalizar_sl_cfg_calibracion

    _exigir_origen_local(request)
    # Mismo lock que el resto de escrituras de user_config.csv y de la foto del motor.
    with config_escritura._LOCK:
        cfg = config_persistencia.cargar_configuracion()
        if cuerpo.objetivo_r_calibracion is not None:
            cfg["objetivo_r_calibracion"] = normalizar_multiplo_r(cuerpo.objetivo_r_calibracion, default=1.0)
        if isinstance(cuerpo.sl_cfg_calibracion, dict):
            cfg["sl_cfg_calibracion"] = normalizar_sl_cfg_calibracion(cuerpo.sl_cfg_calibracion)
        if cuerpo.prob_ajuste_factores is not None:
            cfg["prob_ajuste_factores"] = bool(cuerpo.prob_ajuste_factores)
        config_persistencia.guardar_configuracion(cfg)
        foto = motor_estado.leer_foto_config()
        if isinstance(foto, dict) and isinstance(foto.get("params"), dict):
            foto_n = dict(foto)
            antes_p = dict(foto["params"])
            params_n = dict(foto["params"])
            if "objetivo_r_calibracion" in cfg:
                params_n["objetivo_r_calibracion"] = cfg["objetivo_r_calibracion"]
            if "sl_cfg_calibracion" in cfg:
                params_n["sl_cfg_calibracion"] = cfg["sl_cfg_calibracion"]
            if "prob_ajuste_factores" in cfg:
                params_n["prob_ajuste_factores"] = bool(cfg["prob_ajuste_factores"])
            foto_n["params"] = params_n
            foto_n["firma_eval"] = config_escritura._firma_eval_nueva(antes_p, params_n, foto.get("firma_eval"))
            motor_estado.guardar_foto_config(foto_n)
    motor_estado.marcar_config_externa("api")
    limpiar_cache_senales()
    try:
        from api.rutas import radar as _radar

        with _radar._CACHE_LOCK:
            _radar._CACHE_EVAL.clear()
            _radar._CACHE_CAL.clear()
            _radar._CACHE_RESP_RADAR.clear()
    except Exception:
        _invalidar_cache_cal_radar()
    return {
        "ok": True,
        "objetivo_r_calibracion": cfg.get("objetivo_r_calibracion", 1.0),
        "sl_cfg_calibracion": cfg.get("sl_cfg_calibracion"),
        "prob_ajuste_factores": bool(cfg.get("prob_ajuste_factores", True)),
    }


def _respuesta_factores(diagnostico: dict, ajuste_info: dict) -> dict:
    """Diagnóstico por factor y resumen del modelo combinado (por dirección) para 5️⃣ Calibración."""
    import math

    from advisor import factores_probabilidad as fp

    lista = []
    for f in fp.FACTORES:
        filas = diagnostico.get(f) or []
        if filas:
            lista.append({"factor": f, "nombre": fp.NOMBRES_FACTOR[f], "tramos": filas})
    modelo_dir = {}
    for d, info in (ajuste_info.get("por_direccion") or {}).items():
        if not isinstance(info, dict):
            continue
        coef = info.get("coef_general") or {}
        modelo_dir[d] = {
            "n": int(info.get("n", 0)),
            "valido": bool(info.get("valido")),
            "motivo": str(info.get("motivo", "")),
            "n_entrenamiento": info.get("n_entrenamiento"),
            "n_validacion": info.get("n_validacion"),
            "brier_base": info.get("brier_base"),
            "brier_ajustado": info.get("brier_ajustado"),
            "mejora_pct": info.get("mejora_pct"),
            # Efecto de cada tramo frente al de referencia (en puntos aproximados sobre una base del 50%).
            "efectos": [
                {
                    "factor": v.split(":", 1)[0],
                    "tramo": v.split(":", 1)[1],
                    "puntos_aprox": round((1.0 / (1.0 + math.exp(-float(b))) - 0.5) * 100.0, 1),
                }
                for v, b in coef.items()
                if abs(float(b)) >= 0.02
            ],
        }
    return {
        "diagnostico": lista,
        "modelo": modelo_dir,
        "reglas": {
            "umbral_vwap_atr": fp.UMBRAL_VWAP_ATR,
            "umbral_spy_atr": fp.UMBRAL_SPY_ATR,
            "rvol_bajo": fp.RVOL_BAJO,
            "rvol_alto": fp.RVOL_ALTO,
            "tope_pts": fp.TOPE_AJUSTE_PTS,
            "min_muestras_tramo": fp.MIN_MUESTRAS_TRAMO_DIAG,
            "min_muestras_modelo": fp.MIN_MUESTRAS_MODELO,
            "fraccion_validacion": fp.FRACCION_VALIDACION,
            # Tramo de referencia de cada factor (efecto 0 en el modelo combinado).
            "referencias": {f: fp.TRAMOS[f][0] for f in fp.FACTORES},
        },
    }


@router.get("/senales/calibracion")
def obtener_calibracion(
    marco: str = Query("5m"),
    fuente: str = Query("combinado", description="combinado | historial"),
    objetivo_r: float | None = Query(None, ge=0.5, le=10.0),
    solo_marco: bool = Query(True),
    activo: str = Query("Todos"),
    veredicto: str = Query("Ambos"),
    ajustes_objetivo: str = Query("", description="Vacío = configuración actual; o cadena exacta de ajustes_avanzados."),
    recalibrar_velas: bool = Query(False),
) -> dict:
    """Calcula el modelo de Probabilidad Calibrada (PAVA + Wilson 95%) desde historial y/o velas."""
    from advisor.calibracion_probabilidad import (
        CalibradorProbabilidad,
        formatear_etiqueta_r,
        formatear_metodo_sl_corto,
        normalizar_sl_cfg_calibracion,
        resolver_config_r_calibracion,
    )
    from intraday_advisor import MultiTimeframeIntradayAdvisor
    from signal_history import SignalHistoryManager
    from stop_loss_calculator import normalizar_metodo_sl

    _silenciar_avisos_streamlit()
    marco_norm = str(marco or "5m").strip()
    if marco_norm not in config_escritura.MARCOS:
        marco_norm = "5m"

    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    params_cfg = (
        dict((foto or {}).get("params") or {})
        if isinstance(foto, dict) and isinstance(foto.get("params"), dict)
        else leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    )
    estado_ui_cal: dict = {}
    if isinstance(foto, dict) and params_cfg:
        # Los ajustes (stop/1R y avanzados) propios del marco pedido, igual que el Tablero de ese marco.
        from api.rutas.radar import _params_de_marco

        try:
            pm = _params_de_marco(params_cfg, foto, marco_norm)
        except Exception:
            pm = None
        if pm:
            params_cfg, estado_ui_cal = pm
    cfg_r = resolver_config_r_calibracion(params_cfg, objetivo_r_override=objetivo_r)
    etq_r = cfg_r["etiqueta_r"]

    meta, paquete = leer_paquete_datos_vivo_seguro()
    datos_mtf = None
    datos_id = None
    if isinstance(meta, dict) and isinstance(paquete, dict):
        datos_mtf = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
        datos_id = str(meta.get("id") or "")

    df_hist = leer_con_reintento(SignalHistoryManager.cargar_historial, por_defecto=None)
    partes: list[pd.DataFrame] = []
    excluidas_cfg: dict = {}
    conteo_act: dict[str, int] = {}
    conteo_ver = {"COMPRA": 0, "VENTA": 0}
    conteo_av: dict[str, int] = {}
    configs_1r_map: dict[str, dict] = {}
    conteo_1r: dict[str, int] = {}
    av_actual_txt = ""
    try:
        av_actual_txt = str(SignalHistoryManager.construir_snapshot_config(params_cfg, marco=marco_norm)[1] or "").strip()
    except Exception:
        av_actual_txt = ""
    ajustes_obj_eff = ajustes_objetivo.strip() or None

    if isinstance(df_hist, pd.DataFrame) and not df_hist.empty:
        df_src = df_hist[df_hist["marco"].astype(str).str.strip() == marco_norm] if solo_marco and "marco" in df_hist.columns else df_hist
        if "ticker" in df_src.columns:
            for tk_a in df_src["ticker"].fillna("").astype(str).str.strip().str.upper():
                if tk_a:
                    conteo_act[tk_a] = conteo_act.get(tk_a, 0) + 1
        if "veredicto" in df_src.columns:
            for v_ver in df_src["veredicto"]:
                d_ver = CalibradorProbabilidad.direccion_de_senal(v_ver)
                if d_ver in conteo_ver:
                    conteo_ver[d_ver] += 1
        if "ajustes_avanzados" in df_src.columns:
            for v_av in df_src["ajustes_avanzados"].fillna("").astype(str):
                t_av = v_av.strip()
                if t_av:
                    conteo_av[t_av] = conteo_av.get(t_av, 0) + 1
        # Configuraciones de 1R distintas (agrupadas por JSON normalizado de config_r, igual que Streamlit).
        for _, fila_h in df_hist.iterrows():
            cfg_1r_item: dict | None = None
            snap_raw = str(fila_h.get("config_snapshot", "") or "").strip()
            if snap_raw:
                try:
                    snap_obj = json.loads(snap_raw)
                    cfg_r_raw = snap_obj.get("config_r") if isinstance(snap_obj, dict) else None
                    if isinstance(cfg_r_raw, dict) and cfg_r_raw.get("metodo_sl"):
                        cfg_1r_item = normalizar_sl_cfg_calibracion(cfg_r_raw)
                        cfg_1r_item.pop("delta_sl_pct", None)
                except Exception:
                    cfg_1r_item = None
            if cfg_1r_item is None:
                metodo_txt = str(fila_h.get("metodo_r", "") or "").strip()
                if not metodo_txt:
                    continue
                cfg_1r_item = {"metodo_sl": normalizar_metodo_sl(metodo_txt), "_solo_metodo": True}
            clave_1r = json.dumps(cfg_1r_item, sort_keys=True, ensure_ascii=False)
            configs_1r_map[clave_1r] = cfg_1r_item
            conteo_1r[clave_1r] = conteo_1r.get(clave_1r, 0) + 1

        df_eval_hist, _ = _evaluado(df_hist)
        df_hist_r = SignalHistoryManager.evaluar_historial_para_objetivo_r(
            df_eval_hist,
            datos_mtf,
            objetivo_r=cfg_r["objetivo_r"],
            sl_cfg=cfg_r["sl_cfg"],
            params_ajustes=params_cfg,
            ajustes_objetivo=ajustes_obj_eff,
        )
        excluidas_cfg = dict(getattr(df_hist_r, "attrs", {}).get("excluidas_config") or {})
        partes.append(df_hist_r)

    usar_velas = str(fuente).strip().lower() != "historial" and ajustes_obj_eff is None
    n_velas_resueltas = 0
    if usar_velas and isinstance(datos_mtf, dict) and datos_mtf:
        df_velas = muestra_velas_calibracion(
            marco_norm,
            cfg_r,
            datos_id,
            datos_mtf,
            params_cfg,
            estado_ui_cal,
            foto,
            paquete,
            recalibrar=recalibrar_velas,
        )
        if isinstance(df_velas, pd.DataFrame) and not df_velas.empty:
            n_velas_resueltas = len(df_velas)
            partes.append(df_velas)
            if "ticker" in df_velas.columns:
                for tk_v in df_velas["ticker"].astype(str).str.strip().str.upper().unique():
                    if tk_v and tk_v not in conteo_act:
                        conteo_act[tk_v] = 0

    df_comb = pd.concat(partes, ignore_index=True) if partes else pd.DataFrame()
    etq_fuente = "Historial + Velas" if (usar_velas and n_velas_resueltas > 0) else "Historial grabado"
    modelo = CalibradorProbabilidad.entrenar_desde_df(
        df_comb,
        marco=marco_norm if solo_marco else None,
        fuente=etq_fuente,
        objetivo_r=cfg_r["objetivo_r"],
        metodo_sl=cfg_r["metodo_sl"],
        por_activo=True,
        por_direccion=True,
    )

    ajuste_info = dict(modelo.get("ajuste_factores_info") or {})
    ver_norm = str(veredicto or "Ambos").strip().upper()
    if ver_norm in ("COMPRA", "VENTA"):
        modelo = CalibradorProbabilidad.modelo_para_direccion(modelo, ver_norm)
    act_norm = str(activo or "Todos").strip().upper()
    if act_norm and act_norm != "TODOS":
        modelo = CalibradorProbabilidad.modelo_para_activo(modelo, act_norm)

    obj_r_val = float(cfg_r["objetivo_r"])
    equilibrio_pct = round(100.0 / (1.0 + obj_r_val), 1)
    ajustes_disp = [
        {"valor": "", "etiqueta": f"⚙️ Configuración actual ({conteo_av.get(av_actual_txt, 0)} señal(es))", "es_actual": True}
    ] + [
        {
            "valor": k,
            "etiqueta": f"{k} — {conteo_av[k]} señal(es){' · ✅ = actual' if k == av_actual_txt else ''}",
            "es_actual": k == av_actual_txt,
        }
        for k in sorted(conteo_av, key=lambda s: (-conteo_av[s], s))
    ]
    cfg_r_actual_norm = normalizar_sl_cfg_calibracion(cfg_r["sl_cfg"])
    cfg_r_actual_norm.pop("delta_sl_pct", None)
    clave_1r_actual = json.dumps(cfg_r_actual_norm, sort_keys=True, ensure_ascii=False)
    configs_1r = [
        {
            "clave": k,
            "etiqueta": (
                f"{_formatear_cfg_r_grabada(configs_1r_map[k])} — {conteo_1r[k]} señal(es)"
                f"{' · ✅ = actual' if k == clave_1r_actual else ''}"
            ),
            "sl_cfg": configs_1r_map[k],
        }
        for k in sorted(configs_1r_map, key=lambda s: (-conteo_1r[s], s))
    ]
    bins_norm = []
    for b in list(modelo.get("bins") or []):
        if not isinstance(b, dict):
            continue
        emp = b.get("tasa_empirica_pct")
        if emp is None:
            emp = b.get("prob_emp_pct", 0.0)
        bins_norm.append(
            {
                **b,
                "prob_emp_pct": float(emp or 0.0),
                "tasa_empirica_pct": float(emp or 0.0),
                "prob_calibrada_pct": float(b.get("prob_calibrada_pct") or 0.0),
                "ic_inf_pct": float(b.get("ic_inf_pct") or 0.0),
                "ic_sup_pct": float(b.get("ic_sup_pct") or 0.0),
            }
        )
    return sanear_json(
        {
            "marco": marco_norm,
            "solo_marco": solo_marco,
            "fuente": etq_fuente,
            "objetivo_r": obj_r_val,
            "etiqueta_r": etq_r,
            "metodo_sl": cfg_r["metodo_sl"],
            "metodo_sl_corto": formatear_metodo_sl_corto(cfg_r["metodo_sl"]),
            "sl_cfg": cfg_r["sl_cfg"],
            "gestion_riesgo_activa": bool(cfg_r["gestion_riesgo_activa"]),
            "equilibrio_pct": equilibrio_pct,
            "suficiente": bool(modelo.get("suficiente")),
            "min_muestras": int(modelo.get("min_muestras", CalibradorProbabilidad.MIN_MUESTRAS_DEFAULT)),
            "n_total": int(modelo.get("n_total", 0)),
            "exitos_total": int(modelo.get("exitos_total", 0)),
            "tasa_base_pct": modelo.get("tasa_base_pct"),
            "bins": bins_norm,
            "activos_disponibles": sorted(conteo_act.keys(), key=lambda k: (-conteo_act[k], k)),
            "conteo_activos": conteo_act,
            "conteo_veredictos": conteo_ver,
            "ajustes_disponibles": ajustes_disp,
            "configs_1r_grabadas": configs_1r,
            "velas_disponibles": bool(datos_mtf),
            "n_velas_resueltas": n_velas_resueltas,
            "excluidas_config": excluidas_cfg,
            # Ajuste de Prob. Éxito por factores de contexto: diagnóstico por factor (de la muestra
            # elegida) y modelo combinado con su validación (siempre se calculan; el interruptor solo
            # decide si se aplica en Prob. Éxito).
            "prob_ajuste_factores": bool(params_cfg.get("prob_ajuste_factores", True)),
            "factores": _respuesta_factores(modelo.get("diagnostico_factores") or {}, ajuste_info),
            "config_mezcladas": bool(modelo.get("config_mezcladas")),
        }
    )


class LaboratorioBody(BaseModel):
    marco: str = "5m"
    fuente: str = "combinado"
    objetivo_r: float | None = Field(None, ge=0.5, le=10.0)
    filtros: dict = Field(default_factory=dict)


@router.post("/senales/laboratorio")
def laboratorio_filtros(cuerpo: LaboratorioBody) -> dict:
    """🧪 Laboratorio de filtros: «¿qué habría pasado si solo hubiera tomado estas señales?».

    Usa la misma muestra que 🎯 Probabilidad Calibrada (historial grabado del marco con la configuración
    actual de 1R y Ajustes Avanzados, más la muestra de velas si `fuente` lo pide). Solo lee: no guarda nada.
    """
    from advisor.calibracion_probabilidad import formatear_metodo_sl_corto, resolver_config_r_calibracion
    from nucleo import laboratorio_filtros as lab
    from signal_history import SignalHistoryManager

    _silenciar_avisos_streamlit()
    marco_norm = str(cuerpo.marco or "5m").strip()
    if marco_norm not in config_escritura.MARCOS:
        marco_norm = "5m"
    fuente = str(cuerpo.fuente or "combinado").strip().lower()
    if fuente not in lab.FUENTES:
        fuente = "combinado"

    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    params_cfg = (
        dict((foto or {}).get("params") or {})
        if isinstance(foto, dict) and isinstance(foto.get("params"), dict)
        else leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    )
    estado_ui_cal: dict = {}
    if isinstance(foto, dict) and params_cfg:
        from api.rutas.radar import _params_de_marco

        try:
            pm = _params_de_marco(params_cfg, foto, marco_norm)
        except Exception:
            pm = None
        if pm:
            params_cfg, estado_ui_cal = pm
    cfg_r = resolver_config_r_calibracion(params_cfg, objetivo_r_override=cuerpo.objetivo_r)

    meta, paquete = leer_paquete_datos_vivo_seguro()
    datos_mtf = None
    datos_id = None
    if isinstance(meta, dict) and isinstance(paquete, dict):
        datos_mtf = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
        datos_id = str(meta.get("id") or "")

    partes: list[pd.DataFrame] = []
    n_historial = 0
    if fuente in ("combinado", "historial"):
        df_hist = leer_con_reintento(SignalHistoryManager.cargar_historial, por_defecto=None)
        if isinstance(df_hist, pd.DataFrame) and not df_hist.empty:
            df_eval_hist, _ = _evaluado(df_hist)
            df_hist_r = SignalHistoryManager.evaluar_historial_para_objetivo_r(
                df_eval_hist,
                datos_mtf,
                objetivo_r=cfg_r["objetivo_r"],
                sl_cfg=cfg_r["sl_cfg"],
                params_ajustes=params_cfg,
            )
            if isinstance(df_hist_r, pd.DataFrame) and not df_hist_r.empty and "marco" in df_hist_r.columns:
                df_hist_r = df_hist_r[df_hist_r["marco"].astype(str).str.strip() == marco_norm]
            if isinstance(df_hist_r, pd.DataFrame) and not df_hist_r.empty:
                n_historial = int(len(lab.preparar_muestra(df_hist_r)))
                partes.append(df_hist_r)
    n_velas = 0
    if fuente in ("combinado", "velas") and isinstance(datos_mtf, dict) and datos_mtf:
        df_velas = muestra_velas_calibracion(
            marco_norm, cfg_r, datos_id, datos_mtf, params_cfg, estado_ui_cal, foto, paquete
        )
        if isinstance(df_velas, pd.DataFrame) and not df_velas.empty:
            n_velas = int(len(df_velas))
            partes.append(df_velas)

    df_muestra = pd.concat(partes, ignore_index=True) if partes else pd.DataFrame()
    resultado = lab.analizar(df_muestra, cuerpo.filtros, cfg_r["objetivo_r"])
    return sanear_json(
        {
            "marco": marco_norm,
            "fuente": fuente,
            "etiqueta_r": cfg_r["etiqueta_r"],
            "metodo_sl_corto": formatear_metodo_sl_corto(cfg_r["metodo_sl"]),
            "velas_disponibles": bool(datos_mtf),
            "n_historial": n_historial,
            "n_velas": n_velas,
            "min_muestra_fiable": lab.MIN_MUESTRA_FIABLE,
            **resultado,
        }
    )
