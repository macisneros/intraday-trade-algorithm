"""🤖 Contexto Macro automático: el régimen del mercado sale de SPY, QQQ y el VIX, sin Streamlit.

Con la escena «Automático» de 🌐 Contexto Macro no hace falta elegir a mano «Mercado alcista» o
«Mercado defensivo»: en cada evaluación se mira cómo va el mercado y se fija el entorno y la dirección.

Reglas (transparentes y sin fuga de futuro: solo velas ya publicadas o, en Replay, las recortadas):
- Por índice (SPY y, si está en el Radar, QQQ) se suman 3 puntos a favor o en contra: cierre de ayer por
  encima/debajo de su media de 20 días, media de 20 días subiendo/bajando (frente a 5 sesiones antes) y
  movimiento de hoy de más de ±0,4 % frente al cierre de ayer. Se promedia entre los índices.
- **Volatilidad alta** si el VIX cerró ayer en 25 o más, o si el rango de hoy de SPY ya supera 1,5 veces su
  ATR diario de 14 sesiones → entorno defensivo (dirección bajista si además la tendencia es bajista).
- **Tendencia alcista** con +2 puntos o más → apetito de riesgo y dirección alcista.
- **Tendencia bajista** con −2 o menos → entorno defensivo y dirección bajista.
- **Rango** en el resto → día normal, sin dirección.

El VIX (`^VIX`, diario de 1 año) se descarga en segundo plano una vez al día solo en la app real y el motor
(`habilitar_descarga`), y se guarda en `<carpeta del motor>/vix_diario.json`; las pruebas nunca salen a la red.
Sin VIX, la volatilidad se juzga solo por el rango de SPY.
"""
from __future__ import annotations

import json
import threading
import time

import pandas as pd

from escritura_atomica import escribir_texto_atomico
from nucleo import motor_estado

ESCENA_AUTOMATICA = "Automático"
_TZ_NY = "America/New_York"
_NOMBRE_ARCHIVO = "vix_diario.json"
_ESPERA_REINTENTO_S = 30 * 60

UMBRAL_MOVIMIENTO_PCT = 0.4
UMBRAL_PUNTOS = 2.0
VIX_ALTO = 25.0
VIX_MAX_DIAS = 7  # un cierre más viejo (la app llevaba días sin abrirse y aún no se ha descargado) no dice nada de hoy
RANGO_ATR_ALTO = 1.5

REGIMENES = {
    "TENDENCIA_ALCISTA": ("RIESGO_ON", "ALCISTA", "📈 Día de tendencia alcista"),
    "TENDENCIA_BAJISTA": ("RIESGO_OFF", "BAJISTA", "📉 Día de tendencia bajista"),
    "RANGO": ("NORMAL", "NEUTRAL", "↔️ Día de rango"),
    "VOLATILIDAD_ALTA": ("RIESGO_OFF", "NEUTRAL", "🌪️ Volatilidad alta"),
}

_LOCK = threading.Lock()
_ultimo: dict | None = None
_vix: dict = {}
_vix_en_curso = False
_vix_ultimo_intento = 0.0
_descarga_habilitada = False


def habilitar_descarga(activa: bool = True) -> None:
    global _descarga_habilitada
    _descarga_habilitada = bool(activa)


def es_automatica(params: dict | None) -> bool:
    return str((params or {}).get("escena_macro", "")).strip() == ESCENA_AUTOMATICA


# ── VIX diario en caché ────────────────────────────────────────────────────────────────────────────────────
def _ruta_vix():
    return motor_estado.carpeta_motor() / _NOMBRE_ARCHIVO


def _hoy_ny() -> str:
    return pd.Timestamp.now(tz=_TZ_NY).date().isoformat()


def _cargar_vix() -> dict:
    """{"fecha_descarga": "YYYY-MM-DD", "cierres": {"YYYY-MM-DD": float}} desde memoria o disco."""
    global _vix
    with _LOCK:
        if _vix:
            return _vix
    try:
        datos = json.loads(_ruta_vix().read_text(encoding="utf-8"))
        if isinstance(datos, dict) and isinstance(datos.get("cierres"), dict):
            with _LOCK:
                _vix = datos
            return datos
    except Exception:
        pass
    return {}


def _descargar_vix() -> None:
    global _vix, _vix_en_curso, _vix_ultimo_intento
    exito = False
    try:
        import yfinance as yf

        df = yf.download("^VIX", period="1y", interval="1d", progress=False, auto_adjust=False, threads=False)
        if isinstance(df, pd.DataFrame) and not df.empty:
            cierre = df["Close"]
            if isinstance(cierre, pd.DataFrame):
                cierre = cierre.iloc[:, 0]
            cierres = {
                pd.Timestamp(i).date().isoformat(): round(float(v), 2)
                for i, v in cierre.dropna().items()
            }
            if cierres:
                datos = {"fecha_descarga": _hoy_ny(), "cierres": cierres}
                with _LOCK:
                    _vix = datos
                ruta = _ruta_vix()
                ruta.parent.mkdir(parents=True, exist_ok=True)
                escribir_texto_atomico(str(ruta), json.dumps(datos, ensure_ascii=False, sort_keys=True))
                exito = True
    except Exception:
        pass
    finally:
        with _LOCK:
            _vix_en_curso = False
            if exito:
                _vix_ultimo_intento = 0.0


def _pedir_vix_si_falta() -> None:
    global _vix_en_curso, _vix_ultimo_intento
    if not _descarga_habilitada:
        return
    if _cargar_vix().get("fecha_descarga") == _hoy_ny():
        return
    with _LOCK:
        if _vix_en_curso or (_vix_ultimo_intento > 0 and time.time() - _vix_ultimo_intento < _ESPERA_REINTENTO_S):
            return
        _vix_en_curso = True
        _vix_ultimo_intento = time.time()
    threading.Thread(target=_descargar_vix, name="vix-diario", daemon=True).start()


def vix_cierre_anterior(fecha_iso: str) -> tuple[float | None, str]:
    """(cierre del VIX de la última sesión anterior a `fecha_iso`, su fecha) o (None, "")."""
    cierres = _cargar_vix().get("cierres") or {}
    desde = (pd.Timestamp(fecha_iso) - pd.Timedelta(days=VIX_MAX_DIAS)).date().isoformat()
    previas = sorted(f for f in cierres if desde <= f < fecha_iso)
    if not previas:
        return None, ""
    return float(cierres[previas[-1]]), previas[-1]


# ── Detección del régimen ──────────────────────────────────────────────────────────────────────────────────
def _marco(datos_mtf: dict, ticker: str, marco: str) -> pd.DataFrame | None:
    df = (datos_mtf or {}).get(ticker, {}).get(marco) if isinstance((datos_mtf or {}).get(ticker), dict) else None
    return df if isinstance(df, pd.DataFrame) and not df.empty and "Close" in df.columns else None


def _fecha_ny(ts) -> str:
    t = pd.Timestamp(ts)
    if t.tzinfo is not None:
        t = t.tz_convert(_TZ_NY)
    return t.date().isoformat()


def _dias_ny(df: pd.DataFrame) -> pd.DatetimeIndex:
    """Día en Nueva York de cada vela (como `_fecha_ny`, de una vez para todas)."""
    idx = pd.DatetimeIndex(df.index)
    if idx.tz is not None:
        idx = idx.tz_convert(_TZ_NY).tz_localize(None)
    return idx.normalize()


def _medir_indice(datos_mtf: dict, ticker: str) -> dict | None:
    """Puntos de tendencia y medidas de hoy de un índice; None sin velas suficientes."""
    d5 = _marco(datos_mtf, ticker, "5m")
    d1 = _marco(datos_mtf, ticker, "1D")
    if d5 is None or d1 is None:
        return None
    fecha_ref = _fecha_ny(d5.index[-1])
    previas = d1[_dias_ny(d1) < pd.Timestamp(fecha_ref)]
    if len(previas) < 25:
        return None
    cierres = previas["Close"].astype(float)
    ema20 = cierres.ewm(span=20, adjust=False).mean()
    cierre_ayer = float(cierres.iloc[-1])
    hoy = d5[_dias_ny(d5) == pd.Timestamp(fecha_ref)]
    precio = float(d5["Close"].iloc[-1])
    cambio_pct = (precio / cierre_ayer - 1.0) * 100.0 if cierre_ayer > 0 else 0.0
    puntos = 0
    puntos += 1 if cierre_ayer > float(ema20.iloc[-1]) else -1
    pend = float(ema20.iloc[-1]) - float(ema20.iloc[-6])
    puntos += 1 if pend > 0 else (-1 if pend < 0 else 0)
    if cambio_pct >= UMBRAL_MOVIMIENTO_PCT:
        puntos += 1
    elif cambio_pct <= -UMBRAL_MOVIMIENTO_PCT:
        puntos -= 1
    rango_hoy = float(hoy["High"].max() - hoy["Low"].min()) if not hoy.empty and "High" in hoy else 0.0
    alto, bajo, cierre_prev = previas["High"].astype(float), previas["Low"].astype(float), cierres.shift(1)
    tr = pd.concat([alto - bajo, (alto - cierre_prev).abs(), (bajo - cierre_prev).abs()], axis=1).max(axis=1)
    atr14 = float(tr.tail(14).mean())
    return {
        "ticker": ticker,
        "fecha_ref": fecha_ref,
        "puntos": puntos,
        "cambio_pct": round(cambio_pct, 2),
        "sobre_media": cierre_ayer > float(ema20.iloc[-1]),
        "rango_atr": round(rango_hoy / atr14, 2) if atr14 > 0 else None,
    }


def detectar(datos_mtf: dict | None) -> dict | None:
    """Régimen del mercado a partir de las velas dadas; None si no hay velas de SPY suficientes."""
    if not isinstance(datos_mtf, dict):
        return None
    medidas = [m for m in (_medir_indice(datos_mtf, "SPY"), _medir_indice(datos_mtf, "QQQ")) if m]
    spy = next((m for m in medidas if m["ticker"] == "SPY"), None)
    if spy is None:
        return None
    _pedir_vix_si_falta()
    puntos = sum(m["puntos"] for m in medidas) / len(medidas)
    vix, vix_fecha = vix_cierre_anterior(spy["fecha_ref"])
    vol_alta = (vix is not None and vix >= VIX_ALTO) or (
        spy["rango_atr"] is not None and spy["rango_atr"] >= RANGO_ATR_ALTO
    )
    if vol_alta:
        regimen = "VOLATILIDAD_ALTA"
    elif puntos >= UMBRAL_PUNTOS:
        regimen = "TENDENCIA_ALCISTA"
    elif puntos <= -UMBRAL_PUNTOS:
        regimen = "TENDENCIA_BAJISTA"
    else:
        regimen = "RANGO"
    modo, sesgo, titulo = REGIMENES[regimen]
    if regimen == "VOLATILIDAD_ALTA" and puntos <= -UMBRAL_PUNTOS:
        sesgo = "BAJISTA"
    global _ultimo

    partes = []
    for m in medidas:
        lado = "sobre" if m["sobre_media"] else "bajo"
        partes.append(f"{m['ticker']} {m['cambio_pct']:+.1f}% ({lado} su media de 20 días)")
    if vix is not None:
        partes.append(f"VIX {vix:.1f} al cierre del {vix_fecha}")
    if spy["rango_atr"] is not None and spy["rango_atr"] >= RANGO_ATR_ALTO:
        partes.append(f"rango de SPY hoy {spy['rango_atr']:.1f}× su ATR diario")
    efecto = {
        "TENDENCIA_ALCISTA": "favorece las compras y resta a las ventas en corto",
        "TENDENCIA_BAJISTA": "favorece las ventas en corto y resta a las compras",
        "RANGO": "sin dirección: se evalúa como un día normal",
        "VOLATILIDAD_ALTA": "entorno defensivo: se reduce el tamaño y conviene entrar por partes",
    }[regimen]
    _ultimo = {
        "regimen": regimen,
        "titulo": titulo,
        "modo_macro": modo,
        "sesgo_macro": sesgo,
        "puntos": round(puntos, 2),
        "vix": vix,
        "fecha_ref": spy["fecha_ref"],
        "indices": medidas,
        "texto": f"🤖 Contexto Macro automático: {titulo} — " + " · ".join(partes) + f". {efecto.capitalize()}.",
    }
    return dict(_ultimo)


def ultimo() -> dict | None:
    """Último régimen detectado en este proceso (para quien no tiene las velas a mano)."""
    return dict(_ultimo) if _ultimo else None


def aplicar(params: dict, datos_mtf: dict | None) -> dict:
    """Copia de `params` con el entorno y la dirección del régimen detectado si la escena es «Automático».

    Sin velas suficientes se evalúa como «Día normal». Fuera de la escena automática devuelve `params` tal cual."""
    if not es_automatica(params) or not params.get("contexto_macro_activo", True):
        return params
    if params.get("_macro_automatico_aplicado"):
        return params
    reg = detectar(datos_mtf) if datos_mtf is not None else ultimo()
    salida = dict(params)
    salida["modo_macro"] = reg["modo_macro"] if reg else "NORMAL"
    salida["sesgo_macro"] = reg["sesgo_macro"] if reg else "NEUTRAL"
    salida["_macro_automatico_aplicado"] = True
    salida["_macro_automatico_regimen"] = reg["regimen"] if reg else ""
    return salida


def motivo_cautela(regimen: dict | None, direccion: str) -> str:
    """Motivo de cautela para la entrada escalonada según el régimen ("" si no hay)."""
    if not regimen:
        return ""
    r = regimen.get("regimen")
    if r == "VOLATILIDAD_ALTA":
        return "volatilidad alta en el mercado"
    if r == "TENDENCIA_ALCISTA" and direccion == "VENTA":
        return "va contra el mercado (día alcista)"
    if r == "TENDENCIA_BAJISTA" and direccion == "COMPRA":
        return "va contra el mercado (día bajista)"
    return ""
