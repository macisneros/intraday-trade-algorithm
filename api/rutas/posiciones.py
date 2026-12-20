"""Endpoint `GET /api/posiciones`: listado en solo lectura desde `user_positions.json`."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from api.esquemas import PosicionesResponse
from api.lectura_segura import leer_con_reintento
from api.seguridad import sanear_respuesta
from positions_manager import PositionManager

router = APIRouter(prefix="/api", tags=["posiciones"])


@router.get("/posiciones", response_model=PosicionesResponse)
def listar_posiciones(
    estado: str | None = Query(default=None, description="Filtrar por estado: ABIERTA o CERRADA"),
    ticker: str | None = Query(default=None, description="Filtrar por ticker exacto"),
    incluir_ficticias: bool = Query(default=True),
) -> PosicionesResponse:
    """Devuelve las posiciones guardadas (solo lectura, sin escribir ni descargar precios)."""
    est_norm = str(estado or "").strip().upper()
    if est_norm and est_norm not in ("ABIERTA", "CERRADA"):
        raise HTTPException(
            status_code=422,
            detail="El parámetro 'estado' debe ser 'ABIERTA' o 'CERRADA'.",
        )
    tk_norm = str(ticker or "").strip().upper()

    todas = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[])
    if not isinstance(todas, list):
        todas = []

    abiertas = sum(1 for p in todas if str(p.get("estado", "")).upper() == "ABIERTA")
    cerradas = sum(1 for p in todas if str(p.get("estado", "")).upper() == "CERRADA")

    filtradas = []
    for p in todas:
        if not isinstance(p, dict):
            continue
        if not incluir_ficticias and bool(p.get("ficticia", False)):
            continue
        if est_norm and str(p.get("estado", "")).upper() != est_norm:
            continue
        if tk_norm and str(p.get("ticker", "")).strip().upper() != tk_norm:
            continue
        filtradas.append(sanear_respuesta(p))

    return PosicionesResponse(
        total=len(todas),
        abiertas=abiertas,
        cerradas=cerradas,
        devueltas=len(filtradas),
        posiciones=filtradas,
    )
