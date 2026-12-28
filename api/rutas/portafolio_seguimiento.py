"""📈 Seguimiento de los 💾 portafolios guardados: cómo va cada uno, «📝 Registrar compras» y qué posiciones son suyas.

Solo apunta en la app lo que ya se hizo en el bróker: no compra ni vende nada.
"""
from __future__ import annotations

from datetime import datetime
import sqlite3
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, Request
import pandas as pd
from pydantic import BaseModel, Field

from api.lectura_segura import leer_con_reintento, leer_paquete_datos_vivo_seguro
from api.rutas.ajustes import _exigir_origen_local
from api.rutas.radar import _unir_marcos
from api.seguridad import sanear_json
from nucleo import capturas_portafolio, historico_largo, motor_estado, pares, rentabilidad_portafolio, seguimiento_portafolio as sp
from positions_manager import PositionManager

router = APIRouter(prefix="/api/portafolio", tags=["portafolio"])
SETUP = "Portafolio"
_NO_ESTA = "Ese portafolio ya no está guardado."


def ultimo_precio(datos_mtf: dict, tk: str, marco: str) -> float | None:
    info = datos_mtf.get(tk) if isinstance(datos_mtf, dict) else None
    for m in (marco, "5m"):
        df = (info or {}).get(m)
        if isinstance(df, pd.DataFrame) and not df.empty and "Close" in df.columns:
            try:
                return float(df["Close"].iloc[-1])
            except (TypeError, ValueError):
                return None
    return None


def precio_actual(datos_mtf: dict, tk: str) -> float | None:
    """El mismo «Actual» que enseña Posiciones. En un portafolio guardado todo va con él (no con el cierre de su marco, que
    con la bolsa cerrada es otro): si no, una compra recién apuntada ya saldría ganando o perdiendo."""
    return PositionManager.precio_actual_de(datos_mtf.get(tk), tk) if isinstance(datos_mtf, dict) else None


def _en_replay() -> bool:
    from api.rutas.replay import leer_estado_replay_memoria
    from nucleo import config_persistencia

    return bool(leer_estado_replay_memoria(leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {})[0])


def _sin_replay() -> None:
    if _en_replay():
        raise HTTPException(status_code=409, detail="No disponible en ⏪ Replay: son posiciones reales.")


def lo_que_tienes(ident: str, activos: set[tuple[str, bool]], datos_mtf: dict, capital: float) -> dict:
    """`posiciones`: las de ese portafolio y las que se le podrían enlazar (`suya` False), a su último precio. `vendidas`: las
    acciones suyas de las que ya saliste. `ganado`: lo que dejaron sus ventas. `capital_libre`: lo que no usan tus posiciones
    reales. Vacío si no se pueden leer."""
    try:
        todas = PositionManager.cargar_posiciones()
    except Exception:
        return {}
    suyas = [p for p in sp.posiciones_de(ident, todas) if p["estado"] == "ABIERTA"]
    guardados = {c["id"]: c for c in capturas_portafolio.listar()}
    captura = guardados.get(ident)
    if captura:
        activos = activos & sp.activos_de(captura)
    suyo = capturas_portafolio.capital_de(captura) if captura else None
    desde = ((captura or {}).get("optimizacion") or {}).get("partes_desde") or {}
    libres = sp.para_enlazar(ident, activos, todas, set(guardados))
    usado = sum(pares.ocupa_posicion(p) for p in todas if p["estado"] == "ABIERTA" and not p.get("ficticia"))
    return {
        "posiciones": [
            {
                "id": p["id"],
                "ticker": p["ticker"],
                "venta": p["direccion"] == "SHORT",
                "acciones": p["cantidad"],
                # Lo que pagaste por ellas.
                "coste": pares.ocupa_posicion(p),
                "precio": precio_actual(datos_mtf, p["ticker"]) or p["precio_entrada"],
                "suya": p.get("portafolio_id") == ident,
                # Su Stop y su objetivo: una compra que se le suma los enseña, y se pueden cambiar ahí.
                "sl": p.get("sl"),
                "tp": p.get("tp"),
                # Las partes que ya se hicieron: entrando por partes, dice cuántas faltan.
                "compras": sp.compras_hechas(p, desde.get(p["ticker"])),
                # Todas, también las de antes de elegir las partes.
                "hechas": sp.compras_hechas(p, None),
                # Las acciones compradas desde que se eligieron: las partes puestas se cuentan con ellas, no con las compras.
                "nuevas": sp.acciones_desde(p, desde.get(p["ticker"])),
            }
            for p in {p["id"]: p for p in [*suyas, *libres]}.values()
        ],
        "vendidas": [{"ticker": t, "venta": v, "acciones": n} for (t, v), n in sp.vendidas(ident, todas, captura, suyo, lambda t: precio_actual(datos_mtf, t)).items()],
        "ganado": round(sp.ganado(ident, todas), 2),
        "capital_libre": max(0.0, capital - usado),
    }


def invertido_en(ident: str, posiciones: list[dict] | None = None) -> float:
    """Lo que pagaste por las posiciones abiertas de ese portafolio."""
    suyas = sp.posiciones_de(ident, PositionManager.cargar_posiciones() if posiciones is None else posiciones)
    return sum(pares.ocupa_posicion(p) for p in suyas if p["estado"] == "ABIERTA")


def capital_minimo(ident: str) -> float:
    """El capital con el que caben justo las posiciones que ya tiene: lo que ganaron sus ventas también las paga."""
    posiciones = PositionManager.cargar_posiciones()
    return max(0.0, invertido_en(ident, posiciones) - sp.ganado(ident, posiciones))


def le_queda(captura: dict, posiciones: list[dict] | None = None) -> float | None:
    """Lo que queda por invertir de su capital, con lo que ganaron o perdieron sus ventas. None si no se sabe cuál es."""
    capital = capturas_portafolio.capital_de(captura)
    if capital is None:
        return None
    posiciones = PositionManager.cargar_posiciones() if posiciones is None else posiciones
    return max(0.0, capital + sp.ganado(captura["id"], posiciones) - invertido_en(captura["id"], posiciones))


@router.get("/capturas/como-va")
def obtener_como_va(ids: str = Query("", description="Portafolios guardados, separados por comas.")) -> dict:
    """{id: {plan, real}}. Los activos que ya no publica el motor se miran en los cierres largos (una descarga al día)."""
    pedidos = {i for i in ids.split(",") if i}
    capturas = [c for c in capturas_portafolio.listar() if c["id"] in pedidos]
    if not capturas or _en_replay():
        return {}
    return sanear_json(_como_van(capturas))


def _como_van(capturas: list[dict]) -> dict:
    """{id: {plan, real}} de esos portafolios; vacío si no hay datos publicados."""
    _, paquete = leer_paquete_datos_vivo_seguro()
    if not isinstance(paquete, dict):
        return {}
    datos = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
    diarios = {t: d["1D"]["Close"] for t, d in datos.items() if isinstance(d.get("1D"), pd.DataFrame) and "Close" in d["1D"].columns}
    spy = diarios.get("SPY")
    if spy is None:
        return {}
    try:
        posiciones = PositionManager.cargar_posiciones()
    except Exception:
        posiciones = []
    hoy = pd.Timestamp.now(tz="America/New_York").date()
    faltan = {t for c in capturas for t in sp.tickers_de(c) if not sp.llega_hasta(diarios.get(t), c["creada"])}
    faltan |= {t for c in capturas for t in sp.cierres_que_faltan(c, posiciones, diarios, hoy)}
    if faltan:
        # Donde lo publicado empieza después de guardarlo (o de comprarlo), o ya no se publica.
        diarios.update(historico_largo.cierres(sorted(faltan)))

    def precio(t: str) -> float | None:
        # Si ya no se publica, su último cierre diario: con el de entrada parecería que no se ha movido.
        return precio_actual(datos, t) or (float(diarios[t].iloc[-1]) if len(diarios.get(t, ())) else None)

    return {c["id"]: sp.como_va(c, posiciones, diarios, spy, precio, capturas_portafolio.capital_de(c)) for c in capturas}


def _resultado_al_cerrar(captura: dict) -> dict | None:
    """🏁 Lo que lleva ganado, medido hasta su última venta, para guardarlo al cerrarlo; None si ahora no se puede calcular
    (entonces se sigue calculando con sus operaciones, también las borradas del Diario)."""
    try:
        cerrado = {**{k: v for k, v in captura.items() if k != "resultado"}, "cerrado": datetime.now(ZoneInfo("America/New_York")).isoformat()}
        real = (_como_van([cerrado]).get(captura["id"]) or {}).get("real")
        return sanear_json(real) if real else None
    except Exception:
        return None


def refotografiar(ident: str) -> None:
    """Tras corregir una de sus operaciones: si el portafolio está cerrado, su resultado guardado se vuelve a calcular."""
    c = next((c for c in capturas_portafolio.listar() if c["id"] == ident), None)
    if c and c.get("cerrado"):
        try:
            capturas_portafolio.fijar_resultado(ident, _resultado_al_cerrar(c))
        except (sqlite3.Error, OSError):
            pass


class Compra(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=20)
    venta: bool = False
    acciones: float = Field(..., gt=0, le=1e9)
    precio: float = Field(..., gt=0, le=1e9)
    # Vacíos, no se vigila ninguno. En una posición que ya está abierta se quedan los que tenga, salvo con `cambia_stop`.
    sl: float | None = Field(None, ge=0, le=1e9)
    tp: float | None = Field(None, ge=0, le=1e9)
    # Al sumarla a una posición abierta: los cambiaste en el pop-up, y pasan a ser los de la posición.
    cambia_stop: bool = False
    # 💸 Lo que cobró el bróker por esta compra (USD): se resta del resultado al cerrar.
    comision: float | None = Field(None, ge=0, le=1e7)
    # Las que tenía el portafolio al abrir el pop-up: si ya no son esas, no se apunta (puede que ya se apuntara antes).
    tenia: float | None = Field(None, ge=0, le=1e9)


class ComprasBody(BaseModel):
    compras: list[Compra] = Field(..., min_length=1, max_length=1000)
    # Cuándo se hicieron (hora de Nueva York, «AAAA-MM-DDTHH:MM»); sin ella, ahora.
    entrada_ts: str | None = Field(None, max_length=40)


def _momento_compras(texto: str | None):
    """La fecha y hora escritas, en Nueva York; None si no se escribió. No puede estar en el futuro."""
    if not texto:
        return None
    try:
        ts = pd.Timestamp(texto)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail="La fecha y hora de las compras no son válidas.") from exc
    ts = ts.tz_localize("America/New_York") if ts.tzinfo is None else ts.tz_convert("America/New_York")
    if ts > pd.Timestamp.now(tz="America/New_York") + pd.Timedelta(minutes=2):
        raise HTTPException(status_code=422, detail="La fecha y hora de las compras no pueden estar en el futuro.")
    return ts


def _captura(ident: str) -> dict:
    c = next((c for c in capturas_portafolio.listar() if c["id"] == ident), None)
    if c is None:
        raise HTTPException(status_code=404, detail=_NO_ESTA)
    return c


def captura_sin_cerrar(ident: str) -> dict:
    c = _captura(ident)
    if c.get("cerrado"):
        raise HTTPException(status_code=409, detail="Ese portafolio está cerrado. Para cambiarlo, reábrelo antes.")
    return c


class CerradoBody(BaseModel):
    cerrado: bool


@router.put("/capturas/{ident}/cerrado")
def cerrar_portafolio(ident: str, cuerpo: CerradoBody, request: Request) -> dict:
    """🏁 Da por terminado un portafolio, o lo reabre. Solo se cierra sin posiciones abiertas; no vende ni apunta nada."""
    _exigir_origen_local(request)
    _sin_replay()
    c = _captura(ident)
    # Antes del bloqueo: puede tener que leer cierres largos.
    resultado = None if not cuerpo.cerrado or c.get("cerrado") else _resultado_al_cerrar(c)
    try:
        if not cuerpo.cerrado:
            capturas_portafolio.reabrir(ident, de_nuevo=True)
            return {"ok": True}
        with PositionManager.bloqueo_posiciones():
            if abiertas := sp.abiertas_de(ident, PositionManager.cargar_posiciones()):
                raise HTTPException(status_code=409, detail=f"Primero cierra sus posiciones abiertas: {', '.join(abiertas)}.")
            esta = capturas_portafolio.cerrar(ident, resultado)
    except (sqlite3.Error, OSError) as exc:
        raise HTTPException(status_code=500, detail="No se pudo guardar. Inténtalo de nuevo.") from exc
    if not esta:
        raise HTTPException(status_code=404, detail=_NO_ESTA)
    return {"ok": True}


@router.post("/capturas/{ident}/compras")
def registrar_compras(ident: str, cuerpo: ComprasBody, request: Request) -> dict:
    """✅ Apunta todas esas compras como posiciones reales del portafolio, o ninguna si alguna no es válida."""
    _exigir_origen_local(request)
    _sin_replay()
    captura = captura_sin_cerrar(ident)
    momento = _momento_compras(cuerpo.entrada_ts)
    activos = sp.activos_de(captura)
    params = dict((leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None) or {}).get("params") or {})
    enteras = bool(params.get("gestion_riesgo_activa")) and not params.get("permitir_fraccionadas")
    _, paquete = leer_paquete_datos_vivo_seguro()
    paquete = paquete if isinstance(paquete, dict) else {}
    datos = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
    nuevas = sumadas = 0
    with PositionManager.bloqueo_posiciones():
        antes = PositionManager.cargar_posiciones()
        _exigir_sin_cambios(ident, cuerpo.compras, antes)
        try:
            for c in cuerpo.compras:
                tk = c.ticker.strip().upper()
                try:
                    if (tk, c.venta) not in activos:
                        raise ValueError("no está en este portafolio.")
                    # Con la fecha escrita, el mercado tenía que estar abierto entonces (con la de ahora no se mira: ya compraste).
                    if momento is not None and (cerrado := PositionManager.motivo_mercado_cerrado(
                        tk, momento, horario_extendido=bool(params.get("horario_extendido", False))
                    )):
                        raise ValueError(cerrado)
                    if enteras and not pares.clase(tk) and abs(c.acciones - round(c.acciones)) > 1e-4:
                        raise ValueError("las acciones fraccionadas están desactivadas en 💼 Gestión de Riesgo.")
                    # Lo mismo que al registrar una posición: un cero de más no entra.
                    irreal, _ = PositionManager.validar_coherencia_precio_mercado(
                        precio_entrada=c.precio, precio_ref=precio_actual(datos, tk)
                    )
                    if irreal:
                        raise ValueError(irreal[0])
                    direccion = "SHORT" if c.venta else "LONG"
                    abierta = next(
                        (
                            p
                            for p in sp.posiciones_de(ident, PositionManager.cargar_posiciones())
                            if p["estado"] == "ABIERTA" and (p["ticker"], p["direccion"]) == (tk, direccion)
                        ),
                        None,
                    )
                    # Ya está comprado: los límites de capital y el horario no tienen nada que impedir.
                    if abierta:
                        if momento is not None and (desde := rentabilidad_portafolio.momento(abierta.get("entrada_ts"))) is not None and momento < desde:
                            raise ValueError(
                                f"la fecha es anterior a la entrada de la posición que ya tienes ({desde.strftime('%d/%m/%Y %H:%M')} NY)."
                            )
                        PositionManager.anadir_a_posicion(
                            abierta["id"],
                            cantidad_extra=c.acciones,
                            precio_extra=c.precio,
                            ignorar_limites_riesgo=True,
                            ts_referencia_iso=momento,
                            comision=c.comision,
                        )
                        if c.cambia_stop:
                            # Como en Posiciones: un Stop que el precio ya pasó no se acepta.
                            PositionManager.actualizar_posicion(
                                abierta["id"],
                                sl=c.sl or None,
                                tp=c.tp or None,
                                ignorar_limites_riesgo=True,
                                precio_actual_ref=precio_actual(datos, tk),
                            )
                        sumadas += 1
                    else:
                        PositionManager.abrir_posicion(
                            ticker=tk,
                            direccion=direccion,
                            precio_entrada=c.precio,
                            cantidad=c.acciones,
                            sl=c.sl or None,
                            tp=c.tp or None,
                            marco=captura["marco"],
                            setup=SETUP,
                            ignorar_limites_riesgo=True,
                            permitir_duplicado=True,
                            permitir_fuera_mercado=True,
                            portafolio_id=ident,
                            salida_por_partes=bool(params.get("salida_por_partes", True)),
                            entrada_ts=momento,
                            # La hora la escribiste tú: la vela de 5m que empieza a esa hora ya vigila el Stop y el objetivo.
                            contar_vela_de_entrada=momento is not None,
                            comision=c.comision,
                        )
                        nuevas += 1
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=f"{tk}: {exc} No se registró ninguna.") from exc
        except Exception:
            PositionManager.guardar_posiciones(antes)
            raise
        abiertas = [p for p in PositionManager.cargar_posiciones() if p["estado"] == "ABIERTA" and not p["ficticia"]]
    partes = [f"{nuevas} {'posición nueva' if nuevas == 1 else 'posiciones nuevas'}"] if nuevas else []
    if sumadas:
        partes.append(f"{sumadas} {'compra sumada' if sumadas == 1 else 'compras sumadas'} a las que ya tenías")
    return {"mensaje": f"✅ Registrado: {' y '.join(partes)}.", "aviso": _aviso_exposicion(abiertas, params)}


def _exigir_sin_cambios(ident: str, compras: list[Compra], posiciones: list[dict]) -> None:
    """Que cada activo siga como cuando se abrió el pop-up: así un reintento o una segunda pestaña no apuntan dos veces."""
    tienes: dict[tuple[str, bool], float] = {}
    for p in sp.posiciones_de(ident, posiciones):
        if p["estado"] == "ABIERTA":
            clave = (p["ticker"], p["direccion"] == "SHORT")
            tienes[clave] = tienes.get(clave, 0.0) + p["cantidad"]
    otras = [
        tk for c in compras if c.tenia is not None and abs(tienes.get((tk := c.ticker.strip().upper(), c.venta), 0.0) - c.tenia) > pares.tolerancia_cantidad(tk)
    ]
    if otras:
        raise HTTPException(
            status_code=409,
            detail=f"Tus acciones de {', '.join(otras)} han cambiado desde que abriste esto: puede que ya estén apuntadas."
            " No se registró nada. Ciérralo y mira «Tienes».",
        )


def _aviso_exposicion(abiertas: list[dict], params: dict) -> str:
    capital, tope = float(params.get("capital") or 0.0), float(params.get("exposicion_max_pct") or 0.0)
    if not params.get("gestion_riesgo_activa") or capital <= 0 or tope <= 0:
        return ""
    pct = 100.0 * sum(pares.ocupa_posicion(p) for p in abiertas) / capital
    if pct <= tope:
        return ""
    return (
        f"Tus posiciones abiertas suman el {pct:.0f} % de tu capital y tu máximo en 💼 Gestión de Riesgo es {tope:.0f} %: "
        "al registrar otra operación, la app te lo avisará."
    )


def opciones_para_enlazar(guardados: list[dict]) -> list[dict]:
    """Los portafolios que se pueden elegir al crear o editar una posición en Posiciones, con sus activos y lo que les
    queda por invertir."""
    posiciones = PositionManager.cargar_posiciones() if guardados else []
    return [
        {
            "id": c["id"],
            "etiqueta": capturas_portafolio.etiqueta(c),
            "objetivo": str((c["optimizacion"].get("params") or {}).get("objetivo") or ""),
            "marco": c["marco"],
            "libre": le_queda(c, posiciones),
            "activos": [{"ticker": t, "venta": v} for t, v in sorted(sp.activos_de(c))],
        }
        for c in guardados
        if c.get("optimizacion") and not c.get("cerrado")
    ]


def _exigir_que_quepa(captura: dict, ticker: str, coste: float) -> None:
    """Que esa posición quepa en lo que queda del capital del portafolio (con un 1 % de margen, como al registrar compras)."""
    queda = le_queda(captura)
    if queda is not None and coste > queda * 1.01 + 0.01:
        raise HTTPException(
            status_code=422,
            detail=f"No se puede añadir {ticker}: son ${coste:,.2f} y a este portafolio le quedan ${queda:,.2f} de su capital por invertir. "
            "Para incluirla, sube antes el capital del portafolio.",
        )


def exigir_enlazable(ident: str, ticker: str, direccion: str, ficticia: bool, marco: str, coste: float) -> tuple[str, str]:
    """Comprueba que esa posición puede ser de ese portafolio. Devuelve cómo se llama este y el marco en que se vigilará:
    un portafolio es a varios días, así que una posición de un marco intradía pasa al suyo."""
    _sin_replay()
    captura = captura_sin_cerrar(ident)
    if ficticia:
        raise HTTPException(status_code=422, detail="Una posición ficticia no puede ser de un portafolio: solo cuentan las reales.")
    if (ticker, direccion == "SHORT") not in sp.activos_de(captura):
        raise HTTPException(status_code=422, detail=f"{ticker} ({direccion}) no está en ese portafolio o tiene un 0 % en él.")
    _exigir_que_quepa(captura, ticker, coste)
    suyo = captura["marco"] if marco not in sp.MARCOS_LARGOS and captura.get("marco") in sp.MARCOS_LARGOS else marco
    return capturas_portafolio.etiqueta(captura), suyo


class EnlaceBody(BaseModel):
    posicion: str = Field(..., min_length=1, max_length=64)
    enlazar: bool


@router.put("/capturas/{ident}/posiciones")
def enlazar_posicion(ident: str, cuerpo: EnlaceBody, request: Request) -> dict:
    """🔗 Dice que una posición abierta es de este portafolio, o que ya no lo es. La posición no cambia en nada más."""
    _exigir_origen_local(request)
    _sin_replay()
    captura = captura_sin_cerrar(ident) if cuerpo.enlazar else _captura(ident)
    activos = sp.activos_de(captura)
    guardados = {c["id"] for c in capturas_portafolio.listar()}
    with PositionManager.bloqueo_posiciones():
        todas = PositionManager.cargar_posiciones()
        # Soltar se puede siempre, también la de un activo que no tiene peso.
        posibles = sp.para_enlazar(ident, activos, todas, guardados) if cuerpo.enlazar else [p for p in sp.posiciones_de(ident, todas) if p["estado"] == "ABIERTA"]
        p = next((p for p in posibles if p["id"] == cuerpo.posicion), None)
        if p is None:
            raise HTTPException(status_code=404, detail="Esa posición ya no está abierta o es de otro portafolio.")
        if cuerpo.enlazar and p.get("portafolio_id") != ident:
            _exigir_que_quepa(captura, p["ticker"], pares.ocupa_posicion(p))
        PositionManager.enlazar_portafolio(p["id"], ident if cuerpo.enlazar else None)
    return {"ok": True}
