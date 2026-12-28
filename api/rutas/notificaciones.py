"""Endpoints de `/api/notificaciones`: historial SQLite, marcar vistas y borrar (escrituras solo locales)."""
from __future__ import annotations

from datetime import date
import re

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from api.esquemas import NotificacionItem, NotificacionesResponse
from api.lectura_segura import leer_con_reintento
from api.rutas.ajustes import _exigir_origen_local
from nucleo import historial_notificaciones as hist

router = APIRouter(prefix="/api", tags=["notificaciones"])


class FiltroBorradoNotif(BaseModel):
    marcos: list[str] = Field(default_factory=list)
    tipos: list[str] = Field(default_factory=list)
    activos: list[str] = Field(default_factory=list)
    fecha: str = "Todas"
    dia: str = ""
    hora_desde: str = ""
    hora_hasta: str = ""


class PeticionBorrarNotif(BaseModel):
    ids: list[int] | None = None
    hasta_id: int | None = Field(default=None, ge=0)
    filtro: FiltroBorradoNotif | None = None


class EstadoNotificacionesResp(BaseModel):
    total_historial: int
    no_vistas: int
    visto_id: int
    ultimo_id: int
    borradas: int = 0


def _partir_valores(valores: list[str] | None, *, mayusculas: bool = False) -> list[str]:
    salida: list[str] = []
    for raw in valores or []:
        for trozo in str(raw or "").split(","):
            limpio = trozo.strip()
            if limpio:
                salida.append(limpio.upper() if mayusculas else limpio)
    return list(dict.fromkeys(salida))


def _exigir_fecha(fecha: str, dia: str, *horas: str) -> None:
    if fecha not in hist.FECHAS:
        raise HTTPException(
            status_code=422,
            detail=f"Parámetro 'fecha' inválido: '{fecha}'. Valores válidos: {', '.join(hist.FECHAS)}.",
        )
    if fecha != hist.OTRO_DIA:
        return
    try:
        if date.fromisoformat(dia).isoformat() != dia:
            raise ValueError(dia)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Día no válido: '{dia}'. Usa AAAA-MM-DD.") from exc
    for hora in horas:
        if hora and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hora):
            raise HTTPException(status_code=422, detail=f"Hora no válida: '{hora}'. Usa HH:MM.")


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
    fecha: str = Query(default="Todas", description="Rango NY: 'Hoy', '7 días', 'Otro día' (con `dia`) o 'Todas'"),
    dia: str = Query(default="", description="Con 'Otro día': AAAA-MM-DD (NY)"),
    hora_desde: str = Query(default="", description="Con 'Otro día': HH:MM (NY); vacía, desde el principio"),
    hora_hasta: str = Query(default="", description="Con 'Otro día': HH:MM (NY), incluida; vacía, hasta el final"),
    desde_id: int | None = Query(default=None, ge=0, description="Solo notificaciones con id > desde_id"),
    limite: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> NotificacionesResponse:
    """Devuelve el historial de notificaciones filtrado y paginado sin modificar SQLite."""
    _exigir_fecha(fecha, dia, hora_desde, hora_hasta)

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
        dia=dia,
        hora_desde=hora_desde,
        hora_hasta=hora_hasta,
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


def _estado_actual(*, borradas: int = 0) -> EstadoNotificacionesResp:
    if not hist.ruta_db().exists():
        return EstadoNotificacionesResp(
            total_historial=0, no_vistas=0, visto_id=0, ultimo_id=0, borradas=borradas
        )
    res = leer_con_reintento(
        hist.resumen,
        por_defecto={"total": 0, "nuevas": 0, "visto": 0},
    )
    return EstadoNotificacionesResp(
        total_historial=int((res or {}).get("total", 0)),
        no_vistas=int((res or {}).get("nuevas", 0)),
        visto_id=int((res or {}).get("visto", 0)),
        ultimo_id=int(leer_con_reintento(hist.ultimo_id, por_defecto=0) or 0),
        borradas=borradas,
    )


class PeticionVistas(BaseModel):
    # Sin ids, todas (al abrir la barra lateral); con ids, solo esas (al cerrar su aviso flotante).
    ids: list[int] | None = Field(default=None, max_length=500)


@router.post("/notificaciones/vistas", response_model=EstadoNotificacionesResp)
def marcar_notificaciones_vistas(request: Request, peticion: PeticionVistas | None = None) -> EstadoNotificacionesResp:
    """Marca como vistas las notificaciones actuales (al abrir la barra lateral) o solo las de `ids`
    (al cerrar su aviso flotante)."""
    _exigir_origen_local(request)
    if hist.ruta_db().exists():
        if peticion is not None and peticion.ids is not None:
            hist.marcar_vista(peticion.ids)
        else:
            hist.marcar_vistas()
    return _estado_actual()


@router.post("/notificaciones/borrar", response_model=EstadoNotificacionesResp)
def borrar_notificaciones(peticion: PeticionBorrarNotif, request: Request) -> EstadoNotificacionesResp:
    """Borra notificaciones por lista de ids, por `hasta_id` (borrar todas sin perder recién llegadas) o por filtro."""
    _exigir_origen_local(request)
    if peticion.ids is None and peticion.hasta_id is None and peticion.filtro is None:
        raise HTTPException(status_code=422, detail="Indica 'ids', 'hasta_id' o 'filtro'.")
    if not hist.ruta_db().exists():
        return _estado_actual(borradas=0)

    antes = int((leer_con_reintento(hist.resumen, por_defecto={"total": 0}) or {}).get("total", 0))

    if peticion.filtro is not None:
        f = peticion.filtro
        _exigir_fecha(f.fecha, f.dia, f.hora_desde, f.hora_hasta)
        filas = leer_con_reintento(lambda: hist.listar(limite=hist.MAX_ENTRADAS), por_defecto=[])
        filtradas = hist.filtrar(
            filas,
            tipos=_partir_valores(f.tipos),
            activos=_partir_valores(f.activos, mayusculas=True),
            fecha=f.fecha,
            dia=f.dia,
            hora_desde=f.hora_desde,
            hora_hasta=f.hora_hasta,
            marcos=_partir_valores(f.marcos),
        )
        ids_objetivo = [int(x["id"]) for x in filtradas]
        if ids_objetivo:
            hist.borrar(*ids_objetivo)
    elif peticion.hasta_id is not None:
        hist.borrar_hasta(int(peticion.hasta_id))
    elif peticion.ids:
        hist.borrar(*(int(i) for i in peticion.ids))

    despues = _estado_actual()
    despues.borradas = max(0, antes - despues.total_historial)
    return despues


class PeticionCanalNavegador(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=200)


@router.post("/notificaciones/canal-navegador")
def registrar_canal_navegador(peticion: PeticionCanalNavegador, request: Request) -> dict:
    """Agrega el canal `navegador` (🌐) en SQLite para avisos espejados en el navegador (como Streamlit)."""
    _exigir_origen_local(request)
    if hist.ruta_db().exists():
        for nid in peticion.ids:
            try:
                hist.agregar_canal(int(nid), "navegador")
            except Exception:
                pass
    return {"ok": True}
