"""Pestaña 5️⃣: historial de señales registradas.

- `GET /api/senales`: señales grabadas con su seguimiento actual (Var %, MFE/MAE, Estado), calculado
  con las velas publicadas por el motor. No guarda nada: la interfaz Streamlit es la que congela los resultados.
- `GET /api/senales/{id}/detalle`: Contexto Macro y Ajustes Avanzados grabados con la señal.
- `PATCH /api/senales/{id}`: marca **Operada** o cambia la **Nota** (lo único editable, igual que en Streamlit).

Eliminar señales y vaciar el historial siguen en Streamlit, porque allí se evita volver a grabarlas.
"""
from __future__ import annotations

import json
import threading
import time
from collections import OrderedDict

import pandas as pd
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from api.lectura_segura import leer_con_reintento, leer_paquete_datos_vivo_seguro
from api.rutas.ajustes import _exigir_origen_local
from api.rutas.radar import _silenciar_avisos_streamlit, _unir_marcos
from api.seguridad import sanear_json
from nucleo import motor_estado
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
_LOCK = threading.Lock()


class SenalesResponse(BaseModel):
    disponible: bool
    motivo: str = ""
    grabacion_en_vivo: bool = False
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


def limpiar_cache_senales() -> None:
    with _LOCK:
        _CACHE.clear()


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
    df_eval = SignalHistoryManager.evaluar_historial_con_datos(df_hist, datos_mtf, persistir_resueltas=False)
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
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    grabando = bool(((foto or {}).get("params") or {}).get("grabar_senales", False)) if isinstance(foto, dict) else False
    df_hist = leer_con_reintento(SignalHistoryManager.cargar_historial, por_defecto=None)
    if not isinstance(df_hist, pd.DataFrame):
        return SenalesResponse(disponible=False, motivo="No se pudo leer el historial de señales.", grabacion_en_vivo=grabando)
    if df_hist.empty:
        return SenalesResponse(disponible=True, grabacion_en_vivo=grabando)
    df_eval, con_velas = _evaluado(df_hist)
    df_eval = df_eval.sort_values(by=["fecha_ny", "hora_ny"], ascending=[False, False]).reset_index(drop=True)
    for col, defecto in (("origen", "En vivo"), ("objetivo_r", ""), ("metodo_r", "")):
        if col not in df_eval.columns:
            df_eval[col] = defecto
    df_eval["origen"] = df_eval["origen"].fillna("En vivo")
    df_eval["operada"] = df_eval["operada"].fillna(False).astype(bool)
    df_eval["nota"] = df_eval["nota"].fillna("").astype(str)
    filas = [sanear_json(f) for f in df_eval.reindex(columns=COLUMNAS).to_dict(orient="records")]
    return SenalesResponse(disponible=True, grabacion_en_vivo=grabando, velas_disponibles=con_velas, filas=filas)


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
