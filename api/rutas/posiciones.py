"""Endpoints de la pestaña 6️⃣ Posiciones y Diario (lectura y escritura local segura).

Todas las escrituras:
- exigen origen local y `application/json` mediante `_exigir_origen_local(request)` (403 fuera de localhost, 415 sin JSON);
- usan `PositionManager` (con `bloqueo_posiciones()` y escritura atómica con respaldo `.bak`).

Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

from datetime import date, datetime, time as dt_time, timedelta
import sqlite3
from typing import Any

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from api.esquemas import PosicionesResponse
from api.lectura_segura import leer_con_reintento
from api.rutas.ajustes import _exigir_origen_local
from api.seguridad import sanear_respuesta
from nucleo import capital_cuenta, capturas_portafolio, config_persistencia, config_schema, eventos_macro, frente_al_mercado, motor_estado, movimientos_capital, pares, precio_en_vivo, posiciones_borradas, saltos, sesion_bolsa
from nucleo.market_service import MarketDataService, _REGEX_TICKER_VALIDO
from nucleo.posiciones_logica import (
    _estilo_estado_col,
    _estilo_pnl_col,
    _estilo_tipo_col,
    _fmt_precio,
    _fmt_qty,
    _fmt_r,
    _fmt_signed_pct,
    _fmt_signed_usd,
    calcular_cantidad_desde_monto,
)
from nucleo.diario_metricas import pct_ganancias_y_perdidas, pnl_pct_invertido
from nucleo.portafolio_sectores import SIN_SECTOR
from nucleo.posiciones_vista import (
    EVENTOS_ALERTA,
    detalle_alerta_salida,
    etiquetas_selector_abiertas,
    etiquetas_selector_cerradas,
    extraer_plan_ticker_desde_tablero,
    fila_abierta,
    fila_cerrada,
    pct_sobre_puesto,
    setup_con_portafolio,
    texto_plan,
)
from nucleo.ticker_cache_disco import _leer_payload_cache_disco, normalizar_lista_tickers
from positions_manager import (
    MARCOS_EVAL_CONDICION,
    MOTIVOS_CIERRE_VALIDOS,
    TZ_NY,
    FueraDeMercado,
    LimiteDeRiesgo,
    PositionManager,
    normalizar_condiciones_cierre,
    resumir_condiciones_cierre,
)
from stop_loss_calculator import es_veredicto_accionable

router = APIRouter(prefix="/api", tags=["posiciones"])

PERIODOS_DIARIO = [
    "Todo el historial",
    "Hoy",
    "Últimos 2 días",
    "Últimos 7 días",
    "Últimos 30 días",
    "Rango personalizado",
]
TIPOS_DIARIO = ["Todas", "Solo reales", "Solo ficticias"]


# ---------------------------------------------------------------------------
# Modelos de escritura
# ---------------------------------------------------------------------------


# Lo que puede pasarse del riesgo máximo por operación una compra confirmada con «✅ Entré».
MARGEN_RIESGO_ENTRE = 0.05


class NuevaPosicionRequest(BaseModel):
    origen: str = "manual"
    ticker: str
    direccion: str = "LONG"
    precio_entrada: float
    cantidad: float | None = None
    monto_usd: float | None = None
    sl: float | None = None
    tp: float | None = None
    marco: str = "5m"
    setup: str = "-"
    entrada_ts: str | None = None
    nota: str = ""
    ficticia: bool = False
    condiciones_cierre: dict[str, Any] | None = None
    promediar_pos_id: str | None = None
    ignorar_limites_riesgo: bool = False
    permitir_fuera_mercado: bool = False
    permitir_duplicado: bool = False
    validar_ticker_mercado: bool = False
    # 💾 Portafolio guardado del que es, solo en una posición nueva: al promediar, es del que ya sea.
    portafolio_id: str | None = Field(default=None, max_length=64)
    # 🪜 «✅ Entré» desde una tarjeta: plan de entrada escalonada (posición nueva) o parte confirmada (promediar).
    plan_entrada: dict[str, Any] | None = None
    parte_plan: int | None = Field(default=None, ge=1, le=10)
    # 🏁 «✅ Entré»: si el plan que se veía salía por partes. Sin él, el ajuste de ahora.
    salida_por_partes: bool | None = None
    # Al promediar, las acciones que tenía la posición en pantalla: si ya no son esas, no se suma dos veces.
    tenia: float | None = Field(default=None, ge=0)
    # Al promediar: el Stop y el objetivo de `sl` y `tp` pasan a ser los de la posición (los cambiaste o se recalcularon).
    cambia_niveles: bool = False
    # 💸 Lo que cobró el bróker por esta compra (USD): se resta del resultado al cerrar.
    comision: float | None = Field(default=None, ge=0, le=1e7)
    # ⚖️ Apalancamiento de esta operación (×1 a ×1000): solo retiene el margen. Sin él, el de las divisas en ellas y ×1
    # en lo demás. Al promediar no cuenta: sigue el de la posición.
    apalancamiento: float | None = Field(default=None, ge=1.0, le=1000.0)


class DescartarParteRequest(BaseModel):
    parte: int | None = Field(default=None, ge=1, le=10)
    # «✋ No pondré más partes»: da la entrada por terminada (descarta todas las partes pendientes).
    todas: bool = False


class CerrarPosicionRequest(BaseModel):
    precio_salida: float
    motivo_cierre: str = "Manual"
    salida_ts: str | None = None
    nota: str | None = None
    cantidad_cerrar: float | None = None
    # Las acciones que tenía la posición en pantalla: si ya no son esas, no se cierra dos veces.
    tenia: float | None = Field(default=None, ge=0)
    # 💸 Lo que cobró el bróker por esta venta (USD): se resta de su resultado.
    comision_cierre: float | None = Field(default=None, ge=0, le=1e7)


class IgnorarAlertaRequest(BaseModel):
    nivel: str = "AMBOS"
    hasta_ts: str | None = None


class EditarPosicionAbiertaRequest(BaseModel):
    precio_entrada: float | None = None
    sl: float | None = None
    tp: float | None = None
    cantidad: float | None = None
    nota: str | None = None
    en_breakeven: bool | None = None
    condiciones_cierre: dict[str, Any] | None = None
    # 💾 Portafolio guardado del que es; vacío o null, de ninguno.
    portafolio_id: str | None = Field(default=None, max_length=64)
    ignorar_limites_riesgo: bool = False
    ts_referencia: str | None = None
    # Último precio en pantalla: un Stop nuevo que ya haya pasado no se acepta.
    precio_actual_ref: float | None = None
    # El Stop anterior estaba mal escrito: el +1R se mide desde el nuevo.
    corrige_sl_inicial: bool = False
    # 💸 La comisión de entrada que aún no se ha cobrado (USD; 0, ninguna): se resta del resultado al cerrar.
    comision: float | None = Field(default=None, ge=0, le=1e7)
    # Al cambiar la cantidad, las acciones que había en pantalla.
    tenia: float | None = Field(default=None, ge=0)
    # ⚖️ Corregido: cambia el capital que retiene, también en las partes ya vendidas.
    apalancamiento: float | None = Field(default=None, ge=1.0, le=1000.0)
    # Fecha y hora de entrada corregidas (hora de Nueva York, «AAAA-MM-DDTHH:MM»).
    entrada_ts: str | None = Field(default=None, max_length=40)


class BreakevenRequest(BaseModel):
    ts_referencia: str | None = None


class TrailingSlRequest(BaseModel):
    nuevo_sl: float
    precio_actual_ref: float | None = None
    ts_referencia: str | None = None


class CerrarEodRequest(BaseModel):
    motivo_cierre: str = "Cierre EOD"
    nota: str | None = None
    solo_ficticias: bool | None = None
    confirmar: bool = False
    # 💸 Lo que cobra el bróker por cada venta (USD): se resta de cada una.
    comision_cierre: float | None = Field(default=None, ge=0, le=1e7)


class EliminarLoteRequest(BaseModel):
    ids: list[str] = Field(default_factory=list)
    confirmar: bool = False


class EliminarCerradasRequest(EliminarLoteRequest):
    # 💰 Restar de tu capital lo que ganaron o perdieron.
    restar_capital: bool = False


class EditarPosicionCerradaRequest(BaseModel):
    motivo_cierre: str | None = None
    nota: str | None = None
    precio_entrada: float | None = None
    precio_salida: float | None = None
    capital_cierre: float | None = None
    # 📅 Fecha y hora de salida (ISO, hora de NY).
    salida_ts: str | None = Field(default=None, max_length=40)
    # 💸 Comisiones de apertura (la parte que le tocó) y de cierre (USD; 0, ninguna).
    comision: float | None = Field(default=None, ge=0, le=1e7)
    comision_cierre: float | None = Field(default=None, ge=0, le=1e7)
    # ⚖️ Corregido: cambia lo que retuvo («Monto $»), en todas las partes de esa posición. El resultado es el mismo.
    apalancamiento: float | None = Field(default=None, ge=1.0, le=1000.0)


class RellenarCapitalRequest(BaseModel):
    incluye_ultimo: bool


# ---------------------------------------------------------------------------
# Auxiliares internos
# ---------------------------------------------------------------------------


_MAX_ACCIONES = 10_000_000
_MAX_NOTA = 2000


def _cant(cantidad, ticker: str) -> str:
    """«12 acc», «0.10 lotes» o «0.0571 BTC»."""
    return _fmt_qty(cantidad, ticker) if pares.clase(ticker) else f"{_fmt_qty(cantidad)} acc"


def _exigir_valores_razonables(cantidad: float | None = None, nota: str | None = None, ticker: str = "") -> None:
    if pares.clase(ticker) == pares.CRIPTO:
        cantidad = None  # Hay criptos de las que se tienen miles de millones.
    if cantidad is not None and not float(cantidad) <= _MAX_ACCIONES:
        raise HTTPException(status_code=422, detail=f"La cantidad de acciones no puede pasar de {_MAX_ACCIONES:,}.")
    if cantidad and pares.clase(ticker) == pares.DIVISA and float(cantidad) < pares.MICRO - 1e-6:
        raise HTTPException(status_code=422, detail="Lo mínimo en divisas son 0.01 lotes (1.000 unidades).")
    if nota is not None and len(nota) > _MAX_NOTA:
        raise HTTPException(status_code=422, detail=f"La nota es demasiado larga (máx. {_MAX_NOTA} caracteres).")


def _exigir_misma_cantidad(pos: dict, tenia: float | None, que: str) -> None:
    """409 si la posición ya no tiene las acciones que se veían en pantalla (doble clic u otra pestaña)."""
    if tenia is not None and abs(float(pos["cantidad"]) - tenia) > pares.tolerancia_cantidad(pos["ticker"]):
        raise HTTPException(
            status_code=409,
            detail=f"Tu posición de {pos['ticker']} ha cambiado: ahora tienes {_cant(pos['cantidad'], pos['ticker'])}. {que}",
        )


def _error_precio_salida(pos: dict, precio: float, salida_ts, *, descargar: bool = False, operacion: str = "salida") -> str:
    """Motivo si el precio de salida (o de entrada, según `operacion`) no puede ser real (más de un 50 % lejos del mercado ese día), o "".

    Con `descargar`, si el activo no está entre los publicados (fuera del Radar y sin posición), se pide a Yahoo."""
    try:
        from api.lectura_segura import leer_paquete_datos_vivo_seguro
        from api.rutas.radar import _unir_marcos

        _, paq = leer_paquete_datos_vivo_seguro()
        datos = _unir_marcos(paq.get("tickers"), paq.get("intra") or {}, paq.get("diario") or {}) if isinstance(paq, dict) else {}
        tk = str(pos.get("ticker", "")).upper()
        # Cerrar no debe esperar a una descarga: solo con las velas publicadas.
        ref = MarketDataService.obtener_referencia_precio_fecha(
            tk,
            salida_ts or PositionManager.ahora_ny(),
            datos_mtf_raw=datos,
            verificar_yf_fn=lambda _t: descargar,
        )
        if not isinstance(ref, dict) or not ref.get("precio_ref"):
            return ""
        errores, _ = PositionManager.validar_coherencia_precio_mercado(
            precio_entrada=precio,
            precio_ref=float(ref["precio_ref"]),
            low_dia=ref.get("low"),
            high_dia=ref.get("high"),
            ticker=tk,
            fecha_txt=str(ref.get("fecha", "") or ""),
            operacion=operacion,
        )
        return errores[0] if errores else ""
    except Exception:
        return ""


def _corregir_entrada_de_ventas(raiz: str, previo: float, nuevo: float) -> tuple[list[dict], float | None]:
    """Corrige la entrada de las ventas ya hechas de esa posición que se calcularon con el precio `previo`, y pasa la
    diferencia al capital. Devuelve cómo quedan y el capital, si cambió. Bajo `PositionManager.bloqueo_posiciones()`."""
    corregidas, capital = [], None
    for v in PositionManager.cargar_posiciones():
        suya = raiz in (v["id"], v.get("posicion_origen_id")) and str(v.get("estado", "")).upper() == "CERRADA"
        if not suya or abs(float(v.get("precio_entrada") or 0.0) - previo) > pares.tolerancia(previo, v["ticker"]):
            continue
        # De una en una: el capital de cada cierre parte del que dejó el anterior.
        corregidas.append(PositionManager.actualizar_posicion_cerrada(v["id"], precio_entrada=nuevo))
        tras = capital_cuenta.al_corregir_resultado(v["id"], v.get("pnl_usd_realizado"))
        capital = capital if tras is None else tras

    def _recordada(m: dict) -> bool:
        # 🧠 Las ventas que se borraron del Diario siguen contando para su portafolio: también se corrigen (el capital de la
        # cuenta no, porque ya no están en él).
        if raiz not in (m["id"], m.get("posicion_origen_id")) or abs(float(m.get("precio_entrada") or 0.0) - previo) > pares.tolerancia(previo, m["ticker"]):
            return False
        PositionManager.corregir_precios_cerrada(m, precio_entrada=nuevo)
        return True

    try:
        capturas_portafolio.cambiar_memoria(_recordada)
    except (sqlite3.Error, OSError):
        pass  # Las del Diario ya están corregidas; las recordadas siguen con el precio de antes.
    return corregidas, capital


def _txt_ventas_corregidas(corregidas: list[dict], capital: float | None, antes: list[dict], pos_id: str) -> str:
    """Lo que pasó con las ventas ya hechas de una posición al corregir su entrada."""
    txt = ""
    if corregidas:
        n, usd = sum(v["cantidad"] for v in corregidas), sum(v.get("pnl_usd_realizado") or 0.0 for v in corregidas)
        txt = f" También en lo que ya vendiste ({_cant(n, corregidas[0]['ticker'])}): {'perdiste' if usd < 0 else 'ganaste'} ${abs(usd):,.2f}."
        if capital is not None:
            txt += f" 💰 Tu capital: ${capital:,.2f}."
    otras = sum(1 for p in antes if p.get("posicion_origen_id") == pos_id) - len(corregidas)
    if otras > 0:
        # Se vendieron a otro precio medio: no se sabe si el error ya estaba entonces.
        txt += f" {'Una venta' if otras == 1 else f'{otras} ventas'} de antes de añadir acciones se {'queda' if otras == 1 else 'quedan'} como estaba{'' if otras == 1 else 'n'}: si también está mal, corrige su entrada en el Diario."
    return txt


def _detalle_cerrada(p: dict, etiquetas: dict[str, str]) -> dict:
    """Lo que necesita «🛠️ Editar o limpiar operaciones cerradas» de una operación del Diario."""
    return {
        "id": p["id"],
        "ticker": str(p.get("ticker", "")).upper(),
        "direccion": str(p.get("direccion", "LONG")).upper(),
        "ficticia": bool(p.get("ficticia", False)),
        "motivo_cierre": str(p.get("motivo_cierre", "Manual") or "Manual"),
        "nota": str(p.get("nota", "") or ""),
        "salida_ts": str(p.get("salida_ts", "") or ""),
        "entrada_ts": str(p.get("entrada_ts", "") or ""),
        "pnl_usd_realizado": p.get("pnl_usd_realizado"),
        "precio_entrada": p.get("precio_entrada"),
        "precio_salida": p.get("precio_salida"),
        "capital_cierre": (p.get("capital_cierre") or {}).get("antes"),
        # 💸 Comisiones de apertura (la parte que le tocó) y de cierre que se restaron.
        "comision": float(p.get("comision") or 0.0),
        "comision_cierre": float(p.get("comision_cierre") or 0.0),
        "apalancamiento": pares.apalancamiento_de(p["ticker"], p.get("apalancamiento")),
        "portafolio_id": p.get("portafolio_id") or None,
        "etiqueta_selector": etiquetas.get(p["id"], p["ticker"]),
    }


def _metrica(titulo: str, valor: str, delta: str | None = None, delta_mala: bool = False) -> dict:
    return {"titulo": titulo, "valor": valor, "delta": delta, "delta_mala": bool(delta_mala)}


def _riesgo_desde_params(params: dict) -> dict:
    """Normaliza parámetros de riesgo/capital desde `params` sin depender de Streamlit."""
    capital = float(params.get("capital", 25000.0) or 25000.0)
    r_raw = params.get("riesgo_pct")
    if r_raw is None:
        r_ui = params.get("riesgo_pct_ui")
        r_dec = (float(r_ui) / 100.0) if r_ui is not None else 0.005
    else:
        r_f = float(r_raw)
        if "riesgo_pct_ui" in params:
            r_dec = r_f
        else:
            r_dec = r_f / 100.0 if r_f > 0.15 else r_f
    exp_pct = float(params.get("exposicion_max_pct", 50.0) or 50.0)
    permitir_frac = bool(params.get("permitir_fraccionadas", False))
    gestion = bool(params.get("gestion_riesgo_activa", True))
    return {
        "capital": capital,
        "riesgo_pct": max(0.0, r_dec),
        "exposicion_max_pct": exp_pct,
        "permitir_fraccionadas": permitir_frac,
        "gestion_riesgo_activa": gestion,
        # ⚖️ Ya no es un ajuste: cada operación lleva el suyo, y en divisas se propone este.
        "apalancamiento_divisas": pares.APALANCAMIENTO,
    }


def _cargar_params_y_foto() -> tuple[dict, dict]:
    foto = leer_con_reintento(motor_estado.leer_foto_config, por_defecto=None)
    foto = foto if isinstance(foto, dict) else {}
    params = dict(foto.get("params") or {})
    if not params:
        cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto=None)
        if not isinstance(cfg, dict) or not cfg:
            cfg = config_schema._valores_por_defecto()
        params = dict(cfg)
        if "riesgo_pct" in params:
            r_ui = float(params["riesgo_pct"])
            params["riesgo_pct_ui"] = r_ui
            params["riesgo_pct"] = r_ui / 100.0
    return params, foto


def _evaluar_contexto(
    todas: list[dict], params: dict, foto: dict, *, evaluar_abiertas: bool = True
) -> tuple[list[dict], dict, dict, pd.DataFrame | None, bool, bool, str | None]:
    """Evalúa abiertas con el mismo aislamiento Real vs Ficticias en Replay que Streamlit.

    Devuelve (evaluaciones, datos_mtf_raw, datos_mtf_replay, cuadro_est, en_replay, replay_fict, replay_ts_iso).
    """
    from api.lectura_segura import leer_paquete_datos_vivo_seguro
    from api.rutas.radar import (
        _params_de_marco,
        _silenciar_avisos_streamlit,
        _tableros_de_marco,
        _unir_marcos,
        asesor_de_marco,
    )

    _silenciar_avisos_streamlit()
    meta, paquete = leer_paquete_datos_vivo_seguro()
    datos_mtf_raw: dict = {}
    if isinstance(meta, dict) and isinstance(paquete, dict):
        datos_mtf_raw = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
    marco = str(params.get("marco", "5m") or "5m")
    en_replay = False
    replay_fict = False
    replay_ts_iso: str | None = None
    datos_mtf_rep = datos_mtf_raw
    if datos_mtf_raw:
        from api.rutas.replay import aplicar_replay_a_datos

        datos_mtf_rep, en_replay, replay_ts_iso, replay_fict = aplicar_replay_a_datos(datos_mtf_raw, marco)
    replay_fict = bool(en_replay and replay_fict)
    tickers = [str(t).strip().upper() for t in (params.get("tickers") or []) if str(t).strip()]
    advisor = cuadro_est = None
    motor_por = None
    motor_por_fict = None
    abiertas_todas = [p for p in todas if str(p.get("estado", "")).upper() == "ABIERTA"]
    hay_abiertas = bool(abiertas_todas)
    if datos_mtf_rep:
        params_eval = {
            **params,
            "modo_replay": en_replay,
            "replay_ts_iso": replay_ts_iso or "",
            "replay_operaciones_ficticias": replay_fict,
        }
        sel = _params_de_marco(params_eval, foto, marco)
        if sel is not None:
            try:
                advisor, _, cuadro_est, _ = _tableros_de_marco(paquete, foto, sel[0], sel[1], datos_mtf_rep, marco)
                if evaluar_abiertas and hay_abiertas and advisor is not None:
                    if en_replay:
                        fict_ab = [p for p in abiertas_todas if bool(p.get("ficticia", False))]
                        if fict_ab:
                            motor_por_fict = MarketDataService.evaluar_motor_para_posiciones(
                                advisor=advisor,
                                posiciones=fict_ab,
                                datos_mtf_raw=datos_mtf_rep,
                                cuadro_est_activo=cuadro_est,
                                marco_activo=marco,
                                asesor_de_marco=asesor_de_marco(params_eval, foto, datos_mtf_rep),
                            )
                    else:
                        motor_por = MarketDataService.evaluar_motor_para_posiciones(
                            advisor=advisor,
                            posiciones=todas,
                            datos_mtf_raw=datos_mtf_raw,
                            cuadro_est_activo=cuadro_est,
                            marco_activo=marco,
                            asesor_de_marco=asesor_de_marco(params_eval, foto, datos_mtf_raw),
                        )
            except Exception:
                motor_por = None
                motor_por_fict = None
    kwargs_eval: dict[str, Any] = {
        "cuadro_est": (None if en_replay else cuadro_est),
        "motor_por_tk_marco": motor_por,
        "marco_cuadro": marco,
        "tickers_radar": tickers,
    }
    if en_replay:
        kwargs_eval["datos_mtf_ficticias"] = datos_mtf_rep
        kwargs_eval["cuadro_est_ficticias"] = cuadro_est
        kwargs_eval["motor_por_tk_marco_ficticias"] = motor_por_fict
    # ⚡ Las reales, con el precio de ahora: la vela de 5m en curso detrás de las publicadas (como 4️⃣ Gráfico).
    datos_eval = datos_mtf_raw
    if evaluar_abiertas and hay_abiertas and not en_replay and datos_mtf_raw:
        reales = {p["ticker"] for p in abiertas_todas if not p.get("ficticia")}
        datos_eval = precio_en_vivo.con_ultima_vela(datos_mtf_raw, reales, bool(params.get("horario_extendido", False)))
    evs = (
        PositionManager.evaluar_posiciones_abiertas(todas, datos_eval, **kwargs_eval)
        if (evaluar_abiertas and hay_abiertas)
        else []
    )
    return evs, datos_mtf_raw, datos_mtf_rep, cuadro_est, en_replay, replay_fict, replay_ts_iso


@router.get("/posiciones/en-vivo")
def posiciones_en_vivo() -> dict:
    """⚡ Precio, ganancia y R de las abiertas reales con la vela de 5m en curso, para ponerlos al día cada pocos segundos
    sin recalcular toda la pestaña. Vacío en ⏪ Replay o sin datos."""
    from api.lectura_segura import leer_paquete_datos_vivo_seguro
    from api.rutas.portafolio_seguimiento import _en_replay
    from api.rutas.radar import _unir_marcos

    if _en_replay():
        return {"filas": {}}
    params, _ = _cargar_params_y_foto()
    abiertas = [p for p in PositionManager.cargar_posiciones() if p.get("estado") == "ABIERTA" and not p.get("ficticia")]
    _, paquete = leer_paquete_datos_vivo_seguro()
    if not abiertas or not isinstance(paquete, dict):
        return {"filas": {}}
    datos = _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
    datos = precio_en_vivo.con_ultima_vela(datos, {p["ticker"] for p in abiertas}, bool(params.get("horario_extendido", False)))
    filas = {}
    for ev in PositionManager.evaluar_posiciones_abiertas(abiertas, datos):
        f = fila_abierta(ev)
        cols = ("Actual", "PnL $", "PnL %", "R", "MFE / MAE")
        filas[str(ev["id"])] = {
            "fila": sanear_respuesta({c: f[c] for c in cols}),
            "estilos": {c: e for c in ("PnL $", "PnL %", "R") if (e := _estilo_pnl_col(f[c]))},
        }
    return {"filas": filas}


def _rango_diario(periodo: str, desde: str | None, hasta: str | None, hoy):
    from datetime import date

    dias = {"Hoy": 0, "Últimos 2 días": 1, "Últimos 7 días": 6, "Últimos 30 días": 29}
    if periodo in dias:
        return hoy - timedelta(days=dias[periodo]), hoy, False
    if periodo == "Rango personalizado":
        try:
            d = min(date.fromisoformat(str(desde)), hoy) if desde else None
            h = min(date.fromisoformat(str(hasta)), hoy) if hasta else None
        except ValueError:
            raise HTTPException(status_code=422, detail="Fechas no válidas (formato AAAA-MM-DD).")
        if d and h and d > h:
            return h, d, True
        return d, h, False
    return None, None, False


def _fecha_hora_default_manual(params: dict) -> tuple[str, str, str]:
    ahora_ny = PositionManager.ahora_ny()
    horario_ext = bool(params.get("horario_extendido", False))
    ultimo_habil = PositionManager.ultimo_dia_habil_ny(ahora_ny.date())
    inicio_ses = dt_time(4, 0) if horario_ext else dt_time(9, 30)
    fin_reg = sesion_bolsa.hora_cierre(ultimo_habil)
    fin_ses = sesion_bolsa.hora_cierre_extendido(ultimo_habil) if horario_ext else fin_reg
    if PositionManager.es_fin_de_semana_ny(ahora_ny) or sesion_bolsa.festivo(ahora_ny):
        fecha_def = ultimo_habil
        hora_def = sesion_bolsa.restar_minutos(sesion_bolsa.hora_cierre(fecha_def), 5)
    elif ahora_ny.time() < inicio_ses:
        fecha_def = PositionManager.ultimo_dia_habil_ny(ahora_ny.date() - timedelta(days=1))
        hora_def = sesion_bolsa.restar_minutos(sesion_bolsa.hora_cierre(fecha_def), 5)
    elif ahora_ny.time() > fin_ses:
        fecha_def = ultimo_habil
        hora_def = sesion_bolsa.restar_minutos(fin_ses, 5)
    else:
        fecha_def = ultimo_habil
        hora_def = dt_time(ahora_ny.hour, ahora_ny.minute)
    return ultimo_habil.isoformat(), fecha_def.isoformat(), hora_def.strftime("%H:%M")


def _detalle_abierta(ev: dict, etiqueta: str, datos_mtf: dict, marco_activo: str, params: dict) -> dict:
    p_ent = float(ev["precio_entrada"])
    p_act = ev.get("precio_actual")
    dir_e = str(ev.get("direccion", "LONG")).upper()
    marco_pos = str(ev.get("marco", marco_activo) or marco_activo)
    en_ganancia_be = p_act is not None and (
        (float(p_act) > p_ent) if dir_e == "LONG" else (float(p_act) < p_ent)
    )
    tp_act = ev.get("tp")
    tp_valido_be = tp_act is None or (
        (float(tp_act) > p_ent) if dir_e == "LONG" else (float(tp_act) < p_ent)
    )
    sl_act = ev.get("sl")
    tol = pares.tolerancia(p_ent, ev.get("ticker"))
    sl_ya_en_ganancia = bool(
        sl_act is not None
        and float(sl_act) > 0.0
        and ((float(sl_act) > p_ent + tol) if dir_e == "LONG" else (float(sl_act) < p_ent - tol))
    )
    puede_be = (
        not bool(ev.get("en_breakeven"))
        and not sl_ya_en_ganancia
        and en_ganancia_be
        and tp_valido_be
    )
    help_be = (
        "Mueve el Stop Loss exactamente al precio de entrada (riesgo abierto $0, conservando el R original)."
        if puede_be
        else (
            "Tu SL actual ya protege ganancia por encima del breakeven."
            if sl_ya_en_ganancia
            else (
                "Esta posición ya está en Breakeven."
                if bool(ev.get("en_breakeven"))
                else "Disponible solo cuando la posición está en ganancia (precio actual a favor de la entrada) y con TP válido."
            )
        )
    )
    tk = str(ev.get("ticker", "")).strip().upper()
    datos_tk = datos_mtf.get(tk, {}) if isinstance(datos_mtf, dict) else {}
    marco_trail = marco_pos
    df_trail = datos_tk.get(marco_trail) if isinstance(datos_tk, dict) else None
    if (not isinstance(df_trail, pd.DataFrame) or df_trail.empty) and isinstance(datos_tk, dict):
        df_alt = datos_tk.get(marco_activo)
        if isinstance(df_alt, pd.DataFrame) and not df_alt.empty:
            df_trail = df_alt
            marco_trail = marco_activo
    niveles_trail = PositionManager.calcular_niveles_trailing_sl(
        ev, df_marco=saltos.velas(df_trail, saltos.activo(params, marco_trail)), precio_actual=p_act
    )
    return {
        "id": ev["id"],
        "ticker": tk,
        "direccion": dir_e,
        "ficticia": bool(ev.get("ficticia", False)),
        "marco": marco_pos,
        "setup": str(ev.get("setup", "-") or "-"),
        "precio_entrada": p_ent,
        "precio_actual": p_act,
        "sl": sl_act,
        "tp": tp_act,
        "cantidad": float(ev.get("cantidad") or 0.0),
        "nota": str(ev.get("nota", "") or ""),
        "en_breakeven": bool(ev.get("en_breakeven", False)),
        "entrada_ts": str(ev.get("entrada_ts", "") or ""),
        "ultima_vela_ts": str(ev.get("ultima_vela_ts", "") or ""),
        "sl_tocado_ts": str(ev.get("sl_tocado_ts", "") or ""),
        "tp_tocado_ts": str(ev.get("tp_tocado_ts", "") or ""),
        "pnl_usd": ev.get("pnl_usd"),
        "r_actual": ev.get("r_actual"),
        "inversion_usd": ev.get("inversion_usd"),
        "cambio_usd": pares.cambio(ev.get("ticker"), ev.get("precio_actual") or ev.get("precio_entrada")),
        "riesgo_abierto_usd": ev.get("riesgo_abierto_usd"),
        "veredicto_motor": str(ev.get("veredicto_motor", "-") or "-"),
        "confluencia_motor": ev.get("confluencia_motor"),
        "impulso_motor": str(ev.get("impulso_motor", "-") or "-"),
        "impulso_pct_motor": ev.get("impulso_pct_motor"),
        "condicion_activa": bool(ev.get("condicion_activa", False)),
        "condicion_marco": str(ev.get("condicion_marco") or marco_pos),
        "condicion_resumen": str(ev.get("condicion_resumen", "-") or "-"),
        "condicion_cumplida": bool(ev.get("condicion_cumplida", False)),
        "condiciones_cierre": normalizar_condiciones_cierre(ev.get("condiciones_cierre")),
        "etiqueta_selector": etiqueta,
        "en_ganancia": en_ganancia_be,
        "puede_be": puede_be,
        "help_be": help_be,
        "marco_trailing": marco_trail,
        "niveles_trailing": niveles_trail,
    }


def _tickers_radar_ordenados(cuadro_est: pd.DataFrame | None) -> list[dict[str, str]]:
    if not isinstance(cuadro_est, pd.DataFrame) or cuadro_est.empty or "Ticker" not in cuadro_est.columns:
        return []
    df_ord = cuadro_est.copy()
    df_ord["_prio"] = df_ord["Veredicto"].apply(lambda v: 0 if es_veredicto_accionable(v) else 1)
    df_ord = df_ord.sort_values(["_prio", "Ticker"])
    salida: list[dict[str, str]] = []
    vistos: set[str] = set()
    for _, f in df_ord.iterrows():
        tk = str(f.get("Ticker", "")).strip().upper()
        if not tk or tk in vistos:
            continue
        vistos.add(tk)
        salida.append({"ticker": tk, "veredicto": str(f.get("Veredicto", "NEUTRAL") or "NEUTRAL").strip()})
    return salida


# ---------------------------------------------------------------------------
# Endpoints de lectura
# ---------------------------------------------------------------------------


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


def _sectores_de(cerradas: list[dict]) -> dict[str, str]:
    """🏷️ Sector de cada activo del Diario («Sin sector» si no se conoce); los que falten se piden en segundo plano."""
    from nucleo import riesgo_correlacionado as rc

    tks = sorted({str(p.get("ticker", "")).strip().upper() for p in cerradas} - {""})
    rc.pedir_sectores_en_fondo(tks)
    return rc.sectores_conocidos(tks)


def _solo_sectores(cerradas: list[dict], sectores: list[str], mapa: dict[str, str]) -> list[dict]:
    elegidos = {s.strip() for s in sectores if s.strip()}
    if not elegidos:
        return cerradas
    return [p for p in cerradas if mapa.get(str(p.get("ticker", "")).strip().upper()) in elegidos]


SIN_PORTAFOLIO = "ninguno"


def _opciones_portafolio(cerradas: list[dict], portafolios: dict[str, str]) -> list[dict[str, str]]:
    """💾 Portafolios guardados con alguna operación cerrada, y «Sin portafolio» si hay de las dos clases."""
    con = {p.get("portafolio_id") for p in cerradas}
    ops = [{"value": i, "label": nombre} for i, nombre in portafolios.items() if i in con]
    if ops and any(p.get("portafolio_id") not in portafolios for p in cerradas):
        ops.insert(0, {"value": SIN_PORTAFOLIO, "label": "Sin portafolio"})
    return ops


def _solo_portafolio(cerradas: list[dict], elegido: str, opciones: list[dict[str, str]], portafolios: dict[str, str]) -> list[dict]:
    """Las del portafolio elegido (ninguna, si es uno guardado sin operaciones); uno que ya no está (se borró) no filtra."""
    if elegido not in {o["value"] for o in opciones} and elegido not in portafolios:
        return cerradas
    if elegido == SIN_PORTAFOLIO:
        return [p for p in cerradas if p.get("portafolio_id") not in portafolios]
    return [p for p in cerradas if p.get("portafolio_id") == elegido]


def _portafolios_cerrados(guardados: list[dict], cerradas: list[dict]) -> list[dict]:
    """🏁 El histórico de portafolios: todos los cerrados, los últimos en terminar primero; los filtros del Diario son de las
    operaciones y no los tocan. El % y el SPY los da `como-va`, que puede necesitar cierres más antiguos: aquí no se
    esperan."""
    from nucleo import rentabilidad_portafolio, seguimiento_portafolio as sp

    filas = []
    for c in guardados:
        if not c.get("cerrado"):
            continue
        suyas = sp.posiciones_de(c["id"], cerradas)
        entradas = [t for p in suyas if (t := rentabilidad_portafolio.momento(p.get("entrada_ts"))) is not None]
        fin, inicio = sp.fin_de(c, suyas), min(entradas).date() if entradas else None
        r = PositionManager.resumir_portafolio([], suyas)
        filas.append({
            "id": c["id"],
            "nombre": c.get("nombre") or capturas_portafolio.nombre_defecto(c),
            "cerrado": c["cerrado"],
            "desde": inicio.isoformat() if inicio else None,
            "hasta": fin.isoformat(),
            "dias": max(0, (fin - inicio).days) if inicio else None,
            "capital": capturas_portafolio.capital_de(c),
            "ganancia": round(sp.ganado(c["id"], suyas), 2) if suyas else None,
            "operaciones": int(r.get("n_cerradas", 0)),
            "ganadoras": int(r.get("n_ganadoras", 0)),
            "perdedoras": int(r.get("n_perdedoras", 0)),
        })  # fmt: skip
    return sorted(filas, key=lambda f: f["hasta"], reverse=True)


@router.get("/posiciones/vista")
def vista_posiciones(
    periodo: str = Query(default="Todo el historial"),
    desde: str | None = Query(default=None),
    hasta: str | None = Query(default=None),
    tickers: list[str] = Query(default=[]),
    motivos: list[str] = Query(default=[]),
    sectores: list[str] = Query(default=[]),
    portafolio: str = Query(default="", max_length=64, description="Id de un portafolio guardado, «ninguno» o vacío (todas)."),
    memoria: bool = Query(default=False, description="🏁 Vista de portafolios: también sus operaciones cerradas que se borraron del Diario."),
    tipo: str = Query(default="Todas"),
    usar_favoritos: bool = Query(default=False),
) -> dict:
    """Alertas de salida, KPIs, posiciones abiertas, datos de gestión/alta y Diario de cerradas."""
    if periodo not in PERIODOS_DIARIO:
        raise HTTPException(status_code=422, detail=f"Periodo no válido. Opciones: {', '.join(PERIODOS_DIARIO)}.")
    if tipo not in TIPOS_DIARIO:
        raise HTTPException(status_code=422, detail=f"Tipo no válido. Opciones: {', '.join(TIPOS_DIARIO)}.")

    params, foto = _cargar_params_y_foto()
    sl_cfg = _riesgo_desde_params(params)
    capital = sl_cfg["capital"]
    riesgo_pct = sl_cfg["riesgo_pct"]
    exposicion_max_pct = sl_cfg["exposicion_max_pct"]
    permitir_fraccionadas = sl_cfg["permitir_fraccionadas"]
    gestion = sl_cfg["gestion_riesgo_activa"]
    desac_activa = bool(params.get("deteccion_desaceleracion_activa", True))
    marco = str(params.get("marco", "5m") or "5m")

    todas = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or []
    todas = capturas_portafolio.sin_huerfanas([p for p in todas if isinstance(p, dict)])
    cerradas = [p for p in todas if str(p.get("estado", "")).upper() == "CERRADA"]
    evs, datos_mtf_raw, datos_mtf_rep, cuadro_est, en_replay, replay_fict, replay_ts_iso = _evaluar_contexto(
        todas, params, foto
    )
    resumen = PositionManager.resumir_portafolio(evs, cerradas, capital_cuenta=capital)
    # Veredicto de ahora en el marco de la posición (si su condición de cierre no mira otro marco).
    for ev in evs:
        if str(ev.get("condicion_marco") or "") == str(ev.get("marco") or "5m"):
            ev["senal_marco"] = ev.get("veredicto_motor")
        if en_replay and ev.get("ficticia", False):
            ev["ahora_replay"] = replay_ts_iso
        ev["pausa_evento"] = eventos_macro.pausa_partes(
            {**params, "modo_replay": bool(ev.get("ahora_replay")), "replay_ts_iso": replay_ts_iso}, ev.get("ticker")
        )

    # 1) Alertas (en Replay sin Backtesting se ocultan; con Backtesting solo se muestran ficticias)
    if en_replay and not replay_fict:
        criticas: list[dict] = []
    elif en_replay and replay_fict:
        criticas = [ev for ev in evs if bool(ev.get("ficticia", False)) and ev.get("evento_critico") in EVENTOS_ALERTA]
    else:
        criticas = [ev for ev in evs if ev.get("evento_critico") in EVENTOS_ALERTA]
    alertas = []
    for ev in criticas:
        al = detalle_alerta_salida(ev, marco)
        if en_replay and bool(ev.get("ficticia", False)) and replay_ts_iso and al.get("nivel_ignorar") == "CONDICION":
            al["salida_ts_sugerido"] = replay_ts_iso
        alertas.append(al)
    # Salida escalonada: al llegar a +1R, qué parte vender y subir el Stop a breakeven (mismo filtro de Replay).
    avisos_salida: list[dict] = []
    if not (en_replay and not replay_fict):
        from nucleo import salida_escalonada

        for ev in evs:
            if en_replay and not bool(ev.get("ficticia", False)):
                continue
            fracc_ev = permitir_fraccionadas or not float(ev.get("cantidad") or 0).is_integer()
            parc = salida_escalonada.parciales_de(todas, ev)
            if not ev.get("listo_breakeven"):
                # 🛡️ Segunda venta de una salida en 3 partes (+2R con objetivo +3R; más lejos si el objetivo lo está): vender otra parte y Stop a +1R.
                a2 = salida_escalonada.aviso_2r(ev, ev, fraccionadas=fracc_ev, parciales=parc)
                if a2:
                    avisos_salida.append(
                        {
                            "id": str(ev.get("id", "")),
                            "ticker": str(ev.get("ticker", "")).upper(),
                            "direccion": str(ev.get("direccion", "LONG")).upper(),
                            "ficticia": bool(ev.get("ficticia", False)),
                            "texto": a2["texto"],
                            "r_actual": ev.get("r_actual"),
                            "precio_actual": ev.get("precio_actual"),
                            "precio_entrada": ev.get("precio_entrada"),
                            "cantidad": ev.get("cantidad"),
                            "acciones_vender": a2["acciones_vender"],
                            "partes": 3,
                            "nivel": "2R",
                            "r_aviso": a2["r"],
                            "nuevo_sl": a2["nuevo_sl"],
                            "ultima_vela_ts": str(ev.get("ultima_vela_ts") or ""),
                        }
                    )
                continue
            a1 = salida_escalonada.aviso_1r(ev, fraccionadas=fracc_ev, parciales=parc)
            if not a1:
                continue
            avisos_salida.append(
                {
                    "id": str(ev.get("id", "")),
                    "ticker": str(ev.get("ticker", "")).upper(),
                    "direccion": str(ev.get("direccion", "LONG")).upper(),
                    "ficticia": bool(ev.get("ficticia", False)),
                    "texto": a1["texto"],
                    "r_actual": ev.get("r_actual"),
                    "precio_actual": ev.get("precio_actual"),
                    "precio_entrada": ev.get("precio_entrada"),
                    "cantidad": ev.get("cantidad"),
                    "acciones_vender": a1["acciones_vender"],
                    "partes": a1["partes"],
                    "nivel": "1R",
                    "ultima_vela_ts": str(ev.get("ultima_vela_ts") or ""),
                }
            )

    # 🪜 Entrada escalonada: partes del plan que ya tocan («✅ Entré» / «✕ No entraré»).
    avisos_parte: list[dict] = []
    if not (en_replay and not replay_fict):
        from nucleo import partes_entrada

        ev_por_id = {str(ev.get("id", "")): ev for ev in evs}
        for pos in todas:
            if str(pos.get("estado", "")).upper() != "ABIERTA" or not isinstance(pos.get("plan_entrada"), dict):
                continue
            fict = bool(pos.get("ficticia", False))
            if en_replay and not fict:
                continue
            datos_p = datos_mtf_rep if (en_replay and fict) else datos_mtf_raw
            tk_p = str(pos.get("ticker", "")).upper()
            df_p = ((datos_p or {}).get(tk_p) or {}).get(str(pos.get("marco") or "5m"))
            est = partes_entrada.estado_partes(
                pos, df_p, ev_por_id.get(str(pos.get("id", ""))), ((datos_p or {}).get(tk_p) or {}).get("5m")
            )
            sig = (est or {}).get("siguiente")
            # La parte «ahora» a medias no espera ningún precio: se completa desde «Gestionar», sin aviso.
            if not sig or sig.get("tipo") == "ahora":
                continue
            precio_sig = partes_entrada.precio_sugerido(sig, df_p, tk_p)
            # Solo las acciones que caben en tu riesgo máximo con el Stop de la posición (si no, se rechazaría).
            ev_p = ev_por_id.get(str(pos.get("id", ""))) or {}
            sig = partes_entrada.con_riesgo(
                pos, sig, precio_sig or ev_p.get("precio_actual"),
                float(sl_cfg["capital"]) * float(sl_cfg["riesgo_pct"]) if gestion else 0.0, permitir_fraccionadas,
            )  # fmt: skip
            fracc_p = permitir_fraccionadas or not float(sig.get("acciones") or 0).is_integer()
            avisos_parte.append(
                {
                    "id": str(pos.get("id", "")),
                    "ticker": tk_p,
                    "direccion": str(pos.get("direccion", "LONG")).upper(),
                    "ficticia": fict,
                    "parte": int(sig.get("parte") or 0),
                    "partes": int(est.get("partes") or 0),
                    "acciones": float(sig.get("acciones") or 0),
                    "tenia": pos.get("cantidad"),
                    "sl": pos.get("sl"),
                    "precio": precio_sig,
                    "texto": partes_entrada.texto_parte_lista(tk_p, sig, fraccionadas=fracc_p, sl=pos.get("sl")),
                }
            )

    titulo_alertas = None
    if criticas:
        titulo_alertas = (
            "🚨 Alertas de salida detectadas (SL / TP / Condiciones del motor)"
            if any(ev.get("evento_critico") == "CONDICION_CIERRE" for ev in criticas)
            else "🚨 Toques de SL / TP detectados (barrido de velas post-entrada)"
        )

    # 2) KPIs (mismos textos que la interfaz)
    n_ab = int(resumen.get("n_abiertas", 0))
    n_fict = sum(1 for e in evs if bool(e.get("ficticia", False)))
    n_sltp = int(resumen.get("n_alertas_sl_tp", 0))
    n_cond = int(resumen.get("n_alertas_condicion", 0))
    n_tot = int(resumen.get("n_alertas_salida", n_sltp + n_cond))
    partes = []
    if n_tot > 0:
        if n_cond > 0 and n_sltp == 0:
            partes.append(f"⚡ {n_cond} alerta(s) condición")
        elif n_cond > 0:
            partes.append(f"⚠️ {n_tot} alerta(s) salida")
        else:
            partes.append(f"⚠️ {n_sltp} alerta(s) SL/TP")
    if n_fict > 0:
        partes.append(f"🧪 {n_fict} ficticia(s)")
    pnl_fl = float(resumen.get("pnl_flotante_usd", 0.0))
    riesgo = float(resumen.get("riesgo_abierto_usd", 0.0))
    riesgo_pct_ab = float(resumen.get("riesgo_abierto_pct", 0.0))
    inv = float(resumen.get("inversion_total_usd", 0.0))
    cap_disp = float(resumen.get("capital_disponible_usd", max(0.0, capital - inv)))
    deficit = float(resumen.get("deficit_capital_usd", 0.0))
    kpis = [
        _metrica("Posiciones Abiertas", f"{n_ab}", " · ".join(partes) or None, n_tot > 0),
        _metrica("PnL Flotante", _fmt_signed_usd(pnl_fl) if n_ab > 0 else "$0.00"),
        _metrica(
            "Riesgo Abierto Real",
            f"${riesgo:,.2f}",
            f"{riesgo_pct_ab:.2f}% cuenta" if (n_ab > 0 and gestion) else None,
            riesgo_pct_ab > 2.0,
        ),
        _metrica(
            "Capital Invertido",
            f"${inv:,.2f}",
            (f"Déficit: -${deficit:,.2f}" if deficit > 0.01 else f"Disponible: ${cap_disp:,.2f}") if gestion else None,
            deficit > 0.01 or (cap_disp <= 0.01 and n_ab > 0),
        ),
    ]

    # 📉 Si el SPY cae: solo en marcos largos y, como la comparación del Diario, fuera del Replay (usa los cierres de ahora).
    caida_mercado = _caida_mercado(evs, datos_mtf_raw) if marco in frente_al_mercado.MARCOS and not en_replay else None

    # 3) Tabla de abiertas + detalle para gestión
    def _estilos(fila: dict, cols_pnl) -> dict:
        est = {c: _estilo_pnl_col(fila[c]) for c in cols_pnl if c in fila}
        est["Tipo"] = _estilo_tipo_col(fila.get("Tipo"))
        if "Estado" in fila:
            est["Estado"] = _estilo_estado_col(fila.get("Estado"))
        return {k: v for k, v in est.items() if v}

    # 🪜🏁 Estado del plan de entrada y salida de cada abierta (el mismo de las tarjetas del modo básico).
    # Como las columnas «Entrada» y «Salida» del Radar, solo con 💼 Gestión de Riesgo activada.
    from api.rutas.portafolio_seguimiento import opciones_para_enlazar
    from api.rutas.radar import _posiciones_basico

    def _usa_replay(ev: dict) -> bool:
        return bool(en_replay and ev.get("ficticia", False))

    planes = {
        str(x["id"]): x
        for pool, datos_pool in (
            ([e for e in evs if not _usa_replay(e)], datos_mtf_raw),
            ([e for e in evs if _usa_replay(e)], datos_mtf_rep),
        )
        if pool and gestion
        for x in _posiciones_basico(todas, pool, datos_pool, {**params, "permitir_fraccionadas": permitir_fraccionadas})
    }

    mapa_etq_ab = etiquetas_selector_abiertas(evs)
    abiertas = []
    guardados = capturas_portafolio.listar()
    portafolios = {c["id"]: capturas_portafolio.etiqueta(c) for c in guardados}
    for ev in evs:
        plan_ev = planes.get(str(ev["id"]))
        f = fila_abierta(ev, texto_plan(plan_ev, ev["ticker"]) if gestion else None)
        f["Setup"] = setup_con_portafolio(ev, portafolios)
        datos_ev = datos_mtf_rep if (en_replay and bool(ev.get("ficticia", False))) else datos_mtf_raw
        abiertas.append(
            {
                "id": ev["id"],
                "fila": sanear_respuesta(f),
                "estilos": _estilos(f, ("PnL $", "PnL %", "R")),
                "detalle": {
                    **_detalle_abierta(ev, mapa_etq_ab.get(ev["id"], ev["ticker"]), datos_ev, marco, params),
                    "plan": plan_ev,
                    "portafolio_id": ev["portafolio_id"] if ev.get("portafolio_id") in portafolios else "",
                    # ⚖️ Con el que se abrió (las divisas, siempre; lo demás, solo si va apalancada).
                    "apalancamiento": float(ev.get("apalancamiento") or 1.0),
                    # 💸 La comisión de entrada que aún no se ha cobrado.
                    "comision": float(ev.get("comision") or 0.0),
                },
            }
        )

    ahora = PositionManager.ahora_ny()
    intradia = [ev for ev in evs if str(ev.get("marco", "5m") or "5m") in ("5m", "15m", "1h") and not ev.get("portafolio_id") and not pares.clase(ev.get("ticker"))]
    en_ventana_eod = bool(
        (not en_replay) and sesion_bolsa.cerca_del_cierre(ahora) and intradia
    )
    aviso_eod = None
    if en_ventana_eod:
        # El cierre masivo solo se ve con un marco intradía.
        como = (
            "Puedes cerrar todo de una vez con **Cierre masivo (Flat EOD)**: marca todas las filas de la tabla."
            if marco in ("5m", "15m", "1h")
            else "Para cerrarlas de una vez con **Cierre masivo (Flat EOD)**, pon el marco en 5m, 15m o 1h."
        )
        aviso_eod = (
            f"⏰ Cerca del cierre de mercado NY ({sesion_bolsa.hora_cierre(ahora).strftime('%H:%M')}): tienes **{len(intradia)}** "
            f"posición(es) intradía abierta(s). {como}"
        )
    evs_eod = [ev for ev in evs if bool(ev.get("ficticia", False))] if en_replay else [ev for ev in evs if not ev.get("portafolio_id")]
    cerrables_eod = [
        ev for ev in evs_eod if ev.get("precio_actual") is not None and float(ev["precio_actual"]) > 0.0
    ]
    sin_precio_eod = [
        str(ev.get("ticker", "")).upper()
        for ev in evs_eod
        if ev.get("precio_actual") is None or float(ev.get("precio_actual") or 0.0) <= 0.0
    ]
    pnl_est_eod = round(sum(float(ev.get("pnl_usd") or 0.0) for ev in cerrables_eod), 2)
    eod_info = {
        "en_ventana": en_ventana_eod,
        "n_intradia": len(intradia),
        "n_cerrables": len(cerrables_eod),
        "n_total": len(evs_eod),
        "n_ficticias": sum(1 for e in cerrables_eod if bool(e.get("ficticia", False))),
        "solo_ficticias_replay": bool(en_replay),
        "pnl_estimado": pnl_est_eod,
        "pnl_estimado_txt": _fmt_signed_usd(pnl_est_eod),
        "sin_precio": sin_precio_eod,
        # Las de un portafolio guardado son a varios días: el cierre del día no las toca.
        "n_portafolio": 0 if en_replay else len(evs) - len(evs_eod),
    }

    # 4) Diario de cerradas
    hoy = ahora.date()
    fechas = [
        f
        for f in (PositionManager._normalizar_fecha_ny(p.get("salida_ts") or p.get("entrada_ts")) for p in cerradas)
        if f is not None
    ]
    f_min = min(min(fechas), hoy) if fechas else hoy
    f_max = min(max(fechas), hoy) if fechas else hoy
    d_desde, d_hasta, invertido = _rango_diario(periodo, desde, hasta, hoy)
    favoritos = [str(t).strip().upper() for t in (params.get("favoritos_ejecucion") or []) if str(t).strip()]
    tks = favoritos if usar_favoritos else [str(t).strip().upper() for t in tickers if str(t).strip()]
    filtradas = PositionManager.filtrar_cerradas(
        cerradas, fecha_desde=d_desde, fecha_hasta=d_hasta, tickers=tks, motivos=list(motivos), tipo_operacion=tipo
    )
    mapa_sectores = _sectores_de(cerradas)
    filtradas = _solo_sectores(filtradas, sectores, mapa_sectores)
    opciones_portafolio = _opciones_portafolio(cerradas, portafolios)
    filtradas = _solo_portafolio(filtradas, portafolio, opciones_portafolio, portafolios)
    # 🧠 Las que se borraron del Diario siguen siendo de su portafolio.
    recordadas = [m for m in capturas_portafolio.memoria(portafolio) if m["id"] not in {p.get("id") for p in todas}] if memoria and portafolio in portafolios else []
    filtradas = [*filtradas, *recordadas]
    rd = PositionManager.resumir_portafolio([], filtradas, capital_cuenta=capital)
    if d_desde is not None and d_hasta is not None:
        rango_txt = d_desde.isoformat() if d_desde == d_hasta else f"{d_desde.isoformat()} → {d_hasta.isoformat()}"
    else:
        rango_txt = f"Todo ({f_min.isoformat()} → {f_max.isoformat()})"
    gan_b = float(rd.get("ganancia_bruta_usd", 0.0))
    per_b = float(rd.get("perdida_bruta_usd", 0.0))
    gan_n = float(rd.get("ganancia_neta_usd", 0.0))
    n_c = int(rd.get("n_cerradas", 0))
    n_g = int(rd.get("n_ganadoras", 0))
    n_p = int(rd.get("n_perdedoras", 0))
    wr = rd.get("win_rate_pct", np.nan)
    r_tot = rd.get("r_total", np.nan)
    r_prom = rd.get("r_promedio", np.nan)
    pf = rd.get("profit_factor", np.nan)
    pct_g, pct_p = pct_ganancias_y_perdidas(filtradas)

    def _con_pct(m: dict, pct: float | None) -> dict:
        return {**m, "pct": _fmt_signed_pct(pct) if pct is not None else None}

    delta_neta = f"{n_c} ops ({n_g}G / {n_p}P)"
    if n_c:
        delta_neta += f" · {_fmt_signed_usd(gan_n / n_c)} por operación"
    metricas_diario = [
        _con_pct(_metrica("Ganancia Neta", _fmt_signed_usd(gan_n), delta_neta), pnl_pct_invertido(filtradas)),
        _con_pct(_metrica("Ganancias", _fmt_signed_usd(gan_b) if gan_b > 0 else "$0.00", f"{n_g} ganadora(s)"), pct_g if gan_b > 0 else None),
        _con_pct(_metrica("Pérdidas", f"-${per_b:,.2f}" if per_b > 0 else "$0.00", f"{n_p} perdedora(s)"), pct_p if per_b > 0 else None),
        _metrica("Win Rate", f"{wr:.1f}%" if np.isfinite(wr) else "-"),
        _metrica(
            "R Neto",
            _fmt_r(r_tot) if np.isfinite(r_tot) else "-",
            f"Prom: {_fmt_r(r_prom)}" if np.isfinite(r_prom) else (None if np.isfinite(r_tot) else "posiciones sin SL"),
        ),
        _metrica(
            "Profit Factor",
            "∞" if pf == float("inf") else (f"{pf:.2f}" if np.isfinite(pf) else "-"),
            "sin pérdidas aún" if pf == float("inf") else None,
        ),
    ]
    ordenadas = sorted(filtradas, key=lambda p: str(p.get("salida_ts") or p.get("entrada_ts") or ""), reverse=True)
    mapa_etq_cerr = etiquetas_selector_cerradas(ordenadas)
    filas_cerr = []
    for p in ordenadas:
        f = fila_cerrada(p)
        f["Setup"] = setup_con_portafolio(p, portafolios)
        filas_cerr.append(
            {
                "id": p["id"],
                "fila": sanear_respuesta(f),
                "estilos": _estilos(f, ("PnL $", "PnL %", "R")),
                "detalle": _detalle_cerrada(p, mapa_etq_cerr),
            }
        )
    # Curva de ganancia neta acumulada
    curva = [{"etiqueta": "Inicio", "acumulado": 0.0, "detalle": "Inicio del periodo"}]
    acum = 0.0
    # 🔄 Tras un reinicio de la cuenta, la curva, su tarjeta «Capital» y el SPY empiezan en él; la tabla y las demás tarjetas
    # siguen con todas. No en un portafolio guardado, que va con su propio capital.
    reinicio = None if en_replay or "fictic" in str(tipo or "").lower() or portafolio in portafolios else movimientos_capital.reinicio()
    en_curva = movimientos_capital.tras_reinicio(filtradas) if reinicio else filtradas
    punto_reinicio = str(reinicio.get("desde") or reinicio["ts"]) if reinicio else ""
    desde_reinicio = (
        f"Desde el reinicio de la cuenta del {punto_reinicio[:10]} {punto_reinicio[11:16]} NY con ${float(reinicio['capital']):,.2f}" if reinicio else None
    )
    if desde_reinicio:
        curva[0]["detalle"] = desde_reinicio
    con_pnl = sorted(
        [p for p in en_curva if p.get("pnl_usd_realizado") is not None],
        key=lambda p: str(p.get("salida_ts") or p.get("entrada_ts") or ""),
    )
    for i, p in enumerate(con_pnl, start=1):
        pnl = float(p.get("pnl_usd_realizado") or 0.0)
        acum = round(acum + pnl, 2)
        ts = str(p.get("salida_ts") or p.get("entrada_ts") or "")
        ts_corto = ts[5:16].replace("T", " ") if len(ts) >= 16 else f"Op {i}"
        tk = str(p.get("ticker", "-")).upper()
        curva.append(
            {
                "etiqueta": f"#{i} {tk}",
                "acumulado": acum,
                "fecha": ts[:10],
                "detalle": f"#{i} {tk} ({str(p.get('direccion', '')).upper()}){' (Parcial)' if p.get('es_parcial') else ''} · "
                f"Salida: {ts_corto} NY · Motivo: {p.get('motivo_cierre', '-')} · PnL: {_pnl_con_pct(p)}",
            }
        )
    # 💾 Un portafolio guardado: la curva parte de su capital (el dinero con el que trabaja), no del de la cuenta.
    captura = next((c for c in guardados if c["id"] == portafolio), None) if portafolio in portafolios else None
    capital_portafolio = capturas_portafolio.capital_de(captura) if captura else None
    if capital_portafolio:
        curva = _curva_portafolio(curva, captura)
    # 💰 Capital de la cuenta. Con filtros de activo, sector, motivo o portafolio, el crecimiento y la curva son los de esas operaciones.
    capital_diario, crec = (None, None)
    # Las borradas ya no están en la cuenta: su capital no encaja con los cierres de ahora, y la curva va solo en $.
    if "fictic" not in str(tipo or "").lower() and not recordadas:
        cuenta_nueva = movimientos_capital.tras_reinicio(cerradas) if reinicio else cerradas
        capital_diario, crec = _capital_diario(
            cuenta_nueva,
            PositionManager.filtrar_cerradas_por_fechas(cuenta_nueva, fecha_desde=d_desde, fecha_hasta=d_hasta),
            en_curva,
            capital,
            hasta_hoy=d_hasta is None or d_hasta >= hoy,
        )
        if crec and len(crec["puntos"]) == len(con_pnl) and not capital_portafolio:
            curva = _curva_capital(crec)
            if desde_reinicio:
                curva[0]["detalle"] = desde_reinicio
            # 💵 Lo que moviste después del último cierre (depósitos, retiros, correcciones): sus puntos al final.
            if not en_replay and not capital_diario["parcial"] and (d_hasta is None or d_hasta >= hoy):
                _con_punto_ahora(curva, crec)
            if not en_replay and not capital_diario["parcial"]:
                capital_diario["spy"] = _diario_contra_spy(crec, curva, datos_mtf_raw)
            _correcciones_al_principio(curva)
    df_set = PositionManager.resumen_cerradas_por_setup(filtradas)
    setups = []
    if not df_set.empty:
        df_ui = df_set.copy()
        if "PnL $" in df_ui.columns:
            df_ui["PnL $"] = df_ui["PnL $"].apply(_fmt_signed_usd)
        cols_est = [c for c in ("R prom.", "R total", "PnL $") if c in df_ui.columns]
        for reg in df_ui.to_dict(orient="records"):
            setups.append(
                {
                    "fila": sanear_respuesta(reg),
                    "estilos": {c: e for c in cols_est if (e := _estilo_pnl_col(reg.get(c)))},
                }
            )

    limite_diario = capital_cuenta.limite_diario(evs, cerradas, params)
    reloj_mkt = ahora
    ultimo_habil_iso, fecha_def_iso, hora_def_str = _fecha_hora_default_manual(params)
    if en_replay and replay_fict and replay_ts_iso:
        try:
            dt_rep = pd.Timestamp(replay_ts_iso).tz_convert("America/New_York").to_pydatetime()
            reloj_mkt = dt_rep
            fecha_def_iso = dt_rep.date().isoformat()
            hora_def_str = dt_rep.strftime("%H:%M")
        except Exception:
            pass
    horario_mkt = PositionManager.evaluar_horario_mercado_ny(reloj_mkt)
    cond_tpl = config_schema._parsear_condiciones_cierre_default(params.get("condiciones_cierre_default"))
    payload_cache = leer_con_reintento(_leer_payload_cache_disco, por_defecto={}) or {}
    tickers_cache = normalizar_lista_tickers(payload_cache.get("tickers") if isinstance(payload_cache, dict) else [])
    borrado = posiciones_borradas.ultimo(PositionManager.cargar_posiciones())

    return sanear_respuesta(
        {
            "marco": marco,
            "modo_replay": bool(en_replay),
            "replay_operaciones_ficticias": bool(replay_fict),
            "replay_ts_iso": str(replay_ts_iso or ""),
            "gestion_riesgo_activa": gestion,
            "params_riesgo": {
                "capital": capital,
                "riesgo_pct": riesgo_pct,
                "exposicion_max_pct": exposicion_max_pct,
                "permitir_fraccionadas": permitir_fraccionadas,
                "gestion_riesgo_activa": gestion,
                "apalancamiento_divisas": sl_cfg["apalancamiento_divisas"],
                "cambios_usd": pares.cambios(),
                "desaceleracion_activa": desac_activa,
                "horario_extendido": bool(params.get("horario_extendido", False)),
                "capital_disponible_real": float(
                    PositionManager.calcular_capital_disponible(evs, capital_cuenta=capital, solo_ficticias=False)[
                        "capital_disponible"
                    ]
                ),
                "capital_disponible_ficticia": float(
                    PositionManager.calcular_capital_disponible(evs, capital_cuenta=capital, solo_ficticias=True)[
                        "capital_disponible"
                    ]
                ),
            },
            "condiciones_cierre_default": cond_tpl,
            "limite_diario": limite_diario,
            "horario_mercado": {
                **horario_mkt,
                **_dias_especiales(),
                "ultimo_dia_habil": ultimo_habil_iso,
                "fecha_default": fecha_def_iso,
                "hora_default": hora_def_str,
            },
            "motivos_cierre_validos": list(MOTIVOS_CIERRE_VALIDOS),
            "marcos_condicion": list(MARCOS_EVAL_CONDICION),
            "tickers_radar": _tickers_radar_ordenados(cuadro_est),
            "tickers_cache": list(tickers_cache),
            "titulo_alertas": titulo_alertas,
            "alertas": alertas,
            "avisos_salida": avisos_salida,
            "avisos_parte": avisos_parte,
            "kpis": kpis,
            "caida_mercado": caida_mercado,
            # Los que se pueden elegir al crear o editar una posición (en Replay no se enlaza nada).
            "portafolios": [] if en_replay else opciones_para_enlazar(guardados),
            "abiertas": abiertas,
            # ↩️ Lo del último borrado que se puede devolver.
            "borrado_deshacer": posiciones_borradas.texto(borrado["posiciones"]) if borrado else None,
            "aviso_eod": aviso_eod,
            "eod": eod_info,
            "diario": {
                "total": len(cerradas),
                "n_filtradas": len(filtradas),
                "rango_txt": rango_txt,
                "rango_invertido": invertido,
                "fecha_min": f_min.isoformat(),
                "fecha_max": f_max.isoformat(),
                "ganancia_bruta": _fmt_signed_usd(gan_b),
                "perdida_bruta": f"${per_b:,.2f}",
                "ganancia_neta": _fmt_signed_usd(gan_n),
                "metricas": metricas_diario,
                "curva": curva,
                "filas": filas_cerr,
                "setups": setups,
                "capital": capital_diario,
                # El drawdown en % se mide sobre el capital con el que empezaste (el actual ya suma lo ganado).
                "estadisticas": _estadisticas_diario(filtradas, crec["inicio"] if crec else capital),
                "opciones_tickers": sorted(
                    {str(p.get("ticker", "")).strip().upper() for p in cerradas if str(p.get("ticker", "")).strip()}
                ),
                "opciones_sectores": sorted(set(mapa_sectores.values()), key=lambda s: (s == SIN_SECTOR, s)),
                "opciones_portafolios": opciones_portafolio,
                # Son siempre reales y de ahora: ni con «ficticias» ni en ⏪ Replay.
                "portafolios_cerrados": [] if en_replay else _portafolios_cerrados(guardados, cerradas),
                "opciones_motivos": sorted(
                    {str(p.get("motivo_cierre", "")).strip() for p in cerradas if str(p.get("motivo_cierre", "")).strip()}
                ),
                "favoritos": favoritos,
            },
        }
    )


@router.get("/posiciones/plan-radar")
def obtener_plan_radar(
    ticker: str = Query(...),
    direccion: str | None = Query(default=None),
    ficticia: bool = Query(default=False),
    apalancamiento: float | None = Query(default=None, ge=1.0, le=1000.0),
) -> dict:
    """Extrae precio, dirección, acciones, SL, TP y Setup sugeridos para un ticker del radar.
    Con ⚖️ apalancamiento, las acciones propuestas caben en el capital libre contando solo su margen."""
    tk = str(ticker or "").strip().upper()
    if not tk:
        raise HTTPException(status_code=422, detail="El ticker no puede estar vacío.")
    dir_ov = str(direccion).strip().upper() if direccion else None
    if dir_ov and dir_ov not in ("LONG", "SHORT"):
        raise HTTPException(status_code=422, detail="La dirección debe ser 'LONG' o 'SHORT'.")

    params, foto = _cargar_params_y_foto()
    todas = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or []
    abiertas_pool = [
        p
        for p in todas
        if isinstance(p, dict)
        and str(p.get("estado", "")).upper() == "ABIERTA"
        and bool(p.get("ficticia", False)) == bool(ficticia)
    ]
    _, datos_mtf_raw, datos_mtf_rep, cuadro_est, en_replay, _, _ = _evaluar_contexto(
        todas, params, foto, evaluar_abiertas=False
    )
    datos_mtf_plan = datos_mtf_rep if (en_replay and bool(ficticia)) else datos_mtf_raw
    plan = extraer_plan_ticker_desde_tablero(
        tk,
        cuadro_est,
        datos_mtf_plan,
        {**params, "apalancamiento_orden": apalancamiento} if apalancamiento else params,
        direccion_override=dir_ov,
        posiciones_abiertas=abiertas_pool,
    )
    sl_cfg = _riesgo_desde_params(params)
    # 🪜 Entrada por partes de la señal (la del Cuadro), solo si vas en su misma dirección. En Replay, solo ficticias.
    plan_entrada = None
    if sl_cfg["gestion_riesgo_activa"] and not (en_replay and not ficticia):
        plan_entrada = _plan_entrada_radar(plan, sl_cfg["permitir_fraccionadas"])
    capital = sl_cfg["capital"]
    exp_pct = sl_cfg["exposicion_max_pct"]
    cap_info = PositionManager.calcular_capital_disponible(
        abiertas_pool, capital_cuenta=capital, solo_ficticias=bool(ficticia)
    )
    return sanear_respuesta(
        {
            "plan": plan,
            "plan_entrada": plan_entrada,
            "entrada_por_partes": bool(params.get("entrada_por_partes", True)),
            "cambio_usd": pares.cambio(plan["ticker"], plan["precio_entrada"]),
            "apalancamiento_divisas": sl_cfg["apalancamiento_divisas"],
            "capital_disponible": cap_info["capital_disponible"],
            "tope_exposicion": round(capital * (exp_pct / 100.0), 2),
        }
    )


@router.get("/posiciones/calcular-tamano")
def calcular_tamano_desde_monto(
    monto_usd: float = Query(..., gt=0.0),
    precio_entrada: float = Query(..., gt=0.0),
    ticker: str = Query(default="", max_length=20),
    apalancamiento: float | None = Query(default=None, ge=1.0, le=1000.0),
) -> dict:
    """Convierte un monto de inversión ($) a cantidad de acciones usando `nucleo/posiciones_logica.py`.
    Con ⚖️ apalancamiento, el monto es el margen que retiene."""
    params, _ = _cargar_params_y_foto()
    sl_cfg = _riesgo_desde_params(params)
    conv = calcular_cantidad_desde_monto(
        float(monto_usd),
        float(precio_entrada),
        permitir_fraccionadas=sl_cfg["permitir_fraccionadas"],
        gestion_riesgo_activa=sl_cfg["gestion_riesgo_activa"],
        ticker=ticker,
        apalancamiento=sl_cfg["apalancamiento_divisas"],
        apalancamiento_orden=apalancamiento,
    )
    caption = None
    if not conv["error"]:
        qty_calc = float(conv["cantidad"])
        if pares.clase(ticker) or (apalancamiento and apalancamiento > 1.0):
            retiene = "Retiene de tu capital" if pares.clase(ticker) == pares.DIVISA or (apalancamiento and apalancamiento > 1.0) else "Inversión"
            caption = f"🧮 {pares.cantidad_texto(qty_calc, ticker)} · {retiene}: ${conv['inversion_real']:,.2f}"
        elif conv["solo_enteras"] and float(conv["sobrante_usd"]) >= 0.01:
            caption = (
                f"🧮 ${monto_usd:,.2f} ÷ ${precio_entrada:,.2f} = {_fmt_qty(qty_calc)} acc. enteras · "
                f"Inversión real: ${conv['inversion_real']:,.2f} (sobrante: ${conv['sobrante_usd']:,.2f})"
            )
        else:
            caption = (
                f"🧮 ${monto_usd:,.2f} ÷ ${precio_entrada:,.2f} = {_fmt_qty(qty_calc)} acc. · "
                f"Inversión: ${conv['inversion_real']:,.2f}"
            )
    return sanear_respuesta({**conv, "caption": caption})


# ---------------------------------------------------------------------------
# Endpoints de escritura (origen local + JSON + bloqueo y escritura atómica)
# ---------------------------------------------------------------------------


def _capital_diario(
    cerradas: list[dict], periodo: list[dict], filtradas: list[dict], capital: float, *, hasta_hoy: bool
) -> tuple:
    """💰 (tarjeta «Capital» del Diario, crecimiento con las operaciones a la vista o None si ninguna guarda su capital)."""
    crec = capital_cuenta.crecimiento(cerradas, periodo, capital if hasta_hoy else None)
    detalle = "cada cierre real lo suma o lo resta"
    if crec:
        detalle = f"empezaste con ${crec['inicio']:,.2f}"
        mov = crec["movimientos"]
        if abs(mov) >= capital_cuenta.CENTAVO:
            detalle += f" · {_fmt_signed_usd(mov)} que {'metiste' if mov > 0 else 'sacaste'} o ajustaste"
    valor = f"${crec['fin'] if crec else float(capital):,.2f}"
    ids = {p["id"] for p in filtradas}
    parcial = bool(crec) and any(p["id"] not in ids for p, _ in crec["puntos"])
    if parcial:
        cuenta = f"toda la cuenta: {_fmt_signed_pct(crec['pct'])}"
        crec = capital_cuenta.crecimiento(cerradas, filtradas)
        suma = sum(float(p["pnl_usd_realizado"]) for p, _ in crec["puntos"]) if crec else 0.0
        detalle = f"{_fmt_signed_usd(suma)} con estas operaciones · {cuenta}"
    return {
        "valor": valor,
        "parcial": parcial,
        "pct": _fmt_signed_pct(crec["pct"]) if crec else None,
        "crece": round(crec["pct"], 4) if crec else None,
        "detalle": detalle,
        "pendiente": capital_cuenta.pendiente_de_rellenar(cerradas, capital),
    }, crec


def _cierres_diarios(datos_mtf: dict, ticker: str) -> pd.Series | None:
    df = (datos_mtf.get(ticker) or {}).get("1D")
    return df["Close"] if isinstance(df, pd.DataFrame) and "Close" in df.columns else None


def _caida_mercado(evs: list[dict], datos_mtf: dict) -> dict | None:
    """📉 Cuánto perderían tus posiciones si cae el SPY; None si no hay con qué calcularlo.

    Cuenta solo las reales; si no tienes ninguna, las ficticias (`ficticias`)."""
    try:
        ficticias = all(ev.get("ficticia", False) for ev in evs)
        posiciones = [
            {
                "ticker": ev["ticker"],
                "direccion": str(ev.get("direccion", "LONG")).upper(),
                "valor": pares.ocupa(ev["ticker"], ev.get("precio_actual") or ev.get("precio_entrada") or 0.0, ev.get("cantidad") or 0.0, 1),
            }
            for ev in evs
            if bool(ev.get("ficticia", False)) == ficticias
        ]
        cierres = {str(p["ticker"]).upper(): _cierres_diarios(datos_mtf, str(p["ticker"]).upper()) for p in posiciones}
        res = frente_al_mercado.si_cae(posiciones, cierres, _cierres_diarios(datos_mtf, "SPY"))
        return {**res, "ficticias": ficticias} if res else None
    except Exception:
        return None


def _diario_contra_spy(crec: dict, curva: list[dict], datos_mtf: dict) -> dict | None:
    """📉 Pone en cada punto de la curva lo que tendrías en el SPY y devuelve los datos de su tarjeta.

    Antes de `_correcciones_al_principio`: las correcciones entran en el SPY desde el principio, como en tu curva."""
    # Por cada cierre, los depósitos, retiros y correcciones de antes de él; el último grupo, los de después del último.
    movimientos: list[list[tuple]] = [[]]
    for punto in curva[1:]:
        if "movimiento" in punto:
            movimientos[-1].append((date.fromisoformat(punto["fecha"]), punto["movimiento"], not punto.get("al_principio")))
        else:
            movimientos.append([])
    al_principio = sum(m for grupo in movimientos for _, m, punto in grupo if not punto)
    con_spy = [p for p in curva if not p.get("al_principio")]
    try:
        res = frente_al_mercado.contra_spy(crec, _cierres_diarios(datos_mtf, "SPY"), movimientos[:-1], movimientos[-1], al_principio)
    except Exception:
        res = None
    if not res or len(res["puntos"]) != len(con_spy):
        return None
    for punto, valor in zip(con_spy, res["puntos"]):
        punto["spy"] = valor
    dif = round(curva[-1]["capital"] - res["puntos"][-1], 2)
    return {"diferencia": dif, "detalle": f"tú {_fmt_signed_pct(crec['pct'])} · SPY {_fmt_signed_pct(res['pct'])}"}


def _pnl_con_pct(p: dict) -> str:
    """«+$203.76 (+1.84%)»: el resultado del cierre, con el mismo % que la columna «PnL %» de la tabla."""
    usd = _fmt_signed_usd(p.get("pnl_usd_realizado") or 0.0)
    pct = pct_sobre_puesto(p.get("pnl_pct_realizado"), p, p.get("precio_salida"))
    return f"{usd} ({_fmt_signed_pct(pct)})" if pct is not None else usd


_ETIQUETA_MOVIMIENTO = {"deposito": "💵 Depósito", "retiro": "💸 Retiro", "ajuste": "✏️ Corrección", "reinicio": "🔄 Reinicio"}


def _movimientos_entre(movido: float, desde, hasta, dia_resto: str) -> list[dict]:
    """💵 Lo que cambió el capital entre dos instantes, un punto por cada depósito, retiro o corrección apuntados y, si no
    lo explican todo, otro antes con el ajuste que falta (con fecha `dia_resto`, la del punto anterior: no se sabe cuándo
    fue). [{etiqueta, monto, fecha, detalle}]."""
    salida = []
    for m in movimientos_capital.entre(desde, hasta) if desde else []:
        monto, ts = movimientos_capital.con_signo(m), str(m["ts"])
        etiqueta = _ETIQUETA_MOVIMIENTO.get(m["tipo"], "✏️ Corrección")
        nota = f" · {m['nota']}" if m.get("nota") else ""
        salida.append(
            {
                "etiqueta": etiqueta,
                "monto": monto,
                "fecha": ts[:10],
                "detalle": f"{etiqueta}: {_fmt_signed_usd(monto)} · {ts[5:16].replace('T', ' ')} NY{nota}",
                # ✏️ Una corrección mueve el capital en su fecha, como un depósito o un retiro.
                # 🔄 Un reinicio desde el pasado o un cambio del capital inicial cuentan desde el principio
                # (`_correcciones_al_principio`).
                "al_principio": movimientos_capital.al_principio(m),
                # 🔄 Un reinicio no deja punto en la curva: solo aplica sus cambios.
                **({"reinicio": True} if m["tipo"] == "reinicio" else {}),
            }
        )
    resto = round(movido - sum(x["monto"] for x in salida), 2)
    if abs(resto) >= capital_cuenta.CENTAVO:
        salida.insert(
            0,
            {
                "etiqueta": "⚖️ Ajuste",
                "monto": resto,
                "fecha": dia_resto,
                "detalle": f"⚖️ Ajuste: {_fmt_signed_usd(resto)} · Tu capital cambió sin que lo explique ninguna operación ni movimiento apuntado · Dime qué fue en «Depósitos y retiros»",
            },
        )
    return salida


def _punto_movimiento(previo: dict, mov: dict) -> dict:
    """Punto de la curva de un depósito, retiro o corrección: mueve el capital, no lo ganado operando."""
    return {
        "etiqueta": mov["etiqueta"],
        "acumulado": previo["acumulado"],
        **({"acumulado_pct": previo["acumulado_pct"]} if "acumulado_pct" in previo else {}),
        "capital": round(float(previo["capital"]) + mov["monto"], 2),
        "fecha": mov["fecha"],
        "detalle": mov["detalle"],
        "movimiento": round(mov["monto"], 2),
        **({"al_principio": True} if mov.get("al_principio") else {}),
        **({"reinicio": True} if mov.get("reinicio") else {}),
    }


def _curva_portafolio(curva: list[dict], captura: dict) -> list[dict]:
    """Curva de un portafolio guardado en su capital: el que tenía más lo que fue dejando cada cierre de sus posiciones.

    Cada vez que cambiaste su capital (`capital_antes`) es un punto propio, como los depósitos y retiros de la cuenta."""
    actual = float(capturas_portafolio.capital_de(captura) or 0.0)
    cambios = sorted((date.fromisoformat(c["hasta"]), float(c["capital"])) for c in captura.get("capital_antes") or [])
    cierres = curva[1:]

    def vigente(dia) -> float:
        # El que había ese día: el de su primer cambio posterior (cada uno guarda el que tenía hasta ese día), o el de ahora.
        return next((c for d, c in cambios if dia is not None and d >= dia), actual)

    primero = date.fromisoformat(cierres[0]["fecha"]) if cierres and cierres[0].get("fecha") else None
    # Sin cierres no hay curva: solo el capital de ahora.
    capital = vigente(primero) if primero else actual
    salida = [{**curva[0], "capital": round(capital, 2), "detalle": f"Capital del portafolio: ${capital:,.2f}"}]
    pendientes = [(d, c) for d, c in cambios if d >= primero] if primero else []

    def cambiar_hasta(limite) -> None:
        nonlocal capital
        while pendientes and (limite is None or pendientes[0][0] < limite):
            dia, _ = pendientes.pop(0)
            nuevo = pendientes[0][1] if pendientes else actual
            if abs(nuevo - capital) >= 0.005:
                mov = {
                    "etiqueta": "💰 Capital",
                    "monto": round(nuevo - capital, 2),
                    "fecha": dia.isoformat(),
                    "detalle": f"💰 Capital del portafolio: ${capital:,.2f} → ${nuevo:,.2f} ({_fmt_signed_usd(nuevo - capital)})",
                }
                salida.append(_punto_movimiento(salida[-1], mov))
            capital = nuevo

    for p in cierres:
        cambiar_hasta(date.fromisoformat(p["fecha"]) if p.get("fecha") else None)
        acum = float(p.get("acumulado") or 0.0)
        salida.append({**p, "capital": round(capital + acum, 2), "acumulado_pct": _fmt_signed_pct(acum / capital * 100.0) if capital else p.get("acumulado_pct")})
    cambiar_hasta(None)
    return salida


def _curva_capital(crec: dict) -> list[dict]:
    """Curva del Diario en capital: el que tenías más lo que dejó cada cierre (y lo que metiste o sacaste entre ellos).

    Con todos los cierres es el capital que quedó en cada uno; con filtros, el que habría solo con los que se ven."""
    curva = [{"etiqueta": "Inicio", "acumulado": 0.0, "capital": crec["inicio"], "detalle": "Inicio del periodo"}]
    acum, factor, metido, subido = 0.0, 1.0, 0.0, 0.0
    previo = None
    for i, (p, movido) in enumerate(crec["puntos"], start=1):
        pnl = float(p.get("pnl_usd_realizado") or 0.0)
        acum = round(acum + pnl, 2)
        metido += movido
        # Lo que creció la cuenta hasta este cierre: en el último, el % de la tarjeta «Capital».
        factor *= max(0.0, 1.0 + pnl / p[capital_cuenta.CLAVE]["antes"])
        subido += capital_cuenta.efecto(p)
        tk = str(p.get("ticker", "-")).upper()
        ts = str(p.get("salida_ts") or "")
        detalle = (
            f"#{i} {tk} ({str(p.get('direccion', '')).upper()}){' (Parcial)' if p.get('es_parcial') else ''} · "
            f"Salida: {ts[5:16].replace('T', ' ')} NY · Motivo: {p.get('motivo_cierre', '-')} · PnL: {_pnl_con_pct(p)}"
        )
        # 💵 Lo que moviste antes de este cierre: cada depósito, retiro o corrección, su propio punto.
        if abs(movido) >= capital_cuenta.CENTAVO:
            for mov in _movimientos_entre(movido, previo, p[capital_cuenta.CLAVE]["ts"], curva[-1].get("fecha") or ts[:10]):
                curva.append(_punto_movimiento(curva[-1], mov))
        previo = p[capital_cuenta.CLAVE]["ts"]
        curva.append(
            {
                "etiqueta": f"#{i} {tk}",
                "acumulado": acum,
                "acumulado_pct": _fmt_signed_pct((factor - 1.0) * 100.0),
                "capital": round(crec["inicio"] + metido + subido, 2),
                "fecha": ts[:10],
                "detalle": detalle,
            }
        )
    return curva


def _con_punto_ahora(curva: list[dict], crec: dict) -> None:
    """💵 Lo movido después del último cierre (depósitos, retiros, correcciones): un punto por cada uno, hasta el capital de
    ahora. Nada si el de hoy es el que dejó el último cierre."""
    movido = round(float(crec["fin"]) - float(curva[-1]["capital"]), 2)
    if abs(movido) < capital_cuenta.CENTAVO:
        return
    ultimo = crec["puntos"][-1][0][capital_cuenta.CLAVE]["ts"]
    hoy = pd.Timestamp.now(tz=TZ_NY).strftime("%Y-%m-%d")
    for mov in _movimientos_entre(movido, ultimo, None, curva[-1].get("fecha") or hoy):
        curva.append(_punto_movimiento(curva[-1], mov))
    # El último lleva el capital de ahora tal cual (sin los redondeos de ir sumando).
    curva[-1]["capital"] = round(float(crec["fin"]), 2)


def _correcciones_al_principio(curva: list[dict]) -> None:
    """🔄 Un reinicio desde el pasado o un cambio del capital inicial cuentan desde el principio: se suman a todos los puntos de
    antes (los de después ya lo llevan), así que no hay salto, y su punto se queda en su fecha."""
    total = 0.0
    for k in range(len(curva) - 1, 0, -1):
        if not curva[k].get("al_principio"):
            continue
        monto = float(curva[k]["movimiento"])
        total += monto
        for punto in curva[:k]:
            punto["capital"] = round(float(punto["capital"]) + monto, 2)
        curva[k]["detalle"] = f"{curva[k]['detalle']} · Cuenta desde el principio: no mueve la curva aquí"
    # El SPY de su punto, el del anterior (lo del reinicio ya entró en él desde el principio).
    for k in range(1, len(curva)):
        if curva[k].get("al_principio") and "spy" in curva[k - 1] and "spy" not in curva[k]:
            curva[k]["spy"] = curva[k - 1]["spy"]
    if abs(total) >= capital_cuenta.CENTAVO:
        curva[0]["detalle"] = f"{curva[0]['detalle']} · Con lo que cambiaste del capital inicial ({_fmt_signed_usd(total)})"
    # 🔄 Los reinicios ya cuentan en todos los puntos de antes: su punto sobra.
    curva[:] = [p for p in curva if not p.get("reinicio")]


def _sumar_al_capital(cerradas: list[dict]) -> str:
    """💰 Pasa el resultado de esos cierres al capital. Devuelve el texto para el mensaje («» si no lo mueven)."""
    try:
        nuevo = capital_cuenta.al_cerrar(cerradas)
    except Exception:
        # La operación ya quedó cerrada: un fallo aquí no debe parecer que no se cerró.
        return " ⚠️ No se pudo actualizar tu capital: revísalo en Gestión de Riesgo."
    return f" · 💰 Tu capital: ${nuevo:,.2f}" if nuevo is not None else ""


def _fila_radar(ticker: str, marco: str) -> dict | None:
    """Fila del Radar de `ticker` en `marco`; None si no hay."""
    from api.rutas.radar import obtener_radar

    resp = obtener_radar(marco, sin_heatmaps=True)
    return next(
        (f for f in (getattr(resp, "basico_filas", None) or []) if str(f.get("Ticker", "")).upper() == ticker),
        None,
    )


def _plan_entrada_radar(plan: dict, fraccionadas: bool) -> dict | None:
    """Plan de entrada por partes de la señal repartido sobre las acciones de `plan`; None si no aplica."""
    try:
        from nucleo import entrada_escalonada

        fila = _fila_radar(str(plan["ticker"]), str(plan["marco"])) or {}
        sentido = "COMPRA" if plan["direccion"] == "LONG" else "VENTA"
        if not str(fila.get("Veredicto", "")).upper().startswith(sentido):
            return None
        propio = entrada_escalonada.reescalar_plan(fila.get("Entrada_Plan"), plan["cantidad"], fraccionadas, plan["ticker"])
        # El Cuadro se calcula con el cierre de su marco; el formulario propone el último precio.
        return entrada_escalonada.reajustar_plan(propio, plan["precio_entrada"], plan["sl"], sentido == "COMPRA", plan["ticker"])
    except Exception:
        return None


def _contexto_radar(ticker: str, marco: str) -> dict:
    """Prob. Éxito, veredicto y confluencia del Radar para `ticker` en `marco` (vacío si no hay)."""
    try:
        from nucleo import diario_metricas

        ctx = diario_metricas.contexto_desde_fila_radar(_fila_radar(ticker, marco))
        if ctx:
            ctx["marco"] = marco
        return ctx
    except Exception:
        return {}


def _estadisticas_diario(filtradas: list[dict], capital) -> dict | None:
    """📊 Análisis del Diario (nucleo.diario_metricas); None si algo falla, para no romper la vista."""
    try:
        from nucleo import diario_metricas

        cap = float(capital) if capital is not None else None
        return sanear_respuesta(diario_metricas.estadisticas(filtradas, cap, _velas_5m_publicadas()))
    except Exception:
        return None


def _velas_5m_publicadas():
    """Función ticker → velas de 5m del paquete del motor (para MFE/MAE del Diario)."""
    try:
        from api.lectura_segura import leer_paquete_datos_vivo_seguro

        _, paquete = leer_paquete_datos_vivo_seguro()
    except Exception:
        paquete = None
    intra = (paquete or {}).get("intra") if isinstance(paquete, dict) else None
    if not isinstance(intra, dict):
        return None

    def velas_de(tk: str):
        bloque = intra.get(tk)
        return bloque.get("5m") if isinstance(bloque, dict) else None

    return velas_de


def _dias_especiales() -> dict:
    """Festivos y cierres tempranos conocidos, para que el formulario sepa si la hora escrita es de bolsa abierta."""
    cal = sesion_bolsa.leer_archivo()
    festivos, cierres = cal.get("festivos"), cal.get("cierres")
    return {
        "festivos": sorted(festivos) if isinstance(festivos, dict) else [],
        "cierres": dict(cierres) if isinstance(cierres, dict) else {},
    }


def _ultima_vela(ticker: str) -> pd.Timestamp | None:
    """Hora NY de la última vela publicada de ese activo; None si no hay."""
    velas_de = _velas_5m_publicadas()
    df = velas_de(ticker) if velas_de else None
    return PositionManager.obtener_ultima_vela_ny({ticker: {"5m": df}}, ticker)[0] if df is not None else None


def _senal_de_ahora_vale(entrada_ts, marco: str, ultima: pd.Timestamp | None) -> bool:
    """False si la entrada es de hace más de una vela de su marco: lo que dice el Radar ahora no es lo que decía."""
    try:
        entrada = pd.Timestamp(entrada_ts) if entrada_ts else None
        if entrada is None or pd.isna(entrada):
            return True
        entrada = entrada.tz_localize(TZ_NY) if entrada.tzinfo is None else entrada.tz_convert(TZ_NY)
        minutos = {"5m": 15, "15m": 15, "1h": 60, "4h": 240, "1D": 1440, "1W": 10080}.get(marco, 15)
        return (ultima or pd.Timestamp(PositionManager.ahora_ny())) - entrada <= pd.Timedelta(minutes=minutos)
    except (TypeError, ValueError):
        return True


def _plan_entrada_req(plan: dict | None, direccion: str, precio: float, sl: float | None, ticker: str) -> dict | None:
    """Plan de entrada escalonada de la tarjeta, contado desde tu precio, para guardarlo en la posición."""
    if not plan:
        return None
    from nucleo import partes_entrada

    return partes_entrada.plan_para_posicion(plan, direccion, precio, sl, ticker)


def _marcar_senal_operada(ticker: str, marco: str, direccion: str) -> None:
    """Marca como «Operada» la señal grabada de hoy más reciente de ese activo, marco y dirección (si hay)."""
    try:
        from signal_history import SignalHistoryManager

        lado = "COMPRA" if direccion == "LONG" else "VENTA"
        hoy = PositionManager.ahora_ny().strftime("%Y-%m-%d")
        with SignalHistoryManager.bloqueo_historial():
            df = SignalHistoryManager.cargar_historial(estricto=True)
            if df.empty:
                return
            m = (
                (df["ticker"].astype(str).str.upper() == ticker)
                & (df["marco"].astype(str) == marco)
                & (df["veredicto"].astype(str).str.upper().str.startswith(lado))
                & (df["fecha_ny"].astype(str).str[:10] == hoy)
                & (~df["operada"].astype(bool))
            )
            if not m.any():
                return
            cand = df[m].assign(_orden=df.loc[m, "fecha_ny"].astype(str) + " " + df.loc[m, "hora_ny"].astype(str))
            idx = cand.sort_values("_orden").index[-1]
            df.at[idx, "operada"] = True
            SignalHistoryManager.guardar_historial(df)
    except Exception:
        pass


@router.post("/posiciones/{pos_id}/descartar-parte", dependencies=[Depends(_exigir_origen_local)])
def descartar_parte(pos_id: str, req: DescartarParteRequest, request: Request) -> dict:
    """🪜 «✋ No pondré más partes»: la entrada se da por terminada y no se proponen más partes."""
    _exigir_origen_local(request)
    if not req.todas and not req.parte:
        raise HTTPException(status_code=422, detail="Indica la parte a descartar o «todas».")
    with PositionManager.bloqueo_posiciones():
        upd = PositionManager.descartar_parte_plan(pos_id, req.parte, todas=req.todas)
    if upd is None:
        raise HTTPException(status_code=404, detail="Posición abierta con plan escalonado no encontrada.")
    tk = upd.get("ticker", "")
    mensaje = (
        f"Entrada de {tk} terminada: no se propondrán más partes."
        if req.todas
        else f"Parte {req.parte} de {tk} descartada: ya no se propondrá."
    )
    return sanear_respuesta({"posicion": upd, "mensaje": mensaje})


@router.post("/posiciones", status_code=201, dependencies=[Depends(_exigir_origen_local)])
def registrar_posicion(req: NuevaPosicionRequest, request: Request) -> dict:
    """Registra una posición nueva (real o ficticia) o promedia (scale-in) una abierta existente."""
    _exigir_origen_local(request)
    tk = str(req.ticker or "").strip().upper()
    if not tk or not _REGEX_TICKER_VALIDO.match(tk):
        raise HTTPException(
            status_code=422,
            detail="El ticker tiene un formato inválido (usa letras/números sin espacios, ej. NVDA).",
        )
    params, foto = _cargar_params_y_foto()
    sl_cfg = _riesgo_desde_params(params)
    params_riesgo = {**params, **sl_cfg}
    # ⚖️ El de esta operación (al promediar, el de la posición: lo mira `anadir_a_posicion`).
    apalancamiento = pares.apalancamiento_de(tk, req.apalancamiento, sl_cfg["apalancamiento_divisas"])
    if req.promediar_pos_id:
        destino_lev = next((p for p in PositionManager.cargar_posiciones() if p.get("id") == req.promediar_pos_id), None)
        if destino_lev is not None:
            apalancamiento = pares.apalancamiento_de(tk, destino_lev.get("apalancamiento"), sl_cfg["apalancamiento_divisas"])
    elif req.portafolio_id and apalancamiento > 1.0:
        raise HTTPException(status_code=422, detail="Las posiciones de un portafolio guardado van sin apalancamiento.")

    cantidad_eff = req.cantidad
    if req.monto_usd is not None:
        conv = calcular_cantidad_desde_monto(
            float(req.monto_usd),
            float(req.precio_entrada),
            permitir_fraccionadas=params_riesgo["permitir_fraccionadas"],
            gestion_riesgo_activa=bool(params_riesgo.get("gestion_riesgo_activa", True)),
            ticker=tk,
            apalancamiento=sl_cfg["apalancamiento_divisas"],
            apalancamiento_orden=apalancamiento,
        )
        if conv["error"]:
            raise HTTPException(status_code=422, detail=str(conv["error"]))
        cantidad_eff = float(conv["cantidad"])
    if cantidad_eff is None or not float(cantidad_eff) > 0.0:
        raise HTTPException(status_code=422, detail="La cantidad de acciones debe ser mayor a 0.")
    _exigir_valores_razonables(cantidad_eff, req.nota, tk)
    if (str(req.marco or "").strip() or "5m") not in config_schema.MARCOS_VALIDOS:
        raise HTTPException(status_code=422, detail=f"Marco no válido (usa {', '.join(config_schema.MARCOS_VALIDOS)}).")

    if req.validar_ticker_mercado:
        from api.lectura_segura import leer_paquete_datos_vivo_seguro
        from api.rutas.radar import _unir_marcos

        _, paquete = leer_paquete_datos_vivo_seguro()
        datos_mtf_val = (
            _unir_marcos(paquete.get("tickers"), paquete.get("intra") or {}, paquete.get("diario") or {})
            if isinstance(paquete, dict)
            else {}
        )
        ss = {"ultimo_datos_mtf_raw": datos_mtf_val}
        ok_tk, motivo_tk = MarketDataService.validar_ticker(tk, session_state=ss)
        if not ok_tk:
            raise HTTPException(
                status_code=422,
                detail=f"⚠️ El ticker {tk} no es válido o no tiene datos recientes en mercado ({motivo_tk}).",
            )

    dir_norm = str(req.direccion or "LONG").strip().upper()
    if dir_norm not in ("LONG", "SHORT"):
        raise HTTPException(status_code=422, detail="La dirección debe ser 'LONG' o 'SHORT'.")
    sl_val = float(req.sl) if (req.sl is not None and float(req.sl) > 0.0) else None
    tp_val = float(req.tp) if (req.tp is not None and float(req.tp) > 0.0) else None

    from api.rutas.replay import leer_estado_replay_memoria

    en_rep_reg, rep_ts_reg, rep_fict_reg = leer_estado_replay_memoria()
    entrada_ts_eff = req.entrada_ts
    if en_rep_reg and rep_fict_reg and bool(req.ficticia) and not entrada_ts_eff and rep_ts_reg:
        entrada_ts_eff = rep_ts_reg
    ultima_vela = None if (en_rep_reg and bool(req.ficticia)) else _ultima_vela(tk)
    if str(req.origen or "") == "radar" and entrada_ts_eff and ultima_vela is not None:
        # Con el formulario abierto un rato llega la hora de cuando se cargó: entras ahora, no entonces.
        try:
            t_req = pd.Timestamp(entrada_ts_eff)
            t_req = t_req.tz_localize(TZ_NY) if t_req.tzinfo is None else t_req
            if t_req < ultima_vela:
                entrada_ts_eff = ultima_vela.isoformat()
        except (TypeError, ValueError):
            pass
    ts_precio = entrada_ts_eff
    if str(req.origen or "") == "radar" and entrada_ts_eff and not (en_rep_reg and bool(req.ficticia)):
        # Antes de abrir (o sin la primera vela del día) la última vela es de otro día: la operación es de hoy.
        ahora = pd.Timestamp(PositionManager.ahora_ny()).floor("s")
        try:
            t_ent = pd.Timestamp(entrada_ts_eff)
            t_ent = t_ent.tz_localize(TZ_NY) if t_ent.tzinfo is None else t_ent.tz_convert(TZ_NY)
            if t_ent.date() < ahora.date():
                entrada_ts_eff = ahora.isoformat()
        except (TypeError, ValueError):
            pass

    # Validar coherencia del precio de entrada contra el precio real de mercado (bloquea typos >50%, igual que Streamlit).
    try:
        from api.lectura_segura import leer_paquete_datos_vivo_seguro
        from api.rutas.radar import _unir_marcos

        _, paq_ref = leer_paquete_datos_vivo_seguro()
        datos_ref_raw = (
            _unir_marcos(paq_ref.get("tickers"), paq_ref.get("intra") or {}, paq_ref.get("diario") or {})
            if isinstance(paq_ref, dict)
            else {}
        )
        ref_mkt = MarketDataService.obtener_referencia_precio_fecha(
            tk, ts_precio or PositionManager.ahora_ny(), datos_mtf_raw=datos_ref_raw
        )
        if isinstance(ref_mkt, dict) and ref_mkt.get("precio_ref"):
            errs_px, _ = PositionManager.validar_coherencia_precio_mercado(
                precio_entrada=float(req.precio_entrada),
                precio_ref=float(ref_mkt["precio_ref"]),
                low_dia=ref_mkt.get("low"),
                high_dia=ref_mkt.get("high"),
                ticker=tk,
                fecha_txt=str(ref_mkt.get("fecha", "") or ""),
            )
            if errs_px:
                raise HTTPException(status_code=422, detail=errs_px[0])
    except HTTPException:
        raise
    except Exception:
        pass

    portafolio, marco_eff = "", str(req.marco or "5m").strip() or "5m"
    if req.portafolio_id:
        if req.promediar_pos_id:
            raise HTTPException(status_code=422, detail="Al promediar no se elige portafolio: es el que ya tenga la posición.")
        from api.rutas.portafolio_seguimiento import exigir_enlazable

        cual, marco_eff = exigir_enlazable(
            req.portafolio_id, tk, dir_norm, bool(req.ficticia), marco_eff, pares.ocupa(tk, req.precio_entrada, cantidad_eff)
        )
        portafolio = f" Es del portafolio {cual}."

    # 📊 Señal frente a resultado: lo que la app decía del activo en ese marco al entrar (una entrada antigua apuntada
    # a mano se queda sin ese dato: la señal de hoy no es la de entonces).
    contexto_entrada: dict = {}
    if not req.promediar_pos_id and _senal_de_ahora_vale(entrada_ts_eff, marco_eff, ultima_vela):
        contexto_entrada = _contexto_radar(tk, marco_eff)

    # «✅ Entré» confirma una compra ya hecha con las acciones justas para tu riesgo: unos centavos más cara no es un error.
    margen_riesgo = MARGEN_RIESGO_ENTRE if str(req.origen or "") == "basico" else 0.0
    try:
        with PositionManager.bloqueo_posiciones():
            if req.promediar_pos_id:
                destino = next((p for p in PositionManager.cargar_posiciones() if p["id"] == req.promediar_pos_id), None)
                if destino is not None and (destino["ticker"], destino["direccion"]) != (tk, dir_norm):
                    raise HTTPException(
                        status_code=422,
                        detail=f"No se puede promediar: la posición elegida es {destino['ticker']} "
                        f"({destino['direccion']}), no {tk} ({dir_norm}).",
                    )
                if destino is not None and req.tenia is not None and abs(float(destino["cantidad"]) - req.tenia) > pares.tolerancia_cantidad(tk):
                    raise HTTPException(
                        status_code=409,
                        detail=f"Tu operación de {tk} ha cambiado mientras confirmabas: ahora tienes "
                        f"{_cant(destino['cantidad'], tk)}. No se ha sumado nada; mira si esta compra ya estaba apuntada.",
                    )
                upd = PositionManager.anadir_a_posicion(
                    req.promediar_pos_id,
                    cantidad_extra=float(cantidad_eff),
                    precio_extra=float(req.precio_entrada),
                    nota_extra=req.nota,
                    params_riesgo=params_riesgo,
                    ignorar_limites_riesgo=bool(req.ignorar_limites_riesgo),
                    ts_referencia_iso=entrada_ts_eff,
                    parte_plan=req.parte_plan,
                    margen_riesgo=margen_riesgo,
                    # 🪜 Si la posición ya no espera partes, las de esta operación nueva se añaden a su plan.
                    plan_nuevo=_plan_entrada_req(req.plan_entrada, dir_norm, float(req.precio_entrada), sl_val, tk),
                    niveles=(sl_val, tp_val) if req.cambia_niveles else None,
                    comision=req.comision,
                )
                if upd is None:
                    raise HTTPException(status_code=404, detail="Posición abierta a promediar no encontrada.")
                pref_f = "🧪 [Ficticia] " if upd.get("ficticia") else ""
                msg = (
                    f"➕ {pref_f}Promediada posición {tk} ({dir_norm}): +{_cant(cantidad_eff, tk)} @ "
                    f"{_fmt_precio(req.precio_entrada, tk)} · Total: {_cant(upd['cantidad'], tk)} · "
                    f"Nuevo promedio: {_fmt_precio(upd['precio_entrada'], tk)}."
                )
                return sanear_respuesta({"posicion": upd, "promediada": True, "mensaje": msg})

            # Desde el Radar o «✅ Entré» no hay editor de condiciones: la posición lleva las de tu plantilla por defecto.
            condiciones, texto_cond = req.condiciones_cierre, ""
            if condiciones is None:
                plantilla = config_schema._parsear_condiciones_cierre_default(params.get("condiciones_cierre_default"))
                if plantilla["activa"] and not PositionManager.validar_condiciones_cierre(plantilla):
                    condiciones = plantilla
                    texto_cond = f" ⚡ Con tu cierre por condiciones: {resumir_condiciones_cierre(plantilla)}."

            nueva = PositionManager.abrir_posicion(
                ticker=tk,
                direccion=dir_norm,
                precio_entrada=float(req.precio_entrada),
                cantidad=float(cantidad_eff),
                sl=sl_val,
                tp=tp_val,
                marco=marco_eff,
                setup=str(req.setup or "-").strip() or "-",
                entrada_ts=entrada_ts_eff,
                nota=req.nota,
                condiciones_cierre=condiciones,
                params_riesgo=params_riesgo,
                ignorar_limites_riesgo=bool(req.ignorar_limites_riesgo),
                permitir_duplicado=bool(req.permitir_duplicado),
                horario_extendido=False,
                permitir_fuera_mercado=bool(req.permitir_fuera_mercado),
                ficticia=bool(req.ficticia),
                apalancamiento=apalancamiento,
                contexto_entrada=contexto_entrada,
                plan_entrada=_plan_entrada_req(req.plan_entrada, dir_norm, float(req.precio_entrada), sl_val, tk),
                contar_vela_de_entrada=bool(
                    str(req.origen or "") == "manual" and req.entrada_ts and not req.ficticia
                ),
                portafolio_id=req.portafolio_id,
                margen_riesgo=margen_riesgo,
                salida_por_partes=(
                    bool(params.get("salida_por_partes", True)) if req.salida_por_partes is None else req.salida_por_partes
                ),
                comision=req.comision,
            )
    except (FueraDeMercado, LimiteDeRiesgo) as exc:
        # `X-Motivo`: la web puede preguntar y repetirla con su permiso.
        motivo = "riesgo" if isinstance(exc, LimiteDeRiesgo) else "fuera_mercado"
        raise HTTPException(status_code=422, detail=str(exc), headers={"X-Motivo": motivo}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if str(req.origen or "") == "basico":
        _marcar_senal_operada(tk, str(req.marco or "5m"), dir_norm)

    pref_tag = "🧪 Posición FICTICIA" if nueva.get("ficticia") else "📌 Posición"
    msg = (
        f"{pref_tag} {tk} ({dir_norm}) abierta: {_cant(cantidad_eff, tk)} @ {_fmt_precio(req.precio_entrada, tk)} "
        f"(SL {_fmt_precio(sl_val, tk)} · TP {_fmt_precio(tp_val, tk)}).{portafolio}{texto_cond}"
    )
    return sanear_respuesta({"posicion": nueva, "promediada": False, "mensaje": msg})


@router.post("/posiciones/cerrar-eod", dependencies=[Depends(_exigir_origen_local)])
def cerrar_masivo_eod(req: CerrarEodRequest, request: Request) -> dict:
    """Cierre masivo Flat EOD a precio de mercado actual (requiere confirmación explícita)."""
    _exigir_origen_local(request)
    if not req.confirmar:
        raise HTTPException(status_code=422, detail="Debes confirmar el cierre masivo antes de ejecutarlo.")
    motivo = str(req.motivo_cierre or "Cierre EOD").strip() or "Cierre EOD"
    params, foto = _cargar_params_y_foto()
    with PositionManager.bloqueo_posiciones():
        todas = PositionManager.cargar_posiciones()
        evs, _, _, _, en_replay, _, replay_ts_iso = _evaluar_contexto(todas, params, foto)
        solo_fict_eff = True if en_replay else req.solo_ficticias
        if solo_fict_eff is not None:
            evs = [ev for ev in evs if bool(ev.get("ficticia", False)) == bool(solo_fict_eff)]
        salida_ts_eod = (
            replay_ts_iso
            if (en_replay and replay_ts_iso)
            else datetime.now(TZ_NY).replace(microsecond=0).isoformat()
        )
        res = PositionManager.cerrar_todas_posiciones_abiertas(
            evs,
            motivo_cierre=motivo,
            salida_ts=salida_ts_eod,
            nota=req.nota,
            solo_con_precio_mercado=True,
            solo_ficticias=solo_fict_eff,
            salvo_portafolios={p["portafolio_id"] for p in capturas_portafolio.sin_huerfanas(todas) if p.get("portafolio_id")},
            comision_cierre=req.comision_cierre,
        )
        txt_capital = _sumar_al_capital(res.get("cerradas") or [])
    n_c = int(res.get("n_cerradas", 0))
    n_o = int(res.get("n_omitidas", 0))
    pnl_c = float(res.get("pnl_total_usd", 0.0))
    if n_c > 0:
        suf_om = (
            f" · Omitidas sin precio: {', '.join(o['ticker'] for o in res['omitidas'])}" if n_o > 0 else ""
        )
        msg = (
            f"🧹 Cierre masivo ({motivo}): cerradas {n_c} posición(es) · "
            f"PnL neto realizado: {_fmt_signed_usd(pnl_c)}{suf_om}{txt_capital}."
        )
    else:
        msg = "⚠️ No se pudo cerrar ninguna posición abierta por falta de precio de mercado actual."
    return sanear_respuesta({**res, "mensaje": msg})


class UnirPosicionesRequest(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=200)


@router.post("/posiciones/abiertas/unir", dependencies=[Depends(_exigir_origen_local)])
def unir_abiertas(req: UnirPosicionesRequest, request: Request) -> dict:
    """🔗 Une en una sola, con su precio medio, varias posiciones abiertas del mismo activo y dirección."""
    _exigir_origen_local(request)
    try:
        r = PositionManager.unir_posiciones(req.ids)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    p = r["posicion"]
    return sanear_respuesta(
        {
            "posicion": p,
            "mensaje": f"🔗 Uniste {r['unidas']} posiciones de {p['ticker']}: ahora es una de {_cant(p['cantidad'], p['ticker'])} a {_fmt_precio(p['precio_entrada'], p['ticker'])} de media.",
        }
    )


@router.post("/posiciones/abiertas/eliminar", dependencies=[Depends(_exigir_origen_local)])
def eliminar_abiertas_lote(req: EliminarLoteRequest, request: Request) -> dict:
    """Elimina en lote posiciones abiertas seleccionadas (requiere confirmación)."""
    _exigir_origen_local(request)
    if not req.confirmar:
        raise HTTPException(status_code=422, detail="Debes confirmar antes de borrar posiciones abiertas.")
    ids = [str(i).strip() for i in req.ids if str(i).strip()]
    if not ids:
        raise HTTPException(status_code=422, detail="Selecciona al menos una posición abierta.")
    from api.rutas.portafolio_seguimiento import le_queda

    with PositionManager.bloqueo_posiciones():
        todas = PositionManager.cargar_posiciones()
        abiertas = [p for p in todas if p["estado"] == "ABIERTA"]
        borradas = [p for p in abiertas if p["id"] in ids]
        siguen = [p for p in abiertas if p["id"] not in ids]
        if borradas:
            # Antes de borrar: si no se pudieran guardar, no se borra nada.
            quedan = [p for p in todas if p not in borradas]
            suyos = {p.get("portafolio_id") for p in borradas}
            libres = {c["id"]: le_queda(c, quedan) for c in capturas_portafolio.listar() if c["id"] in suyos}
            posiciones_borradas.recordar(borradas, siguen, {k: v for k, v in libres.items() if v is not None})
        n_del = PositionManager.eliminar_posiciones_abiertas(ids)
    if not n_del:
        return {"eliminadas": 0, "mensaje": "Esas posiciones ya no estaban abiertas."}
    return {
        "eliminadas": n_del,
        "deshacer": True,
        "mensaje": f"🗑️ Borraste {posiciones_borradas.texto(borradas)}.",
    }


@router.post("/posiciones/abiertas/deshacer-borrado", dependencies=[Depends(_exigir_origen_local)])
def deshacer_borrado_abiertas(request: Request) -> dict:
    """↩️ Devuelve las posiciones abiertas del último borrado tal como estaban, con su portafolio, su nota y su plan."""
    _exigir_origen_local(request)
    from api.rutas.portafolio_seguimiento import le_queda

    with PositionManager.bloqueo_posiciones():
        todas = PositionManager.cargar_posiciones()
        borrado = posiciones_borradas.ultimo(todas)
        if borrado is None:
            raise HTTPException(status_code=404, detail="No hay ninguna posición borrada que recuperar.")
        vuelven = borrado["posiciones"]
        avisos: list[str] = []
        # Si mientras tanto ese dinero del portafolio se usó en otra cosa, vuelve sin él: no puede pasar de su capital.
        for c in capturas_portafolio.listar():
            suyas = [p for p in vuelven if p.get("portafolio_id") == c["id"]]
            queda = le_queda(c, todas) if suyas else None
            if queda is None or queda >= borrado.get("libres", {}).get(c["id"], float("inf")) - 0.01:
                continue
            if sum(pares.ocupa_posicion(p) for p in suyas) > queda * 1.01 + 0.01:
                vuelven = [{**p, "portafolio_id": ""} if p in suyas else p for p in vuelven]
                tks = ", ".join(dict.fromkeys(p["ticker"] for p in suyas))
                avisos.append(f"{tks} ya no cabe en el capital de {capturas_portafolio.etiqueta(c)} y vuelve sin portafolio.")
        nuevas = {(p["ticker"], p["direccion"], bool(p.get("ficticia"))) for p in todas if p["estado"] == "ABIERTA" and p["id"] not in borrado["siguen"]}
        repetidas = [p["ticker"] for p in vuelven if (p["ticker"], p["direccion"], bool(p.get("ficticia"))) in nuevas]
        if repetidas:
            avisos.append(f"Ahora {', '.join(dict.fromkeys(repetidas))} sale dos veces: si la volviste a apuntar, borra la nueva.")
        PositionManager.recuperar_posiciones(vuelven)
        # Uno cerrado no puede tener nada abierto.
        for c in capturas_portafolio.reabrir(*(p["portafolio_id"] for p in vuelven if p.get("portafolio_id"))):
            avisos.append(f"{capturas_portafolio.etiqueta(c)} estaba cerrado y vuelve a estar abierto.")
    texto = posiciones_borradas.texto(vuelven)
    return {
        "aviso": bool(avisos),
        "mensaje": f"↩️ Recuperaste {texto}." + "".join(f" ⚠️ {a}" for a in avisos),
    }


@router.post("/posiciones/cerradas/eliminar", dependencies=[Depends(_exigir_origen_local)])
def eliminar_cerradas_lote(req: EliminarCerradasRequest, request: Request) -> dict:
    """Elimina en lote operaciones cerradas del Diario (requiere confirmación)."""
    _exigir_origen_local(request)
    if not req.confirmar:
        raise HTTPException(status_code=422, detail="Debes confirmar antes de eliminar operaciones cerradas.")
    ids = [str(i).strip() for i in req.ids if str(i).strip()]
    if not ids:
        raise HTTPException(status_code=422, detail="Selecciona al menos una operación cerrada.")
    try:
        # 🧠 Lo que ganaron o perdieron para su portafolio guardado no se borra con ellas.
        capturas_portafolio.recordar([p for p in PositionManager.cargar_posiciones() if p.get("id") in set(ids)])
    except (sqlite3.Error, OSError) as exc:
        raise HTTPException(status_code=500, detail="No se pudo guardar lo que ganaron para su portafolio: no se borró nada.") from exc
    try:
        n_del, capital = capital_cuenta.eliminar_cerradas(ids, restar=req.restar_capital)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "eliminadas": n_del,
        "mensaje": f"🧹 Se eliminaron {n_del} operación(es) cerrada(s) del diario."
        + (f" 💰 Tu capital: ${capital:,.2f}." if capital is not None else ""),
    }


@router.patch("/posiciones/cerradas/{pos_id}", dependencies=[Depends(_exigir_origen_local)])
def editar_posicion_cerrada(pos_id: str, req: EditarPosicionCerradaRequest, request: Request) -> dict:
    """Edita motivo de cierre, nota, precios de entrada y de salida y/o capital al cerrar de una operación cerrada del Diario.

    La entrada se corrige también en las demás ventas de la misma posición que llevaban el mismo precio."""
    _exigir_origen_local(request)
    comisiones = req.comision is not None or req.comision_cierre is not None
    if all(v is None for v in (req.motivo_cierre, req.nota, req.precio_entrada, req.precio_salida, req.capital_cierre, req.salida_ts, req.apalancamiento)) and not comisiones:
        raise HTTPException(status_code=422, detail="Nada que actualizar.")
    _exigir_valores_razonables(nota=req.nota)
    capital_nuevo, tambien = None, []

    def _la_cerrada(posiciones: list[dict]) -> dict:
        obj = next((p for p in posiciones if p["id"] == pos_id), None)
        if obj is None or str(obj.get("estado", "")).upper() != "CERRADA":
            raise HTTPException(status_code=404, detail="Operación cerrada no encontrada.")
        return obj

    for precio, cuando, operacion in ((req.precio_salida, "salida_ts", "salida"), (req.precio_entrada, "entrada_ts", "entrada")):
        if precio is not None and precio > 0:
            # Antes del bloqueo: puede tener que descargar el precio de ese día.
            obj = _la_cerrada(PositionManager.cargar_posiciones())
            ts_precio = req.salida_ts if cuando == "salida_ts" and req.salida_ts else obj.get(cuando)
            error = _error_precio_salida(obj, precio, ts_precio, descargar=True, operacion=operacion)
            if error:
                raise HTTPException(status_code=422, detail=error)
    with PositionManager.bloqueo_posiciones():
        como_estaban = PositionManager.cargar_posiciones()
        capital_antes = capital_cuenta.capital_actual()
        obj = _la_cerrada(como_estaban)
        try:
            # 📅 Primero la hora: el cierre pasa a su sitio y se recalcula el capital que guardó cada uno.
            if req.salida_ts:
                params, _ = _cargar_params_y_foto()
                movida = PositionManager.cambiar_salida_ts(pos_id, req.salida_ts, horario_extendido=bool(params.get("horario_extendido", False)))
                if movida is not None:
                    capital_cuenta.al_mover_cierre(pos_id, movida["salida_ts"])
            if req.apalancamiento is not None:
                PositionManager.cambiar_apalancamiento(pos_id, req.apalancamiento)
            if req.capital_cierre is not None:
                capital_nuevo = capital_cuenta.corregir_capital(pos_id, req.capital_cierre)
            upd = PositionManager.actualizar_posicion_cerrada(
                pos_id,
                motivo_cierre=req.motivo_cierre,
                nota=req.nota,
                precio_salida=req.precio_salida,
                comision=req.comision,
                comision_cierre=req.comision_cierre,
            )
            if req.precio_salida is not None or comisiones:
                tras_precio = capital_cuenta.al_corregir_resultado(pos_id, obj.get("pnl_usd_realizado"))
                capital_nuevo = capital_nuevo if tras_precio is None else tras_precio
            if req.precio_entrada is not None:
                if req.precio_entrada <= 0:
                    raise ValueError("El precio de entrada debe ser mayor a 0.")
                raiz = str(obj.get("posicion_origen_id") or pos_id)
                tambien, tras_precio = _corregir_entrada_de_ventas(raiz, float(obj["precio_entrada"]), float(req.precio_entrada))
                capital_nuevo = capital_nuevo if tras_precio is None else tras_precio
        except ValueError as exc:
            capital_cuenta.como_estaba(como_estaban, capital_antes)
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if upd is None:
        raise HTTPException(status_code=404, detail="Operación cerrada no encontrada.")
    upd = next((p for p in PositionManager.cargar_posiciones() if p["id"] == pos_id), upd)
    if obj.get("portafolio_id") and (req.precio_entrada is not None or req.precio_salida is not None or comisiones):
        from api.rutas.portafolio_seguimiento import refotografiar

        # 🏁 Si su portafolio está cerrado, su resultado guardado recoge la corrección.
        refotografiar(str(obj["portafolio_id"]))
    txt_capital = f" 💰 Tu capital: ${capital_nuevo:,.2f}." if capital_nuevo is not None else ""
    if len(tambien) > 1:
        txt_capital = f" La entrada se corrigió en las {len(tambien)} ventas de esa posición.{txt_capital}"
    return sanear_respuesta(
        {
            "posicion": upd,
            "detalle": _detalle_cerrada(upd, etiquetas_selector_cerradas([upd])),
            "mensaje": f"💾 Registro cerrado de {upd['ticker']} actualizado ({upd.get('motivo_cierre', '-')}).{txt_capital}",
        }
    )


@router.post("/posiciones/cerradas/rellenar-capital", dependencies=[Depends(_exigir_origen_local)])
def rellenar_capital(req: RellenarCapitalRequest, request: Request) -> dict:
    """💰 Una sola vez: deduce el capital de los cierres anteriores a que la app lo guardara."""
    _exigir_origen_local(request)
    try:
        n, capital = capital_cuenta.rellenar(req.incluye_ultimo)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "rellenadas": n,
        "capital": capital,
        "mensaje": f"💰 Listo: {n} cierre(s) con su capital. Tu capital: ${capital:,.2f}.",
    }


@router.patch("/posiciones/{pos_id}", dependencies=[Depends(_exigir_origen_local)])
def editar_posicion_abierta(pos_id: str, req: EditarPosicionAbiertaRequest, request: Request) -> dict:
    """Edita entrada, SL, TP, cantidad, nota, condiciones de cierre y portafolio de una posición abierta."""
    _exigir_origen_local(request)
    campos = req.model_fields_set
    if not campos:
        raise HTTPException(status_code=422, detail="Nada que actualizar.")
    suyo = next((p for p in PositionManager.cargar_posiciones() if p.get("id") == pos_id), {}) if req.cantidad is not None else {}
    _exigir_valores_razonables(req.cantidad, req.nota, str(suyo.get("ticker") or ""))
    params, _ = _cargar_params_y_foto()
    sl_cfg = _riesgo_desde_params(params)
    params_riesgo = {**params, **sl_cfg}

    kwargs: dict[str, Any] = {
        "params_riesgo": params_riesgo,
        "ignorar_limites_riesgo": bool(req.ignorar_limites_riesgo),
        "ts_referencia_iso": req.ts_referencia,
        "precio_actual_ref": req.precio_actual_ref,
        "corrige_sl_inicial": req.corrige_sl_inicial,
    }
    if "precio_entrada" in campos and req.precio_entrada is not None:
        kwargs["precio_entrada"] = float(req.precio_entrada)
    if "sl" in campos:
        kwargs["sl"] = float(req.sl) if (req.sl is not None and float(req.sl) > 0.0) else None
    if "tp" in campos:
        kwargs["tp"] = float(req.tp) if (req.tp is not None and float(req.tp) > 0.0) else None
    if "cantidad" in campos and req.cantidad is not None:
        kwargs["cantidad"] = float(req.cantidad)
    if "nota" in campos and req.nota is not None:
        kwargs["nota"] = req.nota
    if "en_breakeven" in campos and req.en_breakeven is not None:
        kwargs["en_breakeven"] = bool(req.en_breakeven)
    if "condiciones_cierre" in campos:
        kwargs["condiciones_cierre"] = req.condiciones_cierre
    if "comision" in campos:
        kwargs["comision"] = float(req.comision or 0.0)

    try:
        with PositionManager.bloqueo_posiciones():
            existentes = PositionManager.cargar_posiciones()
            obj = next((p for p in existentes if p["id"] == pos_id), None)
            if obj is None or str(obj.get("estado", "")).upper() != "ABIERTA":
                raise HTTPException(status_code=404, detail="Posición abierta no encontrada.")
            if "cantidad" in kwargs:
                _exigir_misma_cantidad(obj, req.tenia, "No se ha guardado nada; revísalo y vuelve a intentarlo.")
            enlazar = "portafolio_id" in campos and (req.portafolio_id or None) != obj.get("portafolio_id")
            portafolio, marco_eff = "", str(obj.get("marco") or "5m")
            if enlazar and req.portafolio_id:
                if float(req.apalancamiento or obj.get("apalancamiento") or 1.0) > 1.0:
                    raise HTTPException(status_code=422, detail="Las posiciones de un portafolio guardado van sin apalancamiento.")
                # Antes de tocar nada: si no puede ser de ese portafolio, tampoco se cambia lo demás.
                from api.rutas.portafolio_seguimiento import exigir_enlazable

                coste = pares.ocupa_posicion({**obj, "apalancamiento": req.apalancamiento or obj.get("apalancamiento"), **{k: kwargs[k] for k in ("precio_entrada", "cantidad") if k in kwargs}})
                cual, marco_eff = exigir_enlazable(
                    req.portafolio_id, obj["ticker"], obj["direccion"], bool(obj.get("ficticia")), marco_eff, coste
                )
                portafolio = f" Es del portafolio {cual}."
            elif enlazar:
                portafolio = " Ya no es de ningún portafolio."
            if "precio_entrada" in kwargs and abs(float(kwargs["precio_entrada"]) - float(obj.get("precio_entrada") or 0.0)) > pares.tolerancia(obj["precio_entrada"], obj["ticker"]):
                try:
                    from api.lectura_segura import leer_paquete_datos_vivo_seguro
                    from api.rutas.radar import _unir_marcos

                    _, paq_ed = leer_paquete_datos_vivo_seguro()
                    datos_ed_raw = (
                        _unir_marcos(paq_ed.get("tickers"), paq_ed.get("intra") or {}, paq_ed.get("diario") or {})
                        if isinstance(paq_ed, dict)
                        else {}
                    )
                    ref_ed = MarketDataService.obtener_referencia_precio_fecha(
                        str(obj.get("ticker", "")).upper(),
                        obj.get("entrada_ts"),
                        datos_mtf_raw=datos_ed_raw,
                    )
                    if isinstance(ref_ed, dict) and ref_ed.get("precio_ref"):
                        errs_px_ed, _ = PositionManager.validar_coherencia_precio_mercado(
                            precio_entrada=float(kwargs["precio_entrada"]),
                            precio_ref=float(ref_ed["precio_ref"]),
                            low_dia=ref_ed.get("low"),
                            high_dia=ref_ed.get("high"),
                            ticker=str(obj.get("ticker", "")).upper(),
                            fecha_txt=str(ref_ed.get("fecha", "") or ""),
                        )
                        if errs_px_ed:
                            raise ValueError(errs_px_ed[0])
                except ValueError:
                    raise
                except Exception:
                    pass
            capital_antes, ventas = capital_cuenta.capital_actual(), ""
            # Primero la hora: si no vale, no se cambia nada más.
            if "entrada_ts" in campos and req.entrada_ts:
                PositionManager.cambiar_entrada_ts(pos_id, req.entrada_ts, horario_extendido=bool(params.get("horario_extendido", False)))
            try:
                if req.apalancamiento is not None:
                    # Antes que lo demás: los límites de riesgo se miden con el margen corregido.
                    if enlazar and not req.portafolio_id:
                        PositionManager.enlazar_portafolio(pos_id, None, marco=marco_eff)
                    PositionManager.cambiar_apalancamiento(pos_id, req.apalancamiento)
                upd = PositionManager.actualizar_posicion(pos_id, **kwargs)
            except ValueError:
                # Si lo demás no vale, ni la hora ni el apalancamiento se quedan cambiados.
                PositionManager.guardar_posiciones(existentes)
                raise
            previo = float(obj["precio_entrada"])
            if upd is not None and abs(float(upd["precio_entrada"]) - previo) > pares.tolerancia(previo, obj["ticker"]):
                try:
                    corregidas, capital_nuevo = _corregir_entrada_de_ventas(pos_id, previo, float(upd["precio_entrada"]))
                except ValueError:
                    capital_cuenta.como_estaba(existentes, capital_antes)
                    raise
                ventas = _txt_ventas_corregidas(corregidas, capital_nuevo, existentes, pos_id)
            if enlazar and upd is not None:
                PositionManager.enlazar_portafolio(pos_id, req.portafolio_id or None, marco=marco_eff)
                upd = next((p for p in PositionManager.cargar_posiciones() if p["id"] == pos_id), upd)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if upd is None:
        raise HTTPException(status_code=404, detail="Posición abierta no encontrada.")
    return sanear_respuesta({"posicion": upd, "mensaje": f"💾 Posición {upd['ticker']} actualizada.{portafolio}{ventas}"})


@router.post("/posiciones/{pos_id}/cerrar", dependencies=[Depends(_exigir_origen_local)])
def cerrar_posicion(pos_id: str, req: CerrarPosicionRequest, request: Request) -> dict:
    """Cierra total o parcialmente una posición abierta (desde una alerta o desde el panel Gestionar)."""
    _exigir_origen_local(request)
    _exigir_valores_razonables(nota=req.nota)
    try:
        with PositionManager.bloqueo_posiciones():
            existentes = PositionManager.cargar_posiciones()
            obj = next((p for p in existentes if p["id"] == pos_id), None)
            if obj is None or str(obj.get("estado", "")).upper() != "ABIERTA":
                raise HTTPException(status_code=404, detail="Posición abierta no encontrada.")
            _exigir_misma_cantidad(obj, req.tenia, "No se ha cerrado nada; mira si esta venta ya está apuntada.")
            salida_ts_cierre = req.salida_ts
            if not salida_ts_cierre and bool(obj.get("ficticia", False)):
                from api.rutas.replay import leer_estado_replay_memoria

                en_rep_c, rep_ts_c, _ = leer_estado_replay_memoria()
                if en_rep_c and rep_ts_c:
                    salida_ts_cierre = rep_ts_c
            error = _error_precio_salida(obj, req.precio_salida, salida_ts_cierre)
            if error:
                raise ValueError(error)
            cerr = PositionManager.cerrar_posicion(
                pos_id,
                precio_salida=float(req.precio_salida),
                motivo_cierre=req.motivo_cierre,
                salida_ts=salida_ts_cierre,
                nota=req.nota,
                cantidad_cerrar=req.cantidad_cerrar,
                comision_cierre=req.comision_cierre,
            )
            txt_capital = _sumar_al_capital([cerr]) if cerr is not None else ""
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if cerr is None:
        raise HTTPException(status_code=404, detail="Posición abierta no encontrada.")
    pref_f = "🧪 [Ficticia] " if cerr.get("ficticia") else ""
    if cerr.get("es_parcial"):
        msg = (
            f"✂️ {pref_f}Cierre parcial en {cerr['ticker']}: cerradas {_cant(cerr.get('cantidad'), cerr['ticker'])} "
            f"a {_fmt_precio(req.precio_salida, cerr['ticker'])} ({cerr.get('motivo_cierre')}) · "
            f"PnL parcial: {_fmt_signed_usd(cerr.get('pnl_usd_realizado'))} ({_fmt_r(cerr.get('r_realizado'))}) · "
            f"Quedan {_cant(cerr.get('cantidad_restante'), cerr['ticker'])} abiertas{txt_capital}."
        )
    else:
        msg = (
            f"✅ {pref_f}Posición {cerr['ticker']} cerrada por {cerr.get('motivo_cierre')} a "
            f"{_fmt_precio(req.precio_salida, cerr['ticker'])} "
            f"(PnL: {_fmt_signed_usd(cerr.get('pnl_usd_realizado'))} · {_fmt_r(cerr.get('r_realizado'))}){txt_capital}."
        )
    return sanear_respuesta({"cerrada": cerr, "mensaje": msg})


@router.post("/posiciones/{pos_id}/ignorar-alerta", dependencies=[Depends(_exigir_origen_local)])
def ignorar_alerta_posicion(pos_id: str, req: IgnorarAlertaRequest, request: Request) -> dict:
    """Ignora un toque previo de SL/TP o la alerta de condición en la vela actual."""
    _exigir_origen_local(request)
    nivel = str(req.nivel or "AMBOS").strip().upper()
    if nivel not in ("SL", "TP", "AMBOS", "CONDICION"):
        raise HTTPException(status_code=422, detail="Nivel inválido (usa SL, TP, AMBOS o CONDICION).")
    with PositionManager.bloqueo_posiciones():
        existentes = PositionManager.cargar_posiciones()
        obj = next((p for p in existentes if p["id"] == pos_id), None)
        if obj is None or str(obj.get("estado", "")).upper() != "ABIERTA":
            raise HTTPException(status_code=404, detail="Posición abierta no encontrada.")
        if nivel == "CONDICION":
            upd = PositionManager.ignorar_condicion_cierre(pos_id, hasta_ts_iso=req.hasta_ts)
            msg = f"👁️ Alerta de condición en {obj['ticker']} quitada hasta la siguiente vela de su marco. Volverá a salir si se sigue cumpliendo."
        else:
            upd = PositionManager.ignorar_toque_nivel(pos_id, nivel=nivel, hasta_ts_iso=req.hasta_ts)
            msg = f"👁️ Toque previo de {obj['ticker']} ignorado. Se vigilarán solo las velas nuevas posteriores."
    return sanear_respuesta({"posicion": upd, "mensaje": msg})


@router.post("/posiciones/{pos_id}/breakeven", dependencies=[Depends(_exigir_origen_local)])
def mover_a_breakeven(pos_id: str, req: BreakevenRequest, request: Request) -> dict:
    """Mueve el Stop Loss de una posición abierta exactamente a su precio de entrada."""
    _exigir_origen_local(request)
    try:
        with PositionManager.bloqueo_posiciones():
            upd = PositionManager.mover_sl_breakeven(pos_id, ts_referencia_iso=req.ts_referencia)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if upd is None:
        raise HTTPException(status_code=404, detail="Posición abierta no encontrada.")
    return sanear_respuesta(
        {
            "posicion": upd,
            "mensaje": f"🛡️ SL de {upd['ticker']} movido a Breakeven ({_fmt_precio(upd['precio_entrada'], upd['ticker'])}).",
        }
    )


@router.post("/posiciones/{pos_id}/trailing-sl", dependencies=[Depends(_exigir_origen_local)])
def aplicar_trailing_sl(pos_id: str, req: TrailingSlRequest, request: Request) -> dict:
    """Aplica un nuevo nivel de Trailing Stop Loss a favor."""
    _exigir_origen_local(request)
    try:
        with PositionManager.bloqueo_posiciones():
            upd = PositionManager.aplicar_trailing_sl(
                pos_id,
                nuevo_sl=float(req.nuevo_sl),
                precio_actual_ref=req.precio_actual_ref,
                ts_referencia_iso=req.ts_referencia,
            )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if upd is None:
        raise HTTPException(status_code=404, detail="Posición abierta no encontrada.")
    return sanear_respuesta(
        {
            "posicion": upd,
            "mensaje": f"📈 Trailing SL de {upd['ticker']} movido a {_fmt_precio(upd['sl'], upd['ticker'])}.",
        }
    )


class PlantillaCondicionesRequest(BaseModel):
    condiciones: dict = Field(default_factory=dict)


@router.put("/posiciones/plantilla-condiciones", dependencies=[Depends(_exigir_origen_local)])
def guardar_plantilla_condiciones(req: PlantillaCondicionesRequest, request: Request) -> dict:
    """⭐ Guarda (o 🚫 desactiva) la plantilla por defecto de condiciones de cierre, como en Streamlit.

    Solo escribe `condiciones_cierre_default` y avisa a Streamlit para que la recargue sin pisar otros ajustes.
    """
    _exigir_origen_local(request)
    from nucleo import config_escritura

    cond = normalizar_condiciones_cierre(req.condiciones)
    errores = PositionManager.validar_condiciones_cierre(cond)
    if errores:
        raise HTTPException(status_code=422, detail=" ".join(errores))
    # Mismo lock que el resto de escrituras de user_config.csv y de la foto del motor.
    with config_escritura._LOCK:
        config_persistencia.guardar_claves({"condiciones_cierre_default": dict(cond)})
        foto = motor_estado.leer_foto_config()
        if isinstance(foto, dict) and isinstance(foto.get("params"), dict):
            # La vista de posiciones lee la foto compartida: sin Streamlit abierto nadie más la pondría al día.
            foto = {**foto, "params": {**foto["params"], "condiciones_cierre_default": dict(cond)}}
            motor_estado.guardar_foto_config(foto)
    try:
        motor_estado.marcar_config_externa("api")
    except Exception:
        pass
    if cond.get("activa"):
        mensaje = "⭐ Plantilla de condiciones de cierre guardada por defecto (también disponible en 🧩 Chunckies)."
    else:
        mensaje = "🚫 Plantilla por defecto de condiciones de cierre desactivada."
    return sanear_respuesta({"condiciones": cond, "resumen": resumir_condiciones_cierre(cond), "mensaje": mensaje})
