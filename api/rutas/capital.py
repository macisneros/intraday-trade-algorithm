"""💵 Depósitos y retiros de la cuenta: se hacen desde 💼 Gestión de Riesgo y se ven en el Diario.

GET /api/capital/movimientos, POST /api/capital/movimientos ({tipo, monto, nota}; un ajuste, {tipo: "ajuste", capital, nota}, o con `inicial` en vez de
`capital`, 🏁 con cuánto empezó la cuenta; 🔄 {tipo: "reinicio", capital, nota, desde?}, empezar la cuenta de cero con ese capital, ahora o desde ese momento; `?en=`
da además el capital que había entonces, `capital_en`; con `borrar_antes`, borra también todo lo de antes del punto de
reinicio: operaciones cerradas, depósitos, retiros, correcciones y portafolios guardados sin posiciones abiertas, `_borrar_antes`), PATCH /api/capital/movimientos/{id}
(nota), DELETE /api/capital/movimientos/{id} (lo deshace) y POST /api/capital/movimientos/apuntar ({desde, tipo, nota}: 📝 deja
escrito lo que cambió el capital sin explicar, `sin_apuntar`, sin tocarlo). Solo en la app, no en ⏪ Replay.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from api.rutas.ajustes import _exigir_origen_local
from api.rutas.portafolio_seguimiento import _en_replay
from nucleo import capital_cuenta, capturas_portafolio, movimientos_capital

router = APIRouter(prefix="/api/capital", tags=["capital"])


class MovimientoBody(BaseModel):
    tipo: str
    # Depósito o retiro: cuánto. Ajuste: `capital`, el valor correcto.
    monto: float | None = Field(default=None, gt=0)
    capital: float | None = None
    # 🏁 Ajuste: con cuánto empezó la cuenta (en vez de `capital`).
    inicial: float | None = None
    # 🔄 Reinicio: desde qué momento (ISO, hora de Nueva York); sin él, desde ahora.
    desde: str | None = None
    # 🔄 Reinicio: borrar de verdad todo lo de antes del punto de reinicio.
    borrar_antes: bool = False
    nota: str = ""


class ApuntarBody(BaseModel):
    desde: str
    tipo: str
    nota: str = ""


class NotaBody(BaseModel):
    nota: str = ""


def _respuesta(**extra) -> dict:
    return {
        "movimientos": list(reversed(movimientos_capital.listar())),
        "capital": capital_cuenta.capital_actual(),
        "inicial": movimientos_capital.capital_inicial(),
        "reinicio": movimientos_capital.reinicio(),
        "sin_apuntar": [] if _en_replay() else movimientos_capital.sin_apuntar(),
        **extra,
    }


@router.get("/movimientos")
def ver_movimientos(en: str | None = None) -> dict:
    if not en:
        return _respuesta()
    try:
        return _respuesta(capital_en=movimientos_capital.capital_en(en), despues_de=movimientos_capital.lo_de_despues(en))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _sin_replay() -> None:
    if _en_replay():
        raise HTTPException(status_code=409, detail="En ⏪ Replay no se mueve el capital de la cuenta.")


def _borrar_antes(reinicio: dict) -> dict:
    """🔄🗑️ Borra lo de antes del punto de reinicio, sin tocar el capital: las operaciones cerradas (reales y ficticias), los
    movimientos (menos este reinicio) y los portafolios guardados creados antes, salvo los que aún tienen posiciones abiertas,
    que se quedan para no dejarlas sin su portafolio (`con_abiertas`, sus nombres)."""
    import pandas as pd

    from positions_manager import PositionManager

    corte = pd.Timestamp(str(reinicio.get("desde") or reinicio["ts"]))
    posiciones = PositionManager.cargar_posiciones()
    cerradas = [p for p in posiciones if str(p.get("estado", "")).upper() == "CERRADA"]
    quedan = {p["id"] for p in movimientos_capital.tras_reinicio(cerradas)}
    ids = [p["id"] for p in cerradas if p["id"] not in quedan]
    operaciones = 0
    if ids:
        # 🧠 Por si alguna es de un portafolio guardado que se queda.
        capturas_portafolio.recordar([p for p in cerradas if p["id"] in set(ids)])
        operaciones, _ = capital_cuenta.eliminar_cerradas(ids, restar=False)
    movs = [m["id"] for m in movimientos_capital.listar() if m["id"] != reinicio["id"] and pd.Timestamp(str(m["ts"])) <= corte]
    movimientos_capital.quitar(*movs)
    abiertas = {str(p.get("portafolio_id")) for p in posiciones if str(p.get("estado", "")).upper() != "CERRADA" and p.get("portafolio_id")}
    viejos = [c for c in capturas_portafolio.listar() if float(c["creada"]) <= corte.timestamp()]
    van = [c["id"] for c in viejos if c["id"] not in abiertas]
    portafolios = capturas_portafolio.borrar(*van)
    if portafolios:
        PositionManager.soltar_portafolios(van)
    return {
        "operaciones": operaciones,
        "movimientos": len(movs),
        "portafolios": portafolios,
        "con_abiertas": [capturas_portafolio.etiqueta(c) for c in viejos if c["id"] in abiertas],
    }


@router.post("/movimientos")
def nuevo_movimiento(body: MovimientoBody, request: Request) -> dict:
    _exigir_origen_local(request)
    _sin_replay()
    try:
        if body.tipo == "reinicio":
            if body.capital is None:
                raise ValueError("Escribe con cuánto empieza la cuenta.")
            m = movimientos_capital.reiniciar(body.capital, body.nota, body.desde)
            # Después de reiniciar: el capital de entonces se calcula con lo que había.
            if body.borrar_antes:
                return _respuesta(ok=True, movimiento=m, borrado=_borrar_antes(m))
        elif body.tipo == "ajuste" and body.inicial is not None:
            m = movimientos_capital.fijar_inicial(body.inicial, body.nota)
        elif body.tipo == "ajuste":
            if body.capital is None:
                raise ValueError("Escribe el capital correcto.")
            m = movimientos_capital.corregir(body.capital, body.nota)
        else:
            if body.monto is None:
                raise ValueError("Escribe una cantidad mayor que 0.")
            m = movimientos_capital.registrar(body.tipo, body.monto, body.nota)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _respuesta(ok=True, movimiento=m)


@router.post("/movimientos/apuntar")
def apuntar_movimiento(body: ApuntarBody, request: Request) -> dict:
    _exigir_origen_local(request)
    _sin_replay()
    try:
        m = movimientos_capital.apuntar(body.desde, body.tipo, body.nota)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _respuesta(ok=True, movimiento=m)


@router.patch("/movimientos/{ident}")
def nota_movimiento(ident: str, body: NotaBody, request: Request) -> dict:
    _exigir_origen_local(request)
    try:
        movimientos_capital.nota(ident, body.nota)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Ese movimiento ya no está.") from exc
    return _respuesta(ok=True)


@router.delete("/movimientos/{ident}")
def borrar_movimiento(ident: str, request: Request) -> dict:
    _exigir_origen_local(request, requiere_json=False)
    _sin_replay()
    try:
        m = movimientos_capital.borrar(ident)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Ese movimiento ya no está.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _respuesta(ok=True, movimiento=m)
