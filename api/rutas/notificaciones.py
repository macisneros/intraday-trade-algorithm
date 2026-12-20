"""Endpoint `GET /api/notificaciones`: historial SQLite con filtros y paginación (solo lectura)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from api.esquemas import NotificacionItem, NotificacionesResponse
from api.lectura_segura import leer_con_reintento
from nucleo import historial_notificaciones as hist

router = APIRouter(prefix="/api", tags=["notificaciones"])


def _partir_valores(valores: list[str] | None, *, mayusculas: bool = False) -> list[str]:
    salida: list[str] = []
    for raw in valores or []:
        for trozo in str(raw or "").split(","):
            limpio = trozo.strip()
            if limpio:
                salida.append(limpio.upper() if mayusculas else limpio)
    return list(dict.fromkeys(salida))


def _fila_a_item(fila: dict) -> NotificacionItem:
    canales_raw = fila.get("canales", "")
    if isinstance(canales_raw, str):
        canales = [c.strip() for c in canales_raw.split(",") if c.strip()]
    elif isinstance(canales_raw, (list, tuple)):
        canales = [str(c).strip() for c in canales_raw if str(c).strip()]
    else:
        canales = []
    return NotificacionItem(
        id=int(fila["id"]),
        creada=float(fila["creada"]),
        titulo=str(fila.get("titulo", "")),
        mensaje=str(fila.get("mensaje", "")),
        canales=canales,
        tipo=str(fila.get("tipo", "")),
        activo=str(fila.get("activo", "")),
        activos=[str(a) for a in (fila.get("activos") or [])],
        marco=str(fila.get("marco", "")),
    )


@router.get("/notificaciones", response_model=NotificacionesResponse)
def listar_notificaciones(
    marco: list[str] | None = Query(default=None, description="Filtrar por marco(s): 5m, 15m, 1h, 4h, 1D, 1W"),
    tipo: list[str] | None = Query(default=None, description="Filtrar por tipo(s) de aviso"),
    activo: list[str] | None = Query(default=None, description="Filtrar por ticker(s)"),
    fecha: str = Query(default="Todas", description="Rango NY: 'Hoy', '7 días' o 'Todas'"),
    desde_id: int | None = Query(default=None, ge=0, description="Solo notificaciones con id > desde_id"),
    limite: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> NotificacionesResponse:
    """Devuelve el historial de notificaciones filtrado y paginado sin modificar SQLite."""
    if fecha not in hist.FECHAS:
        raise HTTPException(
            status_code=422,
            detail=f"Parámetro 'fecha' inválido: '{fecha}'. Valores válidos: {', '.join(hist.FECHAS)}.",
        )

    # Modo estrictamente solo lectura: si la BD aún no existe, no crearla.
    if not hist.ruta_db().exists():
        return NotificacionesResponse(
            total_historial=0,
            total_filtradas=0,
            devueltas=0,
            offset=offset,
            limite=limite,
            no_vistas=0,
            visto_id=0,
            ultimo_id=0,
            activos_disponibles=[],
            items=[],
        )

    if desde_id is not None:
        filas = leer_con_reintento(
            lambda: hist.listar_desde(desde_id, limite=hist.MAX_ENTRADAS),
            por_defecto=[],
        )
    else:
        filas = leer_con_reintento(
            lambda: hist.listar(limite=hist.MAX_ENTRADAS),
            por_defecto=[],
        )

    res = leer_con_reintento(
        hist.resumen,
        por_defecto={"total": 0, "nuevas": 0, "visto": 0},
    )
    total_historial = int((res or {}).get("total", 0))
    no_vistas = int((res or {}).get("nuevas", 0))
    visto_id = int((res or {}).get("visto", 0))
    ultimo_id = int(leer_con_reintento(hist.ultimo_id, por_defecto=0) or 0)
    activos_disponibles = sorted(
        {str(a) for f in filas for a in (f.get("activos") or []) if str(a).strip()}
    )

    marcos_f = _partir_valores(marco)
    tipos_f = _partir_valores(tipo)
    activos_f = _partir_valores(activo, mayusculas=True)

    filtradas = hist.filtrar(
        filas,
        tipos=tipos_f,
        activos=activos_f,
        fecha=fecha,
        marcos=marcos_f,
    )
    pagina = filtradas[offset : offset + limite]

    return NotificacionesResponse(
        total_historial=total_historial,
        total_filtradas=len(filtradas),
        devueltas=len(pagina),
        offset=offset,
        limite=limite,
        no_vistas=no_vistas,
        visto_id=visto_id,
        ultimo_id=ultimo_id,
        activos_disponibles=activos_disponibles,
        items=[_fila_a_item(f) for f in pagina],
    )
