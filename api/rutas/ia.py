"""🤖 «Analizar con IA»: Claude Opus 5.6 lee lo que la app ya calculó y da su opinión. Solo cuando pulsas; no toca nada.

GET /api/ia/estado (activada, tope y gasto del mes), PUT /api/ia/ajustes, PUT y DELETE /api/ia/clave (🔑 la de
cada persona: solo se escribe, nunca se devuelve), POST /api/ia/analizar ({tipo: entrada | posicion |
diario | comparar, este con 2 o más `activos`}), POST /api/ia/leer-orden (📷 los datos de la orden de una imagen, sin
registrar ni guardar nada), GET /api/ia/historial (con cómo acabó cada uno), POST /api/ia/{id}/preguntar y DELETE /api/ia/{id}. No en ⏪ Replay.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import threading
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from api import ia_contexto
from api.lectura_segura import leer_con_reintento
from api.rutas.ajustes import _exigir_origen_local
from api.rutas.portafolio_seguimiento import _en_replay
from nucleo import diario_metricas, ia_clave, ia_cliente, ia_historial, ia_orden
from positions_manager import PositionManager, _normalizar_ts_ny

router = APIRouter(prefix="/api/ia", tags=["ia"])

MAX_PREGUNTAS = 10
_MOMENTO = r"^(|20\d\d-\d\d-\d\dT\d\d:\d\d)$"
# Uno a uno: dos pulsaciones seguidas no pagan dos veces, y el tope nunca se reparte entre dos a la vez.
_TURNO = threading.Lock()


class AjustesIA(BaseModel):
    activada: bool | None = None
    tope: float | None = Field(default=None, ge=0, le=ia_historial.TOPE_MAXIMO)


class ClaveBody(BaseModel):
    clave: str = Field(max_length=400)


class ActivoComparar(BaseModel):
    ticker: str = Field(min_length=1, max_length=15)
    direccion: Literal["LONG", "SHORT"]


class AnalizarBody(BaseModel):
    tipo: Literal["entrada", "posicion", "diario", "comparar"]
    activos: list[ActivoComparar] = Field(default_factory=list, max_length=500)
    ticker: str = Field(default="", max_length=15)
    direccion: Literal["LONG", "SHORT"] = "LONG"
    pos_id: str = Field(default="", max_length=80)
    motivo: str = Field(default="", max_length=600)
    a_fondo: bool = False


class OrdenBody(BaseModel):
    imagen: str = Field(min_length=20, max_length=ia_orden.MAX_LETRAS, pattern=r"^[A-Za-z0-9+/]+={0,2}$")
    tipo: Literal[ia_orden.TIPOS]


class PreguntaBody(BaseModel):
    pregunta: str = Field(min_length=1, max_length=600)


def _estado() -> dict:
    aj = ia_historial.ajustes()
    try:
        clave, danada = ia_clave.leer(), False
    except (OSError, ValueError):
        clave, danada = None, True
    return {
        **aj,
        # De quién se gasta: la clave puesta aquí o la cuenta conectada en el equipo. Nunca la clave.
        "cuenta": "danada" if danada else "propia" if clave else "equipo" if ia_cliente.hay_cuenta_en_el_equipo() else "ninguna",
        "gastado": 0.0 if danada else round(ia_historial.gastado_mes(ia_clave.cuenta(clave)), 4), "modelo": "Claude Opus 5.6", "aciertos": ia_historial.aciertos(),
    }


@router.get("/estado")
def estado() -> dict:
    return _estado()


@router.put("/ajustes")
def cambiar_ajustes(body: AjustesIA, request: Request) -> dict:
    _exigir_origen_local(request)
    ia_historial.guardar_ajustes(body.activada, body.tope)
    return _estado()


@router.put("/clave")
def poner_clave(body: ClaveBody, request: Request) -> dict:
    _exigir_origen_local(request)
    clave = body.clave.strip()
    if not ia_clave.valida(clave):
        raise HTTPException(status_code=422, detail="Eso no parece una clave de la Consola de Claude: empiezan por «sk-ant-».")
    try:
        ia_cliente.comprobar(clave)
    except ia_cliente.ErrorIA as exc:
        raise HTTPException(status_code=422, detail=exc.mensaje) from exc
    ia_clave.guardar(clave)
    return _estado()


@router.delete("/clave")
def quitar_clave(request: Request) -> dict:
    _exigir_origen_local(request, requiere_json=False)
    ia_clave.quitar()
    return _estado()


def _exigir_disponible() -> None:
    if _en_replay():
        raise HTTPException(status_code=409, detail="No disponible en ⏪ Replay: la IA mira los datos de ahora.")
    if not ia_historial.ajustes()["activada"]:
        raise HTTPException(status_code=409, detail="La IA está apagada: actívala en el panel «IA».")


def _llamar(peticion: dict):
    """Con el tope por delante: si lo más que puede costar no cabe en lo que queda del mes, no se llama."""
    try:
        clave = ia_clave.leer()
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=409, detail="No se puede leer tu clave guardada: ponla otra vez en ⚙️.") from exc
    cuenta = ia_clave.cuenta(clave)
    queda = ia_historial.ajustes()["tope"] - ia_historial.gastado_mes(cuenta)
    maximo = ia_cliente.coste_maximo(peticion)
    if maximo > queda:
        raise HTTPException(
            status_code=402,
            detail=f"No cabe en tu tope del mes: quedan ${max(0.0, queda):.2f} y esto podría costar hasta ${maximo:.2f}.",
        )
    try:
        respuesta, coste, modelo = ia_cliente.llamar(peticion, clave)
    except ia_cliente.ErrorIA as exc:
        ia_historial.apuntar_gasto(exc.coste, cuenta)
        raise HTTPException(status_code=503, detail=exc.mensaje) from exc
    ia_historial.apuntar_gasto(coste, cuenta)
    return respuesta, coste, modelo


def _con_todos(respuesta: dict, activos: dict[str, str], sin_datos: list[str]) -> dict:
    """Cada activo una vez y con su dirección: los que la IA ordenó, los demás y los que no tenían velas."""
    puestos: dict[str, dict] = {}
    for p in respuesta["orden"]:
        puestos.setdefault(p["activo"], {**p, "direccion": activos[p["activo"]]})
    demas = [{"activo": tk, "direccion": d} for tk, d in sorted(activos.items()) if tk not in puestos and tk not in sin_datos]
    return {**respuesta, "orden": list(puestos.values()), "demas": demas, "sin_datos": sin_datos}


def _con_turno():
    if not _TURNO.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Ya hay un análisis en marcha: espera a que termine.")


@router.post("/analizar")
def analizar(body: AnalizarBody, request: Request) -> dict:
    _exigir_origen_local(request)
    _exigir_disponible()
    ticker = body.ticker.strip().upper()
    if body.tipo == "entrada" and not ticker:
        raise HTTPException(status_code=422, detail="Elige un activo.")
    if body.tipo == "posicion" and not body.pos_id:
        raise HTTPException(status_code=422, detail="Elige una posición.")
    activos = {a.ticker.strip().upper(): a.direccion for a in body.activos}
    if body.tipo == "comparar" and (len(activos) < 2 or "" in activos):
        raise HTTPException(status_code=422, detail="Marca al menos dos activos distintos.")
    _con_turno()
    try:
        try:
            if body.tipo == "entrada":
                datos, extra = ia_contexto.entrada(ticker, body.direccion)
            elif body.tipo == "posicion":
                datos, extra = ia_contexto.posicion(body.pos_id)
            elif body.tipo == "comparar":
                datos, extra = ia_contexto.comparar(list(activos.items()))
            else:
                datos, extra = ia_contexto.diario()
        except ia_contexto.SinDatos as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        motivo = body.motivo.strip()
        ticker, direccion = extra.get("ticker", ticker), extra.get("direccion", body.direccion)
        # Mismas velas y misma pregunta: vale el que ya se pagó.
        # El primer número sube al cambiar cómo se pide la respuesta: así no se devuelve una con el formato viejo.
        # Un titular nuevo sí merece otro análisis.
        noticias = [n["titular"] for n in datos.get("noticias") or [] if isinstance(n, dict)]
        clave = [4, noticias, datos.get("tus_otras_posiciones_abiertas"), body.tipo, ticker, direccion, extra["marco"], extra["datos_id"], motivo, body.a_fondo, extra["firma"]]
        firma = hashlib.sha256(json.dumps(clave, default=str).encode()).hexdigest()
        previo = ia_historial.repetido(firma)
        if previo:
            return {"analisis": _publico(previo), "repetido": True, "estado": _estado()}
        if motivo:
            datos["lo_que_dice_la_persona"] = motivo
        respuesta, coste, modelo = _llamar(ia_cliente.preparar(body.tipo, datos, a_fondo=body.a_fondo))
        if body.tipo == "comparar":
            respuesta = _con_todos(respuesta, activos, extra["sin_datos"])
        ident = ia_historial.guardar(
            tipo=body.tipo, ticker=ticker, marco=extra["marco"], direccion=direccion, motivo=motivo, a_fondo=int(body.a_fondo),
            firma=firma, respuesta=respuesta, datos=datos, seguimiento=extra["seguimiento"], modelo=modelo, coste=coste,
        )
        return {"analisis": _publico(ia_historial.leer(ident)), "repetido": False, "estado": _estado()}
    finally:
        _TURNO.release()


@router.post("/leer-orden")
def leer_orden(body: OrdenBody, request: Request) -> dict:
    """📷 Lo que se lee en la captura del bróker, para rellenar el formulario: lo registra la persona después de revisarlo."""
    _exigir_origen_local(request)
    _exigir_disponible()
    _con_turno()
    try:
        hoy = datetime.now(ia_historial.TZ_NY).strftime("%Y-%m-%d")
        respuesta, coste, _ = _llamar(ia_orden.preparar(body.imagen, body.tipo, hoy))
        return {"ordenes": ia_orden.limpiar(respuesta), "coste": coste}
    finally:
        _TURNO.release()


@router.post("/{ident}/preguntar")
def preguntar(ident: int, body: PreguntaBody, request: Request) -> dict:
    _exigir_origen_local(request)
    _exigir_disponible()
    pregunta = body.pregunta.strip()
    if not pregunta:
        raise HTTPException(status_code=422, detail="Escribe tu pregunta.")
    _con_turno()
    try:
        a = ia_historial.leer(ident)
        if a is None:
            raise HTTPException(status_code=404, detail="Ese análisis ya no está.")
        if len(a["dialogo"]) >= 2 * MAX_PREGUNTAS:
            raise HTTPException(status_code=409, detail=f"Ya son {MAX_PREGUNTAS} preguntas sobre este análisis: pide uno nuevo, con los datos de ahora.")
        dialogo = [("ia", json.dumps(a["respuesta"], ensure_ascii=False))]
        dialogo += [(d["quien"], d["texto"]) for d in a["dialogo"]] + [("yo", pregunta)]
        texto, coste, _ = _llamar(ia_cliente.preparar(a["tipo"], a["datos"], dialogo))
        ia_historial.anadir_dialogo(ident, pregunta, texto, coste)
        a = ia_historial.leer(ident)
        if a is None:
            raise HTTPException(status_code=404, detail="Borraste ese análisis mientras contestaba.")
        return {"analisis": _publico(a), "repetido": False, "estado": _estado()}
    finally:
        _TURNO.release()


@router.delete("/{ident}")
def borrar(ident: int, request: Request) -> dict:
    _exigir_origen_local(request, requiere_json=False)
    if not ia_historial.borrar(ident):
        raise HTTPException(status_code=404, detail="Ese análisis ya no está.")
    return _estado()


def _tu_operacion(a: dict, posiciones: list[dict]) -> dict | None:
    """Lo que hiciste después: esa posición o, tras analizar una entrada, la primera que abriste en las 24 horas siguientes en ese
    activo y dirección. Con ventas por partes, la operación entera."""
    seg = a["seguimiento"]
    reales = [p for p in posiciones if not p.get("ficticia")]
    if a["tipo"] == "posicion":
        raiz = seg.get("pos_id")
    else:
        desde = _normalizar_ts_ny(seg.get("desde"))
        if desde is None:
            return None
        candidatas = []
        for p in reales:
            t = _normalizar_ts_ny(p.get("entrada_ts"))
            if (
                t is not None
                and str(p.get("ticker", "")).upper() == a["ticker"]
                and str(p.get("direccion", "LONG")).upper() == a["direccion"]
                # Al apuntarla se redondea al minuto o a la vela.
                and -300 <= (t - desde).total_seconds() <= 86400
            ):
                candidatas.append((t, str(p.get("posicion_origen_id") or p.get("id"))))
        raiz = min(candidatas)[1] if candidatas else None
    if not raiz:
        return None
    suyas = [p for p in reales if raiz in (p.get("id"), p.get("posicion_origen_id"))]
    if not suyas:
        return None
    if any(str(p.get("estado", "")).upper() == "ABIERTA" for p in suyas):
        return {"estado": "abierta", "pct": None}
    pct = diario_metricas.pnl_pct_invertido(suyas)
    return None if pct is None else {"estado": "cerrada", "pct": round(pct, 2)}


def _publico(a: dict) -> dict:
    return {k: v for k, v in a.items() if k != "firma"}


@router.get("/historial")
def historial(
    ticker: str = Query(default="", max_length=15),
    tipo: str = Query(default="", max_length=20),
    limite: int = Query(default=20, ge=1, le=100),
    antes_de: int = Query(default=0, ge=0),
    conclusion: Literal["", "a_favor", "dudosa", "en_contra"] = "",
    fecha: str = Query(default="", pattern=r"^(|hoy|ayer|7d|30d)$"),
    desde: str = Query(default="", pattern=_MOMENTO),
    hasta: str = Query(default="", pattern=_MOMENTO),
    marco: str = Query(default="", max_length=5),
    direccion: Literal["", "LONG", "SHORT"] = "",
) -> dict:
    try:
        filas, total = ia_historial.listar(ticker.strip(), tipo.strip(), limite, antes_de, conclusion, fecha, marco, direccion, desde, hasta)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Esa fecha no existe.") from exc
    if filas:
        from api.rutas.posiciones import _velas_5m_publicadas

        posiciones = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or []
        velas_de = None
        for a in filas:
            if a["tipo"] in ("diario", "comparar"):
                continue
            if not a["seguimiento"].get("final"):
                try:
                    velas_de = velas_de or _velas_5m_publicadas()
                    nuevo = ia_historial.que_paso(a["seguimiento"], a["direccion"], velas_de(a["ticker"]) if velas_de else None)
                except Exception:
                    nuevo = a["seguimiento"]
                if nuevo != a["seguimiento"]:
                    ia_historial.guardar_seguimiento(a["id"], nuevo)
                    a["seguimiento"] = nuevo
            a["tu_operacion"] = _tu_operacion(a, posiciones)
    return {"analisis": [_publico(a) for a in filas], "total": total, "activos": ia_historial.activos(), "estado": _estado()}
