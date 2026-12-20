"""Endpoints `GET /api/cuadro/{marco}` y `GET /api/velas/{ticker}/{marco}` sobre `datos_vivo.pkl`."""
from __future__ import annotations

from fastapi import APIRouter, Query
import pandas as pd

from api.esquemas import CuadroResponse, VelasResponse
from api.lectura_segura import (
    dataframe_a_filas,
    deducir_marco_publicado,
    extraer_df_velas,
    leer_latido_seguro,
    leer_paquete_datos_vivo_seguro,
    normalizar_marco_o_404,
    velas_df_a_lista,
)
from nucleo import motor_estado

router = APIRouter(prefix="/api", tags=["mercado"])


@router.get("/cuadro/{marco}", response_model=CuadroResponse)
def obtener_cuadro(
    marco: str,
    incluir_indicadores: bool = Query(
        default=False,
        description="Si es True, incluye también las filas del cuadro de indicadores (`cuadro_ind`).",
    ),
) -> CuadroResponse:
    """Devuelve el tablero de señales ya evaluado y publicado por el motor (sin recalcular ni descargar)."""
    marco_norm = normalizar_marco_o_404(marco)
    latido = leer_latido_seguro()
    activo = bool(motor_estado.motor_activo())
    marco_pub = deducir_marco_publicado(latido)
    meta, paquete = leer_paquete_datos_vivo_seguro()

    if not isinstance(meta, dict) or not isinstance(paquete, dict):
        motivo = (
            "El motor aún no ha publicado datos en vivo."
            if activo
            else "El motor no está activo y no hay datos publicados en disco."
        )
        return CuadroResponse(
            disponible=False,
            marco_solicitado=marco_norm,
            marco_publicado=marco_pub,
            motor_activo=activo,
            motivo=motivo,
        )

    datos_id = str(meta.get("id")) if meta.get("id") else None
    slot = int(meta["slot"]) if meta.get("slot") is not None else None
    descargado_en = (
        float(meta["descargado_en"]) if meta.get("descargado_en") is not None else None
    )

    cuadros = paquete.get("cuadros")
    if not isinstance(cuadros, (tuple, list)) or len(cuadros) < 3:
        return CuadroResponse(
            disponible=False,
            marco_solicitado=marco_norm,
            marco_publicado=marco_pub,
            motor_activo=activo,
            datos_id=datos_id,
            slot=slot,
            descargado_en=descargado_en,
            motivo="El paquete publicado por el motor solo contiene velas (sin tablero evaluado).",
        )

    if marco_pub and marco_pub != marco_norm:
        return CuadroResponse(
            disponible=False,
            marco_solicitado=marco_norm,
            marco_publicado=marco_pub,
            motor_activo=activo,
            datos_id=datos_id,
            slot=slot,
            descargado_en=descargado_en,
            motivo=(
                f"El motor publicó el tablero del marco {marco_pub}, no de {marco_norm} "
                f"(consulta /api/cuadro/{marco_pub})."
            ),
        )

    _, cuadro_ind, cuadro_est = cuadros[0], cuadros[1], cuadros[2]
    if not isinstance(cuadro_est, pd.DataFrame):
        return CuadroResponse(
            disponible=False,
            marco_solicitado=marco_norm,
            marco_publicado=marco_pub,
            motor_activo=activo,
            datos_id=datos_id,
            slot=slot,
            descargado_en=descargado_en,
            motivo="El tablero publicado no tiene formato de tabla válido.",
        )

    filas_est = dataframe_a_filas(cuadro_est)
    filas_ind = (
        dataframe_a_filas(cuadro_ind)
        if incluir_indicadores and isinstance(cuadro_ind, pd.DataFrame)
        else None
    )

    return CuadroResponse(
        disponible=True,
        marco_solicitado=marco_norm,
        marco_publicado=marco_pub or marco_norm,
        motor_activo=activo,
        datos_id=datos_id,
        slot=slot,
        descargado_en=descargado_en,
        motivo="",
        total=len(filas_est),
        filas=filas_est,
        indicadores=filas_ind,
    )


@router.get("/velas/{ticker}/{marco}", response_model=VelasResponse)
def obtener_velas(
    ticker: str,
    marco: str,
    limite: int = Query(default=200, ge=1, le=1000),
    incluir_indicadores: bool = Query(default=False),
) -> VelasResponse:
    """Devuelve las velas OHLCV (e indicadores opcionales) publicadas por el motor para un ticker y marco."""
    marco_norm = normalizar_marco_o_404(marco)
    tk = str(ticker or "").strip().upper()
    meta, paquete = leer_paquete_datos_vivo_seguro()

    if not isinstance(meta, dict) or not isinstance(paquete, dict):
        return VelasResponse(
            disponible=False,
            ticker=tk,
            marco=marco_norm,
            motivo="No hay velas publicadas por el motor.",
        )

    datos_id = str(meta.get("id")) if meta.get("id") else None
    descargado_en = (
        float(meta["descargado_en"]) if meta.get("descargado_en") is not None else None
    )

    df = extraer_df_velas(paquete, tk, marco_norm)
    if df is None:
        return VelasResponse(
            disponible=False,
            ticker=tk,
            marco=marco_norm,
            datos_id=datos_id,
            descargado_en=descargado_en,
            motivo=f"No hay velas publicadas para {tk} en {marco_norm}.",
        )

    velas = velas_df_a_lista(df, limite=limite, incluir_indicadores=incluir_indicadores)
    return VelasResponse(
        disponible=True,
        ticker=tk,
        marco=marco_norm,
        datos_id=datos_id,
        descargado_en=descargado_en,
        motivo="",
        total=len(velas),
        velas=velas,
    )
