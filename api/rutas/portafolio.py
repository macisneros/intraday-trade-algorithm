"""Endpoint `GET /api/portafolio`: pestaña «2️⃣ Portafolio» (portafolio diversificado por sectores).

Solo propone: no abre posiciones. Usa los ajustes en vivo (`config_interfaz.pkl`) y las velas publicadas por el
motor (`datos_vivo.pkl`); nunca descarga velas. El sector de los activos que aún no estén en la caché de
tickers se pide a Yahoo una vez y se guarda allí, igual que hace la pestaña de Streamlit.

Los botones de 📸 captura guardan el portafolio a la vista (`nucleo/capturas_portafolio.py`).
Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

from collections import Counter
import re
import sqlite3

import pandas as pd
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from api.esquemas import PortafolioResponse, SectoresResponse
from api.lectura_segura import leer_con_reintento, leer_paquete_datos_vivo_seguro
from api.rutas.ajustes import _exigir_origen_local
from api.rutas.portafolio_analisis import Contexto, OptimizarBody, cierres_diarios, preparar_analisis
from api.rutas.portafolio_seguimiento import _en_replay, capital_minimo, captura_sin_cerrar, lo_que_tienes, precio_actual, ultimo_precio
from api.rutas.radar import _cuadro_de_marco, _silenciar_avisos_streamlit, _unir_marcos
from api.seguridad import sanear_json
from nucleo import calendario_resultados, capturas_portafolio, criterios_portafolio, estrategia_entrada, motor_estado, nombre_en_filtros, optimizar_portafolio, pares, seguimiento_portafolio
from nucleo import portafolio_sectores as ps

router = APIRouter(prefix="/api", tags=["portafolio"])

MARCOS = ("5m", "15m", "1h", "4h", "1D", "1W")
_RE_TICKER = re.compile(r"[A-Z0-9][A-Z0-9.^=-]{0,14}")
_MAX_SECTORES_EXTRA = 500


@router.get("/sectores", response_model=SectoresResponse)
def obtener_sectores_activos(
    request: Request,
    tickers: str = Query("", description="Otros activos, separados por comas (los de una tabla que ya no estén en el Radar)."),
) -> SectoresResponse:
    """🏷️ Para los selectores «Por sector» y los menús de las tablas. No espera a Yahoo: los que falten se piden en
    segundo plano (los de `tickers`, solo si los pide la propia app)."""
    from nucleo import config_persistencia, riesgo_correlacionado as rc
    from positions_manager import PositionManager

    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto={}) or {}
    try:
        abiertas = list(PositionManager.obtener_tickers_abiertos(PositionManager.cargar_posiciones()))
    except Exception:
        abiertas = []
    propios = [*(cfg.get("tickers") or []), *(cfg.get("favoritos_ejecucion") or []), *abiertas]
    extra = [t for t in dict.fromkeys(tickers.upper().split(",")) if _RE_TICKER.fullmatch(t)][:_MAX_SECTORES_EXTRA]
    todos = [*propios, *extra]
    rc.pedir_sectores_en_fondo(propios if request.headers.get("sec-fetch-site") == "cross-site" else todos)
    pendiente = rc.descargando(todos)  # antes de leer: si acaba entre medias, se vuelve a mirar
    ejemplos = {s: list(tks) for s, tks in ps.EJEMPLOS_POR_SECTOR.items()}
    return SectoresResponse(sectores=rc.sectores_conocidos(todos), descargando=pendiente, ejemplos=ejemplos)


GLOBAL = "global"
COLS_FILA = ("Ticker", "Sector", "Veredicto", "Dirección", "Confluencia", "Precio", "Acciones", "Inversión $", "SL", "TP",
             "Riesgo $", "Peso del riesgo")
COLS_OPTIMO = ("Ticker", "Sector", "Veredicto", "Dirección", "Peso óptimo", "Monto $", "Acciones",
               "Aporte al riesgo", "Rend. esperado", "Rend. anual", "Volatilidad")
COLS_SIN_GESTION = ("Acciones", "Inversión $", "SL", "TP", "Riesgo $")


def _resultados(df: pd.DataFrame) -> dict[str, str]:
    try:
        return calendario_resultados.resultados_cercanos(df["Ticker"].tolist()) if "Ticker" in df.columns else {}
    except Exception:
        return {}


def _radar_por_sector(tickers: list[str], sectores: dict[str, str]) -> list[dict]:
    grupos: dict[str, list[str]] = {}
    for tk in tickers:
        grupos.setdefault(sectores.get(tk, ps.SIN_SECTOR), []).append(tk)
    orden = [*ps.SECTORES, *ps.GRUPOS_ETF, ps.INDICES, ps.SIN_SECTOR]
    filas = [{"Sector": s, "Activos": ", ".join(grupos[s]), "N": len(grupos[s])} for s in orden if s in grupos]
    filas += [{"Sector": s, "Activos": ", ".join(v), "N": len(v)} for s, v in grupos.items() if s not in orden]
    return filas


def _registros(df: pd.DataFrame | None, columnas) -> list[dict]:
    if not isinstance(df, pd.DataFrame) or df.empty:
        return []
    cols = [c for c in columnas if c in df.columns]
    return [sanear_json(f) for f in df[cols].to_dict(orient="records")]


def _gestion(params: dict, resumen: dict) -> dict:
    """Lo de 💼 Gestión de Riesgo que acompaña a una captura."""
    from sl_live_sync import obtener_parametros_sl_activos

    riesgo = obtener_parametros_sl_activos(params)
    return {
        "capital": float(params.get("capital") or 0.0),
        "riesgo_pct": riesgo["riesgo_pct"] * 100.0,
        "ratio_rr": riesgo["ratio_rr"],
        **{k: resumen.get(k) for k in ("riesgo_total", "riesgo_pct_cuenta", "inversion_total")},
    }


@router.get("/portafolio/ahora", response_model=PortafolioResponse)
def obtener_portafolio_ahora(
    marco: str = Query(GLOBAL),
    compras: str = Query("", description="Activos que cuentan como compra, separados por comas."),
    ventas: str = Query(""),
    captura: str = Query("", description="Portafolio guardado del que se quieren también sus posiciones."),
) -> PortafolioResponse:
    """Las señales y la 💼 Gestión de Riesgo de ahora de esos activos, para las capturas. En ⏪ Replay no hay «ahora»."""
    lado = {
        t: hacia
        for lista, hacia in ((compras, "COMPRA"), (ventas, "VENTA"))
        for t in lista.upper().split(",")
        if _RE_TICKER.fullmatch(t)
    }
    d = _portafolio("Compras y ventas", marco, 1, True, False, activos=lado, id_captura=captura)
    if d.modo_replay:
        return PortafolioResponse(disponible=False, motivo="En Replay no hay datos de ahora.", marco=d.marco, modo_replay=True)
    if captura and not d.disponible and not _en_replay():
        # Con el Radar vacío no hay señales, pero tus posiciones siguen ahí.
        params = (leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None) or {}).get("params") or {}
        _, paquete = leer_paquete_datos_vivo_seguro()
        paquete = paquete if isinstance(paquete, dict) else {}
        datos = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
        d.gestion_riesgo_activa = bool(params.get("gestion_riesgo_activa", True))
        d.fraccionadas = bool(params.get("permitir_fraccionadas", False))
        d.capital = float(params.get("capital") or 0.0)
        suyo = lo_que_tienes(captura, {(t, v == "VENTA") for t, v in lado.items()}, datos, d.capital)
        for k, v in sanear_json(suyo).items():
            setattr(d, k, v)
    if captura:
        d.meses = _campana(captura)
        d.bolsa = _bolsa()
        _con_estrategia(d, captura)
    return d


def _con_estrategia(d: PortafolioResponse, ident: str) -> None:
    """⏳ La estrategia de entrada de ese guardado, qué activos esperan y 📏 lo que costó o ahorró esperar."""
    from positions_manager import PositionManager

    c = next((x for x in capturas_portafolio.listar() if x["id"] == ident), None)
    if c is None:
        return
    cfg = estrategia_entrada.normalizar(c.get("entrada"))
    d.estrategia = cfg
    try:
        suyas = seguimiento_portafolio.posiciones_de(ident, PositionManager.cargar_posiciones())
    except Exception:
        return
    _, paquete = leer_paquete_datos_vivo_seguro()
    paquete = paquete if isinstance(paquete, dict) else {}
    datos = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
    diarios = {t: (v or {}).get("1D") for t, v in datos.items() if isinstance(v, dict)}
    senales = {str(f.get("Ticker")): f.get("Veredicto") for f in d.filas or [] if isinstance(f, dict)}
    d.coste_espera = sanear_json(estrategia_entrada.coste_de_esperar(suyas, diarios))
    if not c.get("cerrado"):
        resultados = calendario_resultados.fechas_proximas([str(f.get("Ticker")) for f in c.get("filas") or []]) if estrategia_entrada.usa(cfg, "resultados") else {}
        d.espera = sanear_json(estrategia_entrada.estado(cfg, c, suyas, diarios, lambda t: precio_actual(datos, t), senales.get, resultados_de=resultados.get))


_N = estrategia_entrada.NUMEROS


def _num(clave: str):
    minimo, maximo, defecto, entero = _N[clave]
    return Field(int(defecto) if entero else defecto, ge=minimo, le=maximo, **({} if entero else {"allow_inf_nan": False}))


class CondicionEntradaBody(BaseModel):
    """Una condición de la ⏳ estrategia de entrada (`estrategia_entrada.MODOS`) con sus números."""

    modo: str = Field(..., pattern="^(" + "|".join(estrategia_entrada.MODOS) + ")$")
    dias: int = _num("dias")
    pct: float = _num("pct")
    atr: float = _num("atr")
    sube_pct: float = _num("sube_pct")
    precio: float = _num("precio")
    ema: int = _num("ema")
    soporte_dias: int = _num("soporte_dias")
    soporte_pct: float = _num("soporte_pct")
    rsi: float = _num("rsi")
    dia_mes: int = _num("dia_mes")
    resultados_dias: int = _num("resultados_dias")
    referencia: str = Field("compra", pattern="^(compra|maximo)$")


class EntradaCapturaBody(CondicionEntradaBody):
    # Las de más, combinadas con la primera: con `union` «o», toca con cualquiera; con «y», con todas.
    mas: list[CondicionEntradaBody] = Field(default_factory=list, max_length=estrategia_entrada.MAX_MAS)
    union: str = Field("o", pattern="^(o|y)$")
    max_espera: int = Field(0, ge=0, le=estrategia_entrada.MAX_DIAS)
    primera: bool = False
    # Solo la de ese activo; con `general`, le quita la suya y vuelve a seguir la del portafolio.
    ticker: str | None = Field(None, min_length=1, max_length=20)
    general: bool = False


@router.put("/portafolio/capturas/{ident}/entrada")
def cambiar_entrada_captura(ident: str, cuerpo: EntradaCapturaBody, request: Request) -> dict:
    """⏳ Cuándo se propone la siguiente parte de sus activos, o de uno (`ticker`). No apunta ni cambia ninguna compra."""
    _exigir_origen_local(request)
    captura_sin_cerrar(ident)
    if cuerpo.general and not cuerpo.ticker:
        raise HTTPException(status_code=422, detail="Volver a la general es de un activo: falta cuál.")
    ticker = cuerpo.ticker.strip().upper() if cuerpo.ticker else None
    nueva = None if cuerpo.general else cuerpo.model_dump(exclude={"ticker", "general"})
    try:
        hecha = capturas_portafolio.cambiar_entrada(ident, nueva, ticker)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (sqlite3.Error, OSError) as exc:
        raise HTTPException(status_code=500, detail="No se pudo cambiar la estrategia. Inténtalo de nuevo.") from exc
    if hecha is None:
        raise HTTPException(status_code=404, detail="Ese portafolio ya no está guardado.")
    return {"ok": True, "estrategia": hecha}


class AvisosCapturaBody(BaseModel):
    avisar: bool


@router.put("/portafolio/capturas/{ident}/avisos")
def cambiar_avisos_captura(ident: str, cuerpo: AvisosCapturaBody, request: Request) -> dict:
    """🔔 Si el motor avisa cuando toca la siguiente parte de sus activos (solo en uno en marcha)."""
    _exigir_origen_local(request)
    captura_sin_cerrar(ident)
    try:
        hecho = capturas_portafolio.cambiar_avisos(ident, cuerpo.avisar)
    except (sqlite3.Error, OSError) as exc:
        raise HTTPException(status_code=500, detail="No se pudo cambiar el aviso. Inténtalo de nuevo.") from exc
    if not hecho:
        raise HTTPException(status_code=404, detail="Ese portafolio ya no está guardado.")
    return {"ok": True, "avisar": cuerpo.avisar}


def _bolsa() -> dict:
    """Festivos y cierres tempranos conocidos y si el horario es el extendido (como el formulario de Posiciones)."""
    from nucleo import sesion_bolsa

    cal = sesion_bolsa.leer_archivo()
    festivos, cierres = cal.get("festivos"), cal.get("cierres")
    params = (leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None) or {}).get("params") or {}
    return {
        "festivos": sorted(festivos) if isinstance(festivos, dict) else [],
        "cierres": dict(cierres) if isinstance(cierres, dict) else {},
        "extendido": bool(params.get("horario_extendido", False)),
    }


def _campana(ident: str) -> dict | None:
    """🔔 La de un portafolio guardado, con los cierres publicados. Nunca deja sin lo demás."""
    try:
        c = next((c for c in capturas_portafolio.listar() if c["id"] == ident), None)
        _, paquete = leer_paquete_datos_vivo_seguro()
        if c is None or not isinstance(paquete, dict):
            return None
        datos = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
        return sanear_json(seguimiento_portafolio.campana(c, cierres_diarios(datos, [f["Ticker"] for f in c["filas"]], paquete)))
    except Exception:
        return None


@router.get("/portafolio/capturas/{ident}/campana")
def obtener_campana_cerrado(ident: str) -> dict:
    """🔔 {meses} de uno ya cerrado, con los cierres hasta su última venta: así no cambia cada día. Con los de 5 años, porque los
    publicados dejan atrás los más viejos. Vacío si no se puede dar (en ⏪ Replay, tampoco)."""
    from positions_manager import PositionManager

    c = next((c for c in capturas_portafolio.listar() if c["id"] == ident), None)
    if c is None or not c.get("cerrado") or _en_replay():
        return {}
    try:
        fin = seguimiento_portafolio.fin_de(c, seguimiento_portafolio.posiciones_de(ident, PositionManager.cargar_posiciones()))
        tickers = [f["Ticker"] for f in c["filas"]]
        _, paquete = leer_paquete_datos_vivo_seguro()
        paquete = paquete if isinstance(paquete, dict) else {}
        datos = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
        cierres, _ = Contexto({}, [], datos, False, paquete).cierres_largos(tickers)
        return sanear_json({"meses": seguimiento_portafolio.campana(c, cierres, fin)})
    except Exception:
        return {}


@router.get("/portafolio/capturas")
def obtener_capturas(
    limite: int = Query(10, ge=1, le=100),
    desde: int = Query(0, ge=0),
    abiertos: bool = Query(False, description="Solo los que siguen en marcha."),
    ident: str = Query("", max_length=64, description="Solo ese."),
) -> dict:
    """📸 Capturas de portafolios, de la más nueva a la más vieja, y detrás las cerradas. `abiertas`: los activos en los que aún
    tiene posiciones (sin ninguna se puede cerrar); `vendidas`: cuántas ventas lleva. `cerrados`: cuántos cerrados hay, que
    se ven en el Diario de Posiciones."""
    from positions_manager import PositionManager

    todas = capturas_portafolio.listar()
    cerrados = sum(bool(c.get("cerrado")) for c in todas)
    if abiertos:
        todas = [c for c in todas if not c.get("cerrado")]
    if ident:
        todas = [c for c in todas if c["id"] == ident]
    n = len(todas)
    # Si ya no hay tantas (se borró alguna), la última página que quede.
    desde = min(desde, max(0, (n - 1) // limite * limite))
    posiciones = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or []
    return {
        "total": n,
        "cerrados": cerrados,
        "desde": desde,
        "capturas": [
            {
                **c,
                "nombre": c.get("nombre") or capturas_portafolio.nombre_defecto(c),
                "nombre_defecto": capturas_portafolio.nombre_defecto(c),
                "capital": capturas_portafolio.capital_de(c),
                "fecha": capturas_portafolio.fecha_ny(c["creada"]),
                "abiertas": seguimiento_portafolio.abiertas_de(c["id"], posiciones),
                "vendidas": sum(p["estado"] != "ABIERTA" for p in seguimiento_portafolio.posiciones_de(c["id"], posiciones)),
                "columnas": [k for k in COLS_FILA if any(k in f for f in c["filas"])],
            }
            for c in todas[desde : desde + limite]
        ],
    }


@router.post("/portafolio/optimizar")
def optimizar(cuerpo: OptimizarBody, request: Request) -> dict:
    """⚖️ Pesos óptimos de esos activos según el objetivo, con los cierres diarios publicados (sin descargar nada)."""
    _exigir_origen_local(request)
    ctx = preparar_analisis(cuerpo)
    try:
        r = optimizar_portafolio.optimizar(
            ctx.activos,
            ctx.cierres(),
            objetivo=cuerpo.objetivo,
            meta=cuerpo.metas().get(cuerpo.objetivo),
            monto=cuerpo.monto,
            fraccionadas=bool(ctx.params.get("permitir_fraccionadas", False)),
            **cuerpo.comunes(),
        )
    except optimizar_portafolio.ErrorOptimizar as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    fuera = {"Dirección"} if all(a["senal"] in ("", a["veredicto"]) for a in ctx.activos) else set()
    r["columnas"] = [k for k in COLS_OPTIMO if k in r["filas"][0] and k not in fuera]
    return sanear_json(r)


class CapturaBody(BaseModel):
    marco: str
    direccion: str
    max_por_sector: int = Field(..., ge=1, le=5)
    por_sector: dict[str, int] | None = None
    incluir_indices: bool = False
    solo_veredicto: bool = True
    # Con qué criterios se eligieron (con comas), si no fue la Confluencia.
    criterio: str | None = None
    a_mano: list[str] = Field(default_factory=list, max_length=1000)
    excluidos: list[str] = Field(default_factory=list, max_length=1000)
    filas: list[dict] = Field(..., min_length=1, max_length=1000)
    gestion: dict | None = None
    # Si 💼 Gestión de Riesgo estaba encendida (sin decirlo, lo estaba si trae `gestion`).
    gestion_activa: bool | None = None
    # ⚖️ {params, resultado}: lo que se eligió y el reparto que salió, si se captura el óptimo.
    optimizacion: dict | None = None


@router.post("/portafolio/capturas")
def guardar_captura(cuerpo: CapturaBody, request: Request) -> dict:
    """📸 Guarda el portafolio tal como se ve: si se calculara otra vez, los precios ya podrían ser otros."""
    _exigir_origen_local(request)
    try:
        captura = capturas_portafolio.guardar(cuerpo.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (sqlite3.Error, OSError) as exc:
        raise HTTPException(status_code=500, detail="No se pudo guardar el portafolio. Inténtalo de nuevo.") from exc
    return {"ok": True, "id": captura["id"]}


class NombreCapturaBody(BaseModel):
    nombre: str = Field("", max_length=200)


@router.put("/portafolio/capturas/{ident}/nombre")
def renombrar_captura(ident: str, cuerpo: NombreCapturaBody, request: Request) -> dict:
    """✏️ Cambia el nombre de un portafolio guardado; vacío vuelve al de por defecto.

    `filtros`: también cambió en los filtros puestos en las tablas de Posiciones, que hay que volver a leer."""
    _exigir_origen_local(request)
    antes = captura_sin_cerrar(ident)
    try:
        nombre = capturas_portafolio.renombrar(ident, cuerpo.nombre)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (sqlite3.Error, OSError) as exc:
        raise HTTPException(status_code=500, detail="No se pudo cambiar el nombre. Inténtalo de nuevo.") from exc
    if nombre is None:
        raise HTTPException(status_code=404, detail="Ese portafolio ya no está guardado.")
    ahora = next((c for c in capturas_portafolio.listar() if c["id"] == ident), antes)
    try:
        filtros = nombre_en_filtros.renombrar(capturas_portafolio.etiqueta(antes), capturas_portafolio.etiqueta(ahora))
    except Exception:  # El nombre ya está cambiado: un filtro sin poner al día no lo deshace.
        filtros = False
    return {"ok": True, "nombre": nombre, "filtros": filtros}


class PartesCapturaBody(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=20)
    partes: int = Field(..., ge=1, le=capturas_portafolio.MAX_PARTES)
    en_total: bool = False
    # Con `en_total`: lo que falta, en partes iguales, en vez de completar primero la parte empezada.
    iguales: bool = False


@router.put("/portafolio/capturas/{ident}/partes")
def cambiar_partes_captura(ident: str, cuerpo: PartesCapturaBody, request: Request) -> dict:
    """En cuántas partes se entra en ese activo: cada uno puede llevar las suyas. `en_total`: contando las compras que ya lleva."""
    _exigir_origen_local(request)
    captura_sin_cerrar(ident)
    try:
        esta = capturas_portafolio.cambiar_partes(ident, cuerpo.ticker.strip().upper(), cuerpo.partes, cuerpo.en_total, cuerpo.iguales)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (sqlite3.Error, OSError) as exc:
        raise HTTPException(status_code=500, detail="No se pudieron cambiar las partes. Inténtalo de nuevo.") from exc
    if not esta:
        raise HTTPException(status_code=404, detail="Ese portafolio ya no está guardado.")
    return {"ok": True}


class VolverBody(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=20)


@router.put("/portafolio/capturas/{ident}/volver")
def volver_a_comprar_captura(ident: str, cuerpo: VolverBody, request: Request) -> dict:
    """Vuelve a proponer las compras de un activo del que saliste. No apunta ninguna."""
    _exigir_origen_local(request)
    captura_sin_cerrar(ident)
    try:
        esta = capturas_portafolio.volver_a_comprar(ident, cuerpo.ticker.strip().upper())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (sqlite3.Error, OSError) as exc:
        raise HTTPException(status_code=500, detail="No se pudo cambiar. Inténtalo de nuevo.") from exc
    if not esta:
        raise HTTPException(status_code=404, detail="Ese portafolio ya no está guardado.")
    return {"ok": True}


class CapitalCapturaBody(BaseModel):
    capital: float = Field(..., ge=capturas_portafolio.CAPITAL_MIN, le=capturas_portafolio.CAPITAL_MAX, allow_inf_nan=False)


@router.put("/portafolio/capturas/{ident}/capital")
def cambiar_capital_captura(ident: str, cuerpo: CapitalCapturaBody, request: Request) -> dict:
    """💰 Con cuánto dinero trabaja ese portafolio. No toca el capital de 💼 Gestión de Riesgo.

    No puede ser menos de lo que ya tiene invertido (sin contar lo que pusieron o quitaron sus ventas)."""
    _exigir_origen_local(request)
    minimo = capital_minimo(ident)
    if cuerpo.capital < minimo - 0.01:
        raise HTTPException(status_code=422, detail=f"No puede ser menos de ${minimo:,.2f}: es lo que necesitan las posiciones que ya tiene.")
    captura_sin_cerrar(ident)
    try:
        esta = capturas_portafolio.cambiar_capital(ident, cuerpo.capital)
    except (sqlite3.Error, OSError) as exc:
        raise HTTPException(status_code=500, detail="No se pudo cambiar el capital. Inténtalo de nuevo.") from exc
    if not esta:
        raise HTTPException(status_code=404, detail="Ese portafolio ya no está guardado.")
    return {"ok": True}


class EliminarCapturasBody(BaseModel):
    ids: list[str] = Field(..., min_length=1)


@router.post("/portafolio/capturas/eliminar")
def eliminar_capturas(cuerpo: EliminarCapturasBody, request: Request) -> dict:
    """Sus posiciones no se borran: solo dejan de ser de ese portafolio."""
    from positions_manager import PositionManager

    _exigir_origen_local(request)
    eliminadas = capturas_portafolio.borrar(*cuerpo.ids)
    if eliminadas:
        PositionManager.soltar_portafolios(cuerpo.ids)
    return {"ok": True, "eliminadas": eliminadas}


def _leer_cantidades(textos: list[str]) -> dict[str, int] | None:
    """["Tecnología:3", "Salud:0"] → {"Tecnología": 3, "Salud": 0}. ValueError si alguna no se entiende."""
    salida = {}
    for texto in textos:
        nombre, _, n = texto.rpartition(":")
        if not nombre.strip() or not n.isdecimal() or len(n) > 4:
            raise ValueError(f"Cantidad por sector no válida: {texto[:60]}")
        salida[nombre.strip()] = int(n)
    return salida or None


@router.get("/portafolio", response_model=PortafolioResponse)
def obtener_portafolio(
    direccion: str = Query("Solo compras"),
    marco: str = Query(GLOBAL),
    max_por_sector: int = Query(1, ge=1, le=5),
    sector: list[str] = Query([], max_length=50, description="«Sector:cuántos», repetido: manda sobre max_por_sector e incluir_indices en ese sector."),
    incluir_indices: bool = Query(False),
    solo_veredicto: bool = Query(True, description="Solo activos en COMPRA o VENTA; si no, cualquiera del Radar."),
    criterio: str = Query(criterios_portafolio.POR_DEFECTO, description="Quién entra si un sector tiene más de los que caben; varios, con comas. Vacío: solo los de `mano`."),
    mano: str = Query("", description="Activos del Radar que entran además de los elegidos, separados por comas."),
    excluir: str = Query("", description="Activos que se quitan de los elegidos sin poner otro en su sitio, separados por comas."),
) -> PortafolioResponse:
    try:
        criterios = criterios_portafolio.leer(criterio)
        por_sector = _leer_cantidades(sector)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # Con solo veredictos sigue eligiendo la Confluencia.
    if solo_veredicto:
        criterios = ()
    a_mano, excluidos = (tuple(t for t in dict.fromkeys(x.upper().split(",")) if _RE_TICKER.fullmatch(t)) for x in (mano, excluir))
    r = _portafolio(
        direccion, marco, max_por_sector, incluir_indices, solo_veredicto, criterios=criterios, por_sector=por_sector, a_mano=a_mano,
        excluidos=excluidos,
    )
    if not solo_veredicto and not criterios:
        r.criterio, r.descartados = "", []
    return r


def _portafolio(
    direccion: str,
    marco: str,
    max_por_sector: int,
    incluir_indices: bool,
    solo_veredicto: bool,
    activos: dict[str, str] | None = None,
    criterios: tuple[str, ...] = (),
    por_sector: dict[str, int] | None = None,
    a_mano: tuple[str, ...] = (),
    excluidos: tuple[str, ...] = (),
    id_captura: str = "",
) -> PortafolioResponse:
    if direccion not in ps.DIRECCIONES:
        raise HTTPException(status_code=422, detail=f"Dirección no válida: {direccion}")
    if marco != GLOBAL and marco not in MARCOS:
        raise HTTPException(status_code=404, detail=f"Marco no válido: {marco}")
    _silenciar_avisos_streamlit()

    base: dict = {
        "direccion": direccion,
        "max_por_sector": max_por_sector,
        "incluir_indices": incluir_indices,
        "solo_veredicto": solo_veredicto,
    }
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    if not isinstance(foto, dict) or not isinstance(foto.get("params"), dict):
        return PortafolioResponse(
            disponible=False, marco=marco, motivo="Todavía no hay configuración compartida.", **base
        )
    params = dict(foto["params"])
    params["modo_replay"] = False
    marco_ui = str(params.get("marco", "5m"))
    marco_ef = marco_ui if marco == GLOBAL else marco
    base.update(marco_interfaz=marco_ui, marco=marco_ef)

    tickers = [str(t).strip().upper() for t in (params.get("tickers") or []) if str(t).strip()]
    # Los del portafolio pedido se quedan, aunque hoy no pudieran entrar.
    tickers = [t for t in tickers if pares.en_portafolio(t) or t in (activos or {})]
    if not tickers:
        return PortafolioResponse(
            disponible=False, motivo="Agrega activos a 📡 Activos en Radar para armar un portafolio.", **base
        )

    meta, paquete = leer_paquete_datos_vivo_seguro()
    if not isinstance(meta, dict) or not isinstance(paquete, dict):
        return PortafolioResponse(disponible=False, motivo="El motor aún no ha publicado velas.", **base)
    datos_mtf = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
    if not datos_mtf:
        return PortafolioResponse(disponible=False, motivo="El paquete publicado no tiene velas.", **base)

    from api.rutas.replay import aplicar_replay_a_datos

    # Igual que Streamlit: el instante de Replay se recorta con el marco global (marco_ui),
    # no con el marco pedido (el de una captura puede ser otro), para mantener un único punto en el tiempo.
    datos_mtf, en_replay, replay_ts_iso, _ = aplicar_replay_a_datos(datos_mtf, marco_ui)

    # Como en Streamlit: otro marco se evalúa con tu misma configuración, solo cambiando el marco.
    params_m = {**params, "marco": marco_ef}
    if en_replay and replay_ts_iso:
        params_m["modo_replay"] = True
        params_m["replay_ts_iso"] = replay_ts_iso
    try:
        cuadro, _ = _cuadro_de_marco(
            paquete, foto, params_m, dict(foto.get("estado_ui") or {}), datos_mtf, marco_ef
        )
    except Exception as exc:  # una evaluación fallida no debe dar un error 500
        return PortafolioResponse(
            disponible=False, motivo=f"No se pudieron evaluar los veredictos en {marco_ef}: {exc}", **base
        )

    if isinstance(cuadro, pd.DataFrame) and "Ticker" in cuadro.columns:
        # El Cuadro es el del Radar, con sus divisas.
        dentro = [pares.en_portafolio(t) or t in tickers for t in cuadro["Ticker"].astype(str).str.upper()]
        cuadro = cuadro if all(dentro) else cuadro[dentro]
    sectores = ps.obtener_sectores(tickers)
    if por_sector is not None:
        hay = Counter(sectores.get(tk, ps.SIN_SECTOR) for tk in tickers)
        caben = ps.cupos(max_por_sector, por_sector, incluir_indices, hay)
        base["por_sector"] = {s: min(n, hay[s]) for s, n in caben.items()}
    # Un guardado se compara con tus posiciones: con su mismo precio.
    precios = {tk: precio_actual(datos_mtf, tk) if id_captura else ultimo_precio(datos_mtf, tk, marco_ef) for tk in tickers}
    params_plan = {**params, "gestion_riesgo_activa": True}

    diario = {tk: (datos_mtf.get(tk) or {}).get("1D") for tk in tickers}
    cierres = {tk: df["Close"] for tk, df in diario.items() if isinstance(df, pd.DataFrame) and "Close" in df.columns}

    nota, elegir, columnas_criterio = "", None, []
    if criterios:
        base["criterio"] = ",".join(criterios)
        usados = criterios
        if en_replay:
            usados = tuple(k for k in criterios if not criterios_portafolio.CRITERIOS[k].de_yahoo)
        if usados != criterios:
            por = "por el resto de criterios" if usados else "por «Menos parecidos»"
            nota = f"En Replay se elige {por}: los datos de las empresas son los de ahora, no los de entonces."
            usados = usados or (criterios_portafolio.POR_DEFECTO,)
        columnas_criterio = [criterios_portafolio.PUESTO] if len(usados) > 1 else []
        columnas_criterio += [criterios_portafolio.CRITERIOS[k].columna for k in usados]
        elegidos_una_vez: dict = {}

        def elegir(candidatos: list[dict], maximo: dict[str, int]) -> tuple[dict, dict]:
            if not elegidos_una_vez:
                elegidos_una_vez["r"] = criterios_portafolio.elegir_por(candidatos, cierres, maximo, usados)
            return elegidos_una_vez["r"]

    elif not solo_veredicto and activos is None:
        # Sin criterio no se elige a nadie: solo están los añadidos a mano.
        def elegir(candidatos: list[dict], maximo: dict[str, int]) -> tuple[dict, dict]:
            return {}, {c["Ticker"]: "Sin criterio" for c in candidatos}

    def armar(en_todos: bool) -> dict:
        return ps.armar_portafolio(
            cuadro,
            sectores,
            direccion=direccion,
            max_por_sector=max_por_sector,
            por_sector=por_sector,
            incluir_indices=incluir_indices,
            precios=precios,
            capital=params.get("capital"),
            solo_veredicto=solo_veredicto,
            plan=lambda tk, hacia: ps.plan_supuesto(datos_mtf.get(tk) or {}, marco_ef, hacia, params_plan, tk),
            plan_en_todos=en_todos,
            activos=activos,
            elegir=elegir,
            a_mano=a_mano,
            excluidos=excluidos,
        )

    res = armar(False)
    r = res["resumen"]
    con_datos = {f["Ticker"] for k in ("filas", "descartados") for f in res[k].to_dict(orient="records")}
    gestion = bool(params.get("gestion_riesgo_activa", True))

    df = res["filas"]
    if not df.empty:
        df["Peso del riesgo"] = ps.pesos_del_riesgo(df, datos_mtf, marco_ef, params)
    # Con solo veredictos la dirección ya la dice el propio veredicto.
    visibles = [c for c in COLS_FILA if not solo_veredicto or c != "Dirección"]
    visibles[2:2] = columnas_criterio
    cols = [c for c in visibles if gestion or c not in COLS_SIN_GESTION]
    captura = None
    if not gestion and not df.empty:
        supuesto = armar(True)
        supuesto["filas"]["Peso del riesgo"] = df["Peso del riesgo"]
        captura = {
            "filas": _registros(supuesto["filas"], visibles),
            "gestion": sanear_json(_gestion(params, supuesto["resumen"])),
        }

    return PortafolioResponse(
        disponible=True,
        gestion_riesgo_activa=gestion,
        gestion=sanear_json(_gestion(params, r)) if gestion else None,
        captura=captura,
        capital=float(params.get("capital") or 0.0),
        fraccionadas=bool(params.get("permitir_fraccionadas", False)),
        n_sectores_total=len(ps.SECTORES),
        resumen=sanear_json(dict(r)),
        columnas=[c for c in cols if c in df.columns],
        filas=_registros(df, cols),
        descartados=_registros(res["descartados"], ("Ticker", "Sector", *columnas_criterio, "Veredicto", "Confluencia", "Motivo")),
        columnas_criterio=columnas_criterio,
        nota_criterio=nota,
        a_mano=r["a_mano"],
        excluidos=r["excluidos"],
        a_mano_sin_datos=[t for t in a_mano if t in tickers and t not in con_datos],
        radar_por_sector=_radar_por_sector(tickers, sectores),
        modo_replay=bool(en_replay),
        replay_ts_iso=str(replay_ts_iso or ""),
        resultados={} if en_replay else _resultados(df),
        **(
            sanear_json(
                lo_que_tienes(
                    id_captura, {(t, v == "VENTA") for t, v in (activos or {}).items()}, datos_mtf, float(params.get("capital") or 0.0)
                )
            )
            if id_captura and not en_replay
            else {}
        ),
        dia_cierres=max((str(pd.Timestamp(s.index[-1]).date()) for s in cierres_diarios(datos_mtf, tickers, paquete).values()), default=""),
        **base,
    )
