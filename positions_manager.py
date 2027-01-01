from __future__ import annotations

from contextlib import contextmanager
from datetime import date, datetime, time as dt_time, timedelta
from functools import wraps
import json
import math
import os
from pathlib import Path
import shutil
import sys as _sys
import tempfile
import threading as _threading
import uuid
from zoneinfo import ZoneInfo

try:  # macOS / Linux
    import fcntl
except ImportError:  # Windows: no existe fcntl; se usa msvcrt
    fcntl = None
    import msvcrt

import numpy as np
import pandas as pd
import config
from advisor.desaceleracion import VEREDICTOS_NEUTRALES
from nucleo import pares, sesion_bolsa
from nucleo.diario_metricas import unir_parciales


def _bloquear_archivo_pos(fh) -> None:
    """Bloqueo exclusivo entre procesos del archivo .lock de posiciones."""
    if fcntl is not None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        return
    while True:
        try:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
            return
        except OSError:
            continue


def _desbloquear_archivo_pos(fh) -> None:
    if fcntl is not None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return
    try:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


_LOCK_POSICIONES = getattr(_sys, "_warren_lock_posiciones", None)
if _LOCK_POSICIONES is None:
    _LOCK_POSICIONES = _threading.RLock()
    setattr(_sys, "_warren_lock_posiciones", _LOCK_POSICIONES)

_TLS_BLOQUEO_POS = getattr(_sys, "_warren_tls_bloqueo_posiciones", None)
if _TLS_BLOQUEO_POS is None:
    _TLS_BLOQUEO_POS = _threading.local()
    setattr(_sys, "_warren_tls_bloqueo_posiciones", _TLS_BLOQUEO_POS)


def _con_bloqueo_pos(fn):
    @wraps(fn)
    def _envuelto(cls, *args, **kwargs):
        with cls.bloqueo_posiciones():
            return fn(cls, *args, **kwargs)

    return _envuelto


TZ_NY = ZoneInfo("America/New_York")

MOTIVOS_CIERRE_VALIDOS = (
    "TP",
    "SL",
    "Breakeven",
    "Desaceleración",
    "Condición",
    "Cierre EOD",
    "Manual",
)

MARCOS_EVAL_CONDICION = ("5m", "15m", "1h", "4h", "1D", "1W")

CONDICIONES_CIERRE_DEFAULT = {
    "activa": False,
    "marco_eval": "",  # "" = usa el marco de la posición; o uno de MARCOS_EVAL_CONDICION
    "accion": "confirmar",  # siempre requiere confirmación antes de cerrar
    "logica": "O",  # "O" (cualquiera) | "Y" (todas)
    "en_desacelerando": False,
    "en_neutral": False,
    "en_senal_contraria": True,
    "en_quiebre_brusco": False,
    "usar_confluencia_min": False,
    "confluencia_min": 4.0,
    "usar_impulso_min": False,
    "impulso_min": 40.0,
    "solo_en_ganancia": False,
}


def normalizar_condiciones_cierre(raw: dict | None) -> dict:
    """Devuelve un dict de condiciones de cierre por motor Warren saneado y completo."""
    base = dict(CONDICIONES_CIERRE_DEFAULT)
    if not isinstance(raw, dict):
        return base
    marco_raw = str(raw.get("marco_eval", "") or "").strip()
    marco_eval = marco_raw if marco_raw in MARCOS_EVAL_CONDICION else ""
    logica_raw = str(raw.get("logica", "O") or "O").strip().upper()
    logica = "Y" if logica_raw in ("Y", "AND", "TODAS") else "O"

    conf_min = _a_float_opt(raw.get("confluencia_min"))
    if conf_min is None:
        conf_min = float(CONDICIONES_CIERRE_DEFAULT["confluencia_min"])
    # La confluencia va de −10 a +10.
    conf_min = round(max(-10.0, min(10.0, float(conf_min))), 2)

    imp_min = _a_float_opt(raw.get("impulso_min"))
    if imp_min is None:
        imp_min = float(CONDICIONES_CIERRE_DEFAULT["impulso_min"])
    imp_min = round(max(0.0, min(100.0, float(imp_min))), 1)

    return {
        "activa": bool(raw.get("activa", False)),
        "marco_eval": marco_eval,
        "accion": "confirmar",
        "logica": logica,
        "en_desacelerando": bool(raw.get("en_desacelerando", False)),
        "en_neutral": bool(raw.get("en_neutral", False)),
        "en_senal_contraria": bool(
            raw.get("en_senal_contraria", CONDICIONES_CIERRE_DEFAULT["en_senal_contraria"])
            if "en_senal_contraria" in raw
            else False
        ),
        "en_quiebre_brusco": bool(raw.get("en_quiebre_brusco", False)),
        "usar_confluencia_min": bool(raw.get("usar_confluencia_min", False)),
        "confluencia_min": conf_min,
        "usar_impulso_min": bool(raw.get("usar_impulso_min", False)),
        "impulso_min": imp_min,
        "solo_en_ganancia": bool(raw.get("solo_en_ganancia", False)),
    }


def resumir_condiciones_cierre(cond_raw: dict | None, marco_fallback: str = "") -> str:
    """Resumen compacto de las reglas activas de cierre condicional para tablas y badges."""
    cond = normalizar_condiciones_cierre(cond_raw)
    if not cond["activa"]:
        return "-"
    partes: list[str] = []
    if cond["en_desacelerando"]:
        partes.append("Desac.")
    if cond["en_neutral"]:
        partes.append("Neutral")
    if cond["en_senal_contraria"]:
        partes.append("Contraria")
    if cond["en_quiebre_brusco"]:
        partes.append("Quiebre")
    if cond["usar_confluencia_min"]:
        umbral = f"{cond['confluencia_min']:.2f}"
        partes.append(f"Score<{umbral[:-1] if umbral.endswith('0') else umbral}")
    if cond["usar_impulso_min"]:
        partes.append(f"Imp<{cond['impulso_min']:.0f}%")
    if not partes:
        return "-"
    marco_etq = cond["marco_eval"] or str(marco_fallback or "").strip()
    pref = f"{marco_etq} · " if marco_etq else ""
    sep = f" {cond['logica']} "
    suf = " (+PnL)" if cond["solo_en_ganancia"] else ""
    return f"{pref}{sep.join(partes)}{suf}"


def _sin_direccion(ver_up: str) -> bool:
    """El motor no dice ni COMPRA ni VENTA: NEUTRAL o un «ESPERAR (…)» de cualquier filtro."""
    return ver_up in VEREDICTOS_NEUTRALES or ver_up.startswith("ESPERAR")


def _a_float_opt(val) -> float | None:
    if val is None or val == "":
        return None
    try:
        num = float(val)
        return num if np.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _redondear_precio(val: float, ticker: str = "") -> float:
    if pares.clase(ticker):
        return pares.redondear(val, ticker)
    return round(float(val), 2 if abs(float(val)) >= 1.0 else 4)


def _limpiar_cero(val: float) -> float:
    return 0.0 if abs(float(val)) < 1e-9 else float(val)


def _normalizar_direccion(val) -> str:
    txt = str(val or "").strip().upper()
    if txt in ("SHORT", "VENTA", "SELL", "S", "-1"):
        return "SHORT"
    return "LONG"


def _comision(valor) -> float:
    """💸 Una comisión válida en USD (0 si no hay o no es un número positivo), con centavos."""
    v = _a_float_opt(valor)
    return round(v, 2) if v is not None and v > 0.0 else 0.0


def _normalizar_ts_ny(valor) -> pd.Timestamp | None:
    if valor is None or valor == "":
        return None
    try:
        ts = pd.Timestamp(valor)
        if pd.isna(ts):
            return None
        if ts.tzinfo is None:
            return ts.tz_localize("America/New_York")
        return ts.tz_convert("America/New_York")
    except Exception:
        return None


def _normalizar_indice_ny(df: pd.DataFrame, marco: str) -> pd.DatetimeIndex | None:
    if not isinstance(df, pd.DataFrame) or df.empty or not isinstance(df.index, pd.DatetimeIndex):
        return None
    idx = df.index
    if idx.tz is None:
        if str(marco) in ("1D", "1W"):
            return idx.tz_localize("America/New_York")
        return idx.tz_localize("UTC").tz_convert("America/New_York")
    return idx.tz_convert("America/New_York")


def _formatear_ts_corto(ts: pd.Timestamp | None, solo_fecha: bool = False) -> str:
    if ts is None or pd.isna(ts):
        return "-"
    try:
        t_ny = ts.tz_convert("America/New_York") if ts.tzinfo is not None else ts.tz_localize("America/New_York")
        return t_ny.strftime("%Y-%m-%d") if solo_fecha else t_ny.strftime("%Y-%m-%d %H:%M NY")
    except Exception:
        return str(ts)


def ultima_compra_ts(pos: dict) -> pd.Timestamp | None:
    """Hora de la última vez que se promedió la posición; None si nunca se promedió.

    Al promediar cambian el precio medio y el 1R: lo recorrido antes ya no se puede medir con ellos."""
    tiempos = [_normalizar_ts_ny(h.get("ts")) for h in (pos.get("historial_scale_in") or []) if isinstance(h, dict)]
    return max((t for t in tiempos if t is not None), default=None)


def _anotar_cambio(p: dict) -> None:
    """💱 En un par sin dólares (EURGBP), a cuánto estaba la moneda al cerrar: si luego corriges un precio, se usa ese."""
    if pares.clase(p.get("ticker")) and "USD" not in pares.monedas(p["ticker"]):
        p["cambio_cierre"] = pares.cambio(p["ticker"], p["precio_salida"])


def _terminar_entrada_si_protegida(p: dict) -> None:
    """🪜 Con el Stop en breakeven o mejor, las partes pendientes ya no tienen sentido (el Stop saltaría antes
    de llegar al nivel de mejora): la entrada escalonada se da por terminada."""
    plan = p.get("plan_entrada")
    if not isinstance(plan, dict) or (plan.get("terminada") and not plan.get("por_stop")):
        return
    sl, ent = _a_float_opt(p.get("sl")), _a_float_opt(p.get("precio_entrada"))
    protegida = False
    if sl is not None and ent is not None:
        largo = _normalizar_direccion(p.get("direccion")) == "LONG"
        tol = pares.tolerancia(ent, p.get("ticker"))
        protegida = bool(p.get("en_breakeven")) or (sl >= ent - tol if largo else sl <= ent + tol)
    if protegida:
        p["plan_entrada"] = {**plan, "terminada": True, "por_stop": True}
    elif plan.get("por_stop"):  # Si corriges el Stop y vuelve a su lado, las partes que faltaban vuelven.
        p["plan_entrada"] = {k: v for k, v in plan.items() if k not in ("terminada", "por_stop")}


def _reajustar_entrada(p: dict, precio_previo: float) -> None:
    """🪜 Tras corregir el precio de entrada o mover el Stop, las partes que faltan se cuentan desde ahí."""
    plan = p.get("plan_entrada")
    if not isinstance(plan, dict) or plan.get("terminada") or not plan.get("tramos"):
        return
    from nucleo import entrada_escalonada

    precio = _a_float_opt(p.get("precio_entrada"))
    cambiado = precio is not None and abs(precio - precio_previo) > pares.tolerancia(precio, p.get("ticker"), 1e-6)
    if not cambiado or p.get("historial_scale_in"):
        # Con más de una compra, el precio de la posición es la media: manda el de la primera.
        precio = next((_a_float_opt(t.get("precio")) for t in plan["tramos"] if t.get("tipo") == "ahora"), None)
    compra = _normalizar_direccion(p.get("direccion")) == "LONG"
    p["plan_entrada"] = entrada_escalonada.reajustar_plan(plan, precio, p.get("sl"), compra, p.get("ticker") or "")


class FueraDeMercado(ValueError):
    """A esa hora el mercado estaba cerrado: se puede registrar con `permitir_fuera_mercado`."""


class LimiteDeRiesgo(ValueError):
    """No cabe en 💼 Gestión de Riesgo: se puede registrar con `ignorar_limites_riesgo`."""


class PositionManager:
    """Gestiona posiciones reales (abiertas/cerradas) y barrido completo de velas post-entrada."""

    @classmethod
    def ahora_ny(cls) -> datetime:
        return datetime.now(TZ_NY)

    @classmethod
    def es_fin_de_semana_ny(cls, valor=None) -> bool:
        if valor is None:
            dt_ref = cls.ahora_ny()
            return dt_ref.weekday() >= 5
        if isinstance(valor, datetime):
            ts = _normalizar_ts_ny(valor)
            return (ts.weekday() if ts is not None else valor.weekday()) >= 5
        if isinstance(valor, date):
            return valor.weekday() >= 5
        ts = _normalizar_ts_ny(valor)
        return bool(ts is not None and ts.weekday() >= 5)

    @classmethod
    def ultimo_dia_habil_ny(cls, fecha_ref: date | None = None) -> date:
        d = fecha_ref if isinstance(fecha_ref, date) else cls.ahora_ny().date()
        while d.weekday() >= 5 or sesion_bolsa.festivo(d):
            d = d - timedelta(days=1)
        return d

    @classmethod
    def es_horario_bolsa_ny(
        cls,
        valor,
        *,
        horario_extendido: bool = False,
    ) -> bool:
        """Verifica si un timestamp/hora NY cae dentro del horario operativo de la bolsa."""
        inicio = dt_time(4, 0) if horario_extendido else dt_time(9, 30)
        fin = dt_time(20, 0) if horario_extendido else dt_time(16, 0)
        if isinstance(valor, dt_time):
            t = valor
        else:
            ts = _normalizar_ts_ny(valor)
            if ts is None:
                return False
            if ts.weekday() >= 5 or sesion_bolsa.festivo(ts):
                return False
            t = ts.time()
            fin = sesion_bolsa.hora_cierre_extendido(ts) if horario_extendido else sesion_bolsa.hora_cierre(ts)
        return inicio <= t <= fin

    @classmethod
    def obtener_precio_referencia_en_fecha(
        cls,
        datos_mtf: dict | None,
        ticker: str,
        ts_ref: str | pd.Timestamp | datetime | None = None,
    ) -> float | None:
        """Devuelve el precio de mercado más cercano a `ts_ref` (o el último cierre disponible)."""
        tk = str(ticker or "").strip().upper()
        if not isinstance(datos_mtf, dict) or not isinstance(datos_mtf.get(tk), dict):
            return None
        info_tk = datos_mtf[tk]
        ts_obj = _normalizar_ts_ny(ts_ref)
        if ts_obj is not None:
            for m in ("5m", "15m", "1h", "4h", "1D"):
                df = info_tk.get(m)
                if isinstance(df, pd.DataFrame) and not df.empty and "Close" in df.columns:
                    idx_ny = _normalizar_indice_ny(df, m)
                    if idx_ny is None:
                        continue
                    closes = pd.to_numeric(df["Close"], errors="coerce")
                    valid = closes.notna()
                    if not valid.any():
                        continue
                    idx_v = idx_ny[valid.to_numpy()]
                    vals_v = closes[valid].to_numpy(dtype=float)
                    if idx_v[0] <= ts_obj <= idx_v[-1]:
                        pos = int(idx_v.searchsorted(ts_obj, side="right")) - 1
                        pos = max(0, min(pos, len(vals_v) - 1))
                        return _redondear_precio(float(vals_v[pos]), tk)
        _, ult_px = cls.obtener_ultima_vela_ny(datos_mtf, tk)
        return _redondear_precio(ult_px, tk) if ult_px is not None else None

    @classmethod
    def ruta_archivo(cls) -> str:
        env_ruta = os.environ.get("TRADING_POSITIONS_JSON", "").strip()
        if env_ruta:
            return os.path.abspath(env_ruta)

        ruta_cfg = getattr(config, "ARCHIVO_POSICIONES_JSON", "")
        if ruta_cfg:
            if os.path.isabs(ruta_cfg):
                return os.path.abspath(ruta_cfg)
            base_dir = os.path.dirname(os.path.abspath(__file__))
            return os.path.abspath(os.path.join(base_dir, ruta_cfg))

        base_dir = os.path.dirname(os.path.abspath(__file__))
        return os.path.abspath(os.path.join(base_dir, "user_positions.json"))

    @classmethod
    @contextmanager
    def bloqueo_posiciones(cls):
        """Exclusión mutua reentrante entre hilos y procesos para leer-modificar-escribir posiciones."""
        with _LOCK_POSICIONES:
            prof = int(getattr(_TLS_BLOQUEO_POS, "profundidad", 0))
            if prof == 0:
                ruta_lock = Path(f"{cls.ruta_archivo()}.lock")
                ruta_lock.parent.mkdir(parents=True, exist_ok=True)
                fh = open(ruta_lock, "a+", encoding="utf-8")
                _bloquear_archivo_pos(fh)
                _TLS_BLOQUEO_POS.fh = fh
            _TLS_BLOQUEO_POS.profundidad = prof + 1
            try:
                yield
            finally:
                _TLS_BLOQUEO_POS.profundidad = int(getattr(_TLS_BLOQUEO_POS, "profundidad", 1)) - 1
                if _TLS_BLOQUEO_POS.profundidad <= 0:
                    _TLS_BLOQUEO_POS.profundidad = 0
                    fh_c = getattr(_TLS_BLOQUEO_POS, "fh", None)
                    _TLS_BLOQUEO_POS.fh = None
                    if fh_c is not None:
                        try:
                            _desbloquear_archivo_pos(fh_c)
                        finally:
                            fh_c.close()

    @classmethod
    def _normalizar_registro(cls, raw: dict) -> dict | None:
        if not isinstance(raw, dict):
            return None
        ticker = str(raw.get("ticker", "")).strip().upper()
        p_entrada = _a_float_opt(raw.get("precio_entrada"))
        cantidad = _a_float_opt(raw.get("cantidad"))
        if not ticker or p_entrada is None or p_entrada <= 0.0 or cantidad is None or cantidad <= 0.0:
            return None

        direccion = _normalizar_direccion(raw.get("direccion"))
        estado_raw = str(raw.get("estado", "ABIERTA")).strip().upper()
        estado = "CERRADA" if estado_raw == "CERRADA" else "ABIERTA"

        sl = _a_float_opt(raw.get("sl"))
        sl = sl if (sl is not None and sl > 0.0) else None
        sl_inicial = _a_float_opt(raw.get("sl_inicial"))
        if sl_inicial is None or sl_inicial <= 0.0:
            sl_inicial = sl

        tp = _a_float_opt(raw.get("tp"))
        tp = tp if (tp is not None and tp > 0.0) else None

        entrada_ts = str(raw.get("entrada_ts", "") or "").strip()
        if not entrada_ts:
            entrada_ts = datetime.now(TZ_NY).replace(microsecond=0).isoformat()

        sl_vig = str(raw.get("sl_vigilado_desde", "") or "").strip() or entrada_ts
        tp_vig = str(raw.get("tp_vigilado_desde", "") or "").strip() or entrada_ts

        reg = {
            "id": str(raw.get("id", "")).strip() or f"pos_{uuid.uuid4().hex[:8]}",
            "ticker": ticker,
            "direccion": direccion,
            "estado": estado,
            "ficticia": bool(raw.get("ficticia", False)),
            "marco": str(raw.get("marco", "5m") or "5m").strip(),
            "setup": str(raw.get("setup", "-") or "-").strip() or "-",
            "cantidad": float(cantidad),
            "precio_entrada": float(p_entrada),
            "sl_inicial": sl_inicial,
            "sl": sl,
            "tp": tp,
            "entrada_ts": entrada_ts,
            "sl_vigilado_desde": sl_vig,
            "tp_vigilado_desde": tp_vig,
            "sl_ignorado_ts": str(raw.get("sl_ignorado_ts", "") or "").strip(),
            "tp_ignorado_ts": str(raw.get("tp_ignorado_ts", "") or "").strip(),
            "condiciones_cierre": normalizar_condiciones_cierre(raw.get("condiciones_cierre")),
            "condicion_ignorada_ts": str(raw.get("condicion_ignorada_ts", "") or "").strip(),
            "en_breakeven": bool(raw.get("en_breakeven", False)),
            "nota": str(raw.get("nota", "") or ""),
            "salida_ts": str(raw.get("salida_ts", "") or "").strip(),
            "precio_salida": _a_float_opt(raw.get("precio_salida")),
            "motivo_cierre": str(raw.get("motivo_cierre", "") or "").strip(),
            "pnl_usd_realizado": _a_float_opt(raw.get("pnl_usd_realizado")),
            "pnl_pct_realizado": _a_float_opt(raw.get("pnl_pct_realizado")),
            "r_realizado": _a_float_opt(raw.get("r_realizado")),
        }
        # Lo que la app decía del activo al registrar (Prob. Éxito, veredicto…): solo si existe, para no
        # añadir nada a las posiciones antiguas.
        if isinstance(raw.get("contexto_entrada"), dict) and raw["contexto_entrada"]:
            reg["contexto_entrada"] = dict(raw["contexto_entrada"])
        # 🪜 Plan de entrada escalonada confirmado desde una tarjeta (solo si existe).
        if isinstance(raw.get("plan_entrada"), dict) and raw["plan_entrada"].get("tramos"):
            reg["plan_entrada"] = dict(raw["plan_entrada"])
        # 🏁 Se abrió con «Salir por partes» apagado: sale entera hasta que se cierre, aunque luego se encienda.
        if raw.get("salida_por_partes") is False:
            reg["salida_por_partes"] = False
        # Compras añadidas a la posición (promediar): hora, acciones, precio y promedio que quedó.
        if isinstance(raw.get("historial_scale_in"), list):
            compras = [dict(h) for h in raw["historial_scale_in"] if isinstance(h, dict)]
            if compras:
                reg["historial_scale_in"] = compras
        # 💰 Capital de la cuenta al cerrar (nucleo/capital_cuenta.py), solo si se anotó.
        cap_cierre = raw.get("capital_cierre")
        if estado == "CERRADA" and isinstance(cap_cierre, dict):
            antes = _a_float_opt(cap_cierre.get("antes"))
            if antes is not None and antes > 0.0:
                ts_cap = str(cap_cierre.get("ts") or "").strip() or reg["salida_ts"]
                reg["capital_cierre"] = {"antes": antes, "ts": ts_cap}
        # Cierre parcial: de qué posición salió (salida escalonada, Diario y conteo de operaciones del día).
        if raw.get("es_parcial") and raw.get("posicion_origen_id"):
            reg["es_parcial"] = True
            reg["posicion_origen_id"] = str(raw["posicion_origen_id"])
        # 💾 Portafolio guardado del que es (nucleo/seguimiento_portafolio.py), solo si es de alguno.
        # 💱 Divisas: el apalancamiento con el que se abrió y, en los cruces, el cambio a dólares al cerrarla.
        # 💸 Comisión de entrada (USD): en una abierta, la que aún no se ha cobrado; en una cerrada, la que se restó.
        # `comision_cierre`, solo en una cerrada: la que cobró el bróker al vender.
        for k in ("apalancamiento", "cambio_cierre", "comision", "comision_cierre"):
            if (_a_float_opt(raw.get(k)) or 0.0) > 0.0:
                reg[k] = float(raw[k])
        if raw.get("portafolio_id"):
            reg["portafolio_id"] = str(raw["portafolio_id"])[:64]
        return reg

    @staticmethod
    def _leer_json(ruta: str):
        """Contenido JSON de `ruta`, o None si no existe o está dañado."""
        if not os.path.exists(ruta):
            return None
        try:
            with open(ruta, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            return None

    @classmethod
    def cargar_posiciones(cls) -> list[dict]:
        ruta = cls.ruta_archivo()
        if not os.path.exists(ruta):
            return []
        raw = cls._leer_json(ruta)
        if raw is None:
            # Archivo dañado (p. ej. corte a mitad de escritura con una versión anterior): se usa la copia
            # de seguridad que se guarda en cada escritura, en vez de devolver una lista vacía.
            raw = cls._leer_json(f"{ruta}.bak")
            if raw is None:
                return []

        lista = raw.get("posiciones", []) if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        salida: list[dict] = []
        ids_vistos: set[str] = set()
        for item in lista:
            norm = cls._normalizar_registro(item)
            if norm is None or norm["id"] in ids_vistos:
                continue
            ids_vistos.add(norm["id"])
            salida.append(norm)
        return salida

    @classmethod
    @_con_bloqueo_pos
    def guardar_posiciones(cls, posiciones: list[dict]) -> str:
        ruta = cls.ruta_archivo()
        carpeta = os.path.dirname(ruta)
        if carpeta:
            os.makedirs(carpeta, exist_ok=True)
        limpias = [
            norm for norm in (cls._normalizar_registro(p) for p in (posiciones or [])) if norm is not None
        ]
        payload = {"version": 1, "posiciones": limpias}
        if os.path.exists(ruta):
            if cls._leer_json(ruta) is not None:
                # Copia de seguridad del último archivo bueno (la usa cargar_posiciones si el actual se daña).
                try:
                    shutil.copy2(ruta, f"{ruta}.bak")
                except Exception:
                    pass
            else:
                # Archivo dañado: se aparta en vez de sobrescribirlo, por si hay que recuperar algo a mano.
                try:
                    sello = datetime.now().strftime("%Y%m%d_%H%M%S")
                    shutil.copy2(ruta, f"{ruta}.danado_{sello}")
                except Exception:
                    pass
        # Escritura atómica: se escribe en un temporal y se reemplaza, así nunca queda un JSON a medias.
        fd, ruta_tmp = tempfile.mkstemp(dir=carpeta or ".", prefix=".posiciones_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False, indent=2)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(ruta_tmp, ruta)
        except Exception:
            try:
                os.remove(ruta_tmp)
            except OSError:
                pass
            raise
        return ruta

    @classmethod
    def obtener_tickers_abiertos(cls, posiciones: list[dict] | None = None) -> list[str]:
        lista = cls.cargar_posiciones() if posiciones is None else posiciones
        return list(
            dict.fromkeys(
                str(p.get("ticker", "")).strip().upper()
                for p in (lista or [])
                if str(p.get("estado", "")).upper() == "ABIERTA"
                and str(p.get("ticker", "")).strip()
            )
        )

    @classmethod
    def obtener_ultima_vela_ny(
        cls,
        datos_mtf: dict | None,
        ticker: str,
        marco_preferido: str = "5m",
    ) -> tuple[pd.Timestamp | None, float | None]:
        """Devuelve (timestamp_ny, ultimo_close) de la vela más reciente disponible para un ticker."""
        tk = str(ticker or "").strip().upper()
        if not isinstance(datos_mtf, dict) or not isinstance(datos_mtf.get(tk), dict):
            return None, None
        info_tk = datos_mtf[tk]
        orden = list(dict.fromkeys(["5m", marco_preferido, "15m", "1h", "4h", "1D", "1W"]))
        for m in orden:
            df = info_tk.get(m)
            if isinstance(df, pd.DataFrame) and not df.empty and "Close" in df.columns:
                idx_ny = _normalizar_indice_ny(df, m)
                s_close = pd.to_numeric(df["Close"], errors="coerce")
                validos = s_close.dropna()
                if not validos.empty and idx_ny is not None:
                    pos_ult = df.index.get_loc(validos.index[-1])
                    if isinstance(pos_ult, slice):
                        pos_ult = pos_ult.stop - 1
                    elif isinstance(pos_ult, np.ndarray):
                        pos_ult = int(np.where(pos_ult)[0][-1])
                    return idx_ny[int(pos_ult)], float(validos.iloc[-1])
        return None, None

    @classmethod
    def calcular_riesgo_unitario_inicial(cls, pos: dict) -> float | None:
        entrada = _a_float_opt(pos.get("precio_entrada"))
        if entrada is None or entrada <= 0.0:
            return None
        direccion = _normalizar_direccion(pos.get("direccion"))
        for campo in ("sl_inicial", "sl"):
            sl_cand = _a_float_opt(pos.get(campo))
            if sl_cand is None or sl_cand <= 0.0:
                continue
            dist = (entrada - sl_cand) if direccion == "LONG" else (sl_cand - entrada)
            if dist > 1e-9:
                return float(dist)
        return None

    @classmethod
    def validar_niveles_posicion(
        cls,
        *,
        direccion: str,
        precio_entrada: float | None,
        sl: float | None = None,
        tp: float | None = None,
        cantidad: float | None = None,
        es_apertura: bool = True,
        precio_actual_ref: float | None = None,
        ticker: str = "",
    ) -> list[str]:
        """Valida coherencia lógica entre dirección, precio de entrada, precio actual, SL, TP y cantidad."""
        errores: list[str] = []
        p_ent = _a_float_opt(precio_entrada)
        if p_ent is None or p_ent <= 0.0:
            errores.append("El precio de entrada debe ser mayor a 0.")
            return errores

        if cantidad is not None:
            qty = _a_float_opt(cantidad)
            if qty is None or qty <= 0.0:
                errores.append("La cantidad de acciones debe ser mayor a 0.")

        dir_norm = _normalizar_direccion(direccion)
        dec = pares.decimales(p_ent, ticker)
        sl_f = _a_float_opt(sl)
        sl_f = sl_f if (sl_f is not None and sl_f > 0.0) else None
        tp_f = _a_float_opt(tp)
        tp_f = tp_f if (tp_f is not None and tp_f > 0.0) else None
        p_act = _a_float_opt(precio_actual_ref)
        p_act = p_act if (p_act is not None and p_act > 0.0) else None

        if dir_norm == "LONG":
            if es_apertura and sl_f is not None and sl_f >= p_ent:
                errores.append(
                    f"En una posición LONG, el SL ({sl_f:,.{dec}f}) debe ser menor que el precio de entrada ({p_ent:,.{dec}f})."
                )
            if p_act is not None and sl_f is not None and sl_f >= p_act:
                errores.append(
                    f"En una posición LONG, el SL ({sl_f:,.{dec}f}) debe ser menor que el precio actual ({p_act:,.{dec}f})."
                )
            if tp_f is not None and tp_f <= p_ent:
                errores.append(
                    f"En una posición LONG, el TP ({tp_f:,.{dec}f}) debe ser mayor que el precio de entrada ({p_ent:,.{dec}f})."
                )
            if sl_f is not None and tp_f is not None and sl_f >= tp_f:
                errores.append(
                    f"En una posición LONG, el SL ({sl_f:,.{dec}f}) debe ser menor que el TP ({tp_f:,.{dec}f})."
                )
        else:
            if es_apertura and sl_f is not None and sl_f <= p_ent:
                errores.append(
                    f"En una posición SHORT, el SL ({sl_f:,.{dec}f}) debe ser mayor que el precio de entrada ({p_ent:,.{dec}f})."
                )
            if p_act is not None and sl_f is not None and sl_f <= p_act:
                errores.append(
                    f"En una posición SHORT, el SL ({sl_f:,.{dec}f}) debe ser mayor que el precio actual ({p_act:,.{dec}f})."
                )
            if tp_f is not None and tp_f >= p_ent:
                errores.append(
                    f"En una posición SHORT, el TP ({tp_f:,.{dec}f}) debe ser menor que el precio de entrada ({p_ent:,.{dec}f})."
                )
            if sl_f is not None and tp_f is not None and sl_f <= tp_f:
                errores.append(
                    f"En una posición SHORT, el SL ({sl_f:,.{dec}f}) debe ser mayor que el TP ({tp_f:,.{dec}f})."
                )
        return errores

    @classmethod
    def validar_condiciones_cierre(cls, condiciones_raw: dict | None) -> list[str]:
        """Valida que las reglas de cierre por motor Warren sean coherentes y alcanzables (lógica O e Y)."""
        cond = normalizar_condiciones_cierre(condiciones_raw)
        if not cond["activa"]:
            return []
        errores: list[str] = []
        alguna = any(
            (
                cond["en_desacelerando"],
                cond["en_neutral"],
                cond["en_senal_contraria"],
                cond["en_quiebre_brusco"],
                cond["usar_confluencia_min"],
                cond["usar_impulso_min"],
            )
        )
        if not alguna:
            errores.append(
                "Activa al menos una condición del motor Warren (Veredicto, Confluencia, Impulso o Quiebre brusco) "
                "o desactiva el cierre condicional."
            )
            return errores

        if cond["usar_impulso_min"] and float(cond["impulso_min"]) <= 0.0:
            errores.append(
                "El umbral de Impulso % debe ser mayor a 0% (el mínimo posible es 0%, por lo que '< 0%' nunca se cumpliría)."
            )

        if cond["usar_confluencia_min"] and float(cond["confluencia_min"]) <= -10.0:
            errores.append(
                "El umbral de Confluencia debe ser mayor a -10 (la confluencia nunca baja de -10, por lo que '< -10' nunca se cumpliría)."
            )

        if cond["logica"] == "Y":
            estados_veredicto = []
            if cond["en_desacelerando"]:
                estados_veredicto.append("DESACELERANDO")
            if cond["en_neutral"]:
                estados_veredicto.append("NEUTRAL")
            if cond["en_senal_contraria"]:
                estados_veredicto.append("Señal contraria")
            if len(estados_veredicto) >= 2:
                errores.append(
                    "Con lógica 'Y (todas a la vez)' no pueden cumplirse varios veredictos a la vez "
                    f"({', '.join(estados_veredicto)} son excluyentes entre sí). "
                    "Cambia a lógica 'O' o deja marcado solo uno de ellos."
                )

            if cond["en_quiebre_brusco"] and (
                cond["en_desacelerando"] or cond["en_senal_contraria"]
            ):
                conflictos_q = []
                if cond["en_desacelerando"]:
                    conflictos_q.append("DESACELERANDO")
                if cond["en_senal_contraria"]:
                    conflictos_q.append("Señal contraria")
                errores.append(
                    "Con lógica 'Y (todas a la vez)' no puedes combinar 'Quiebre brusco' con "
                    f"{' ni '.join(conflictos_q)} (un quiebre brusco siempre pasa directo a NEUTRAL). "
                    "Cambia a lógica 'O' o desmarca una de las dos."
                )

        return errores

    @classmethod
    def advertencias_condiciones_cierre(cls, condiciones_raw: dict | None) -> list[str]:
        """Detecta combinaciones válidas pero redundantes (tanto en lógica O como Y) para orientar al usuario."""
        cond = normalizar_condiciones_cierre(condiciones_raw)
        if not cond["activa"] or cls.validar_condiciones_cierre(cond):
            return []

        avisos: list[str] = []
        if cond["en_quiebre_brusco"] and cond["en_neutral"]:
            if cond["logica"] == "O":
                avisos.append(
                    "Con lógica 'O', 'Veredicto NEUTRAL' ya se dispara en todo 'Quiebre brusco' "
                    "(puedes desmarcar 'Quiebre brusco' si ya cubres NEUTRAL)."
                )
            else:
                avisos.append(
                    "Con lógica 'Y', 'Quiebre brusco' ya implica 'Veredicto NEUTRAL' "
                    "(la regla se comporta igual dejando solo 'Quiebre brusco')."
                )

        if cond["usar_impulso_min"]:
            estados_imp_cero = []
            if cond["en_neutral"]:
                estados_imp_cero.append("NEUTRAL")
            if cond["en_senal_contraria"]:
                estados_imp_cero.append("Señal contraria")
            if cond["en_quiebre_brusco"]:
                estados_imp_cero.append("Quiebre brusco")
            if estados_imp_cero:
                lista_txt = ", ".join(estados_imp_cero)
                if cond["logica"] == "O":
                    avisos.append(
                        f"Con lógica 'O', 'Impulso % < {cond['impulso_min']:.0f}%' ya cubre {lista_txt} "
                        "(en esos estados el impulso a favor cae a 0%)."
                    )
                else:
                    avisos.append(
                        f"Con lógica 'Y', cuando se cumple {lista_txt} el impulso a favor ya es 0%, "
                        f"por lo que 'Impulso % < {cond['impulso_min']:.0f}%' es redundante."
                    )

        return avisos

    @classmethod
    def evaluar_condiciones_cierre_motor(
        cls,
        *,
        direccion: str,
        precio_entrada: float,
        condiciones_cierre: dict | None,
        veredicto_motor: str = "-",
        confluencia_motor: float | None = None,
        impulso_pct_motor: float | None = None,
        quiebre_brusco: bool = False,
        estado_previo_motor: str = "",
        precio_actual: float | None = None,
    ) -> dict:
        """Evalúa las condiciones de salida basadas en el motor Warren con lógica O / Y."""
        cond = normalizar_condiciones_cierre(condiciones_cierre)
        dir_norm = _normalizar_direccion(direccion)
        ver_up = str(veredicto_motor or "-").strip().upper()
        est_prev_up = str(estado_previo_motor or "").strip().upper()

        conf_a_favor: float | None = None
        if confluencia_motor is not None and np.isfinite(float(confluencia_motor)):
            conf_a_favor = round(
                float(confluencia_motor) if dir_norm == "LONG" else -float(confluencia_motor),
                2,
            )

        quiebre_en_mi_dir = bool(
            quiebre_brusco
            and (
                est_prev_up in ("", "COMPRA", "COMPRA DESACELERANDO")
                if dir_norm == "LONG"
                else est_prev_up in ("", "VENTA", "VENTA DESACELERANDO")
            )
        )

        res_base = {
            "activa": cond["activa"],
            "accion": cond["accion"],
            "logica": cond["logica"],
            "cumplida": False,
            "motivos_cumplidos": [],
            "resumen_regla": resumir_condiciones_cierre(cond),
            "confluencia_a_favor": conf_a_favor,
            "impulso_pct": (
                round(float(impulso_pct_motor), 1)
                if impulso_pct_motor is not None and np.isfinite(float(impulso_pct_motor))
                else None
            ),
            "quiebre_brusco": quiebre_en_mi_dir,
        }
        if not cond["activa"]:
            return res_base

        # Sin evaluación real del motor (ej. Modo Replay o sin datos del activo) -> no disparar
        sin_motor = (
            ver_up in ("", "-")
            and conf_a_favor is None
            and res_base["impulso_pct"] is None
            and not quiebre_en_mi_dir
        )
        if sin_motor:
            return res_base

        if cond["solo_en_ganancia"]:
            if precio_actual is None or precio_entrada <= 0.0:
                return res_base
            en_gan = (
                float(precio_actual) > float(precio_entrada)
                if dir_norm == "LONG"
                else float(precio_actual) < float(precio_entrada)
            )
            if not en_gan:
                return res_base

        evaluaciones_reglas: list[tuple[bool, str]] = []

        if cond["en_desacelerando"]:
            hit_desac = (
                ver_up == "COMPRA DESACELERANDO"
                if dir_norm == "LONG"
                else ver_up == "VENTA DESACELERANDO"
            )
            evaluaciones_reglas.append((hit_desac, f"Veredicto {veredicto_motor}"))

        if cond["en_neutral"]:
            hit_neu = _sin_direccion(ver_up)
            evaluaciones_reglas.append((hit_neu, f"Veredicto {veredicto_motor}"))

        if cond["en_senal_contraria"]:
            hit_contra = (
                ver_up.startswith("VENTA")
                if dir_norm == "LONG"
                else ver_up.startswith("COMPRA")
            )
            evaluaciones_reglas.append((hit_contra, f"Señal contraria ({veredicto_motor})"))

        if cond["en_quiebre_brusco"]:
            evaluaciones_reglas.append((quiebre_en_mi_dir, "Quiebre brusco de tendencia"))

        if cond["usar_confluencia_min"]:
            umbral_c = float(cond["confluencia_min"])
            hit_conf = bool(conf_a_favor is not None and conf_a_favor < umbral_c)
            etq_c = (
                f"Confluencia a favor {conf_a_favor:+.2f} < {umbral_c:.2f}"
                if conf_a_favor is not None
                else f"Confluencia < {umbral_c:.2f}"
            )
            evaluaciones_reglas.append((hit_conf, etq_c))

        if cond["usar_impulso_min"]:
            umbral_i = float(cond["impulso_min"])
            imp_val = res_base["impulso_pct"]
            hit_imp = bool(imp_val is not None and imp_val < umbral_i)
            etq_i = (
                f"Impulso {imp_val:.0f}% < {umbral_i:.0f}%"
                if imp_val is not None
                else f"Impulso < {umbral_i:.0f}%"
            )
            evaluaciones_reglas.append((hit_imp, etq_i))

        if not evaluaciones_reglas:
            return res_base

        if cond["logica"] == "Y":
            cumplida = all(flag for flag, _ in evaluaciones_reglas)
        else:
            cumplida = any(flag for flag, _ in evaluaciones_reglas)

        motivos_ok = [txt for flag, txt in evaluaciones_reglas if flag]
        res_base["cumplida"] = bool(cumplida)
        res_base["motivos_cumplidos"] = motivos_ok if cumplida else []
        return res_base

    @classmethod
    def validar_coherencia_precio_mercado(
        cls,
        *,
        precio_entrada: float | None,
        precio_ref: float | None,
        low_dia: float | None = None,
        high_dia: float | None = None,
        ticker: str = "",
        fecha_txt: str = "",
        max_desv_bloqueo: float = 0.50,
        max_desv_aviso: float = 0.20,
        operacion: str = "entrada",
    ) -> tuple[list[str], list[str]]:
        """
        Compara el precio de entrada (o de salida, según `operacion`) contra el precio real de mercado en la fecha indicada.
        - Desviación > 50% -> error bloqueante (previene precios irreales/typos como $132,442,400 o $5,000 en un activo de $180).
        - Desviación entre 20% y 50% -> aviso no bloqueante.
        """
        p_ent = _a_float_opt(precio_entrada)
        p_ref = _a_float_opt(precio_ref)
        if p_ent is None or p_ent <= 0.0 or p_ref is None or p_ref <= 0.0:
            return [], []

        desv = abs(p_ent - p_ref) / p_ref
        desv_pct = desv * 100.0
        tk_txt = f" para {ticker}" if str(ticker or "").strip() else ""
        f_txt = f" ({fecha_txt})" if str(fecha_txt or "").strip() else ""
        rango_txt = ""
        low_f = _a_float_opt(low_dia)
        high_f = _a_float_opt(high_dia)
        if low_f is not None and high_f is not None and low_f > 0.0 and high_f >= low_f:
            rango_txt = f" · rango {pares.texto(low_f, ticker)}–{pares.texto(high_f, ticker)}"

        if desv > float(max_desv_bloqueo):
            return (
                [
                    f"Precio de {operacion} irreal ({pares.texto(p_ent, ticker)}){tk_txt}{f_txt}: "
                    f"difiere un {desv_pct:,.0f}% del precio real de mercado ({pares.texto(p_ref, ticker)}{rango_txt}). "
                    f"Verifica y corrige el precio antes de {'cerrar' if operacion == 'salida' else 'registrar'}."
                ],
                [],
            )
        if desv > float(max_desv_aviso):
            return (
                [],
                [
                    f"El precio de {operacion} ({pares.texto(p_ent, ticker)}) está alejado ({desv_pct:.0f}%) del precio "
                    f"de referencia{tk_txt}{f_txt} ({pares.texto(p_ref, ticker)}{rango_txt})."
                ],
            )
        return [], []

    @classmethod
    def calcular_capital_disponible(
        cls,
        posiciones: list[dict] | None,
        *,
        capital_cuenta: float,
        excluir_pos_id: str | None = None,
        solo_ficticias: bool | None = None,
    ) -> dict:
        """Calcula el capital invertido en posiciones abiertas y el capital libre disponible para operar."""
        cap = max(0.0, float(capital_cuenta or 0.0))
        abiertas = [
            p
            for p in (posiciones or [])
            if isinstance(p, dict)
            and str(p.get("estado", "ABIERTA")).upper() == "ABIERTA"
            and (excluir_pos_id is None or str(p.get("id", "")) != str(excluir_pos_id))
            and (
                solo_ficticias is None
                or bool(p.get("ficticia", False)) == bool(solo_ficticias)
            )
        ]
        invertido = 0.0
        for p in abiertas:
            p_ent = _a_float_opt(p.get("precio_entrada"))
            qty = _a_float_opt(p.get("cantidad"))
            if p_ent is not None and qty is not None and p_ent > 0.0 and qty > 0.0:
                invertido += pares.ocupa_posicion(p)
        disponible = max(0.0, cap - invertido)
        deficit = max(0.0, invertido - cap)
        pct_inv = (invertido / cap * 100.0) if cap > 0.0 else 0.0
        pct_disp = (disponible / cap * 100.0) if cap > 0.0 else 0.0
        return {
            "capital_cuenta": round(cap, 2),
            "n_abiertas": len(abiertas),
            "capital_invertido": round(invertido, 2),
            "capital_disponible": round(disponible, 2),
            "deficit_capital": round(deficit, 2),
            "pct_invertido": round(pct_inv, 1),
            "pct_disponible": round(pct_disp, 1),
        }

    @classmethod
    def validar_riesgo_y_capital_posicion(
        cls,
        *,
        direccion: str,
        precio_entrada: float | None,
        cantidad: float | None,
        sl: float | None = None,
        posiciones_abiertas: list[dict] | None = None,
        gestion_riesgo_activa: bool = True,
        capital_cuenta: float = 25000.0,
        riesgo_pct: float = 0.005,
        exposicion_max_pct: float = 50.0,
        permitir_fraccionadas: bool = False,
        es_edicion: bool = False,
        pos_id_actual: str | None = None,
        cantidad_previa: float | None = None,
        sl_previo: float | None = None,
        precio_entrada_previo: float | None = None,
        solo_ficticias: bool | None = None,
        margen_riesgo: float = 0.0,
        ticker: str = "",
        apalancamiento: float | None = None,
    ) -> tuple[list[str], list[str]]:
        """
        Valida capital disponible, exposición máxima por operación, riesgo máximo (si hay SL)
        y regla de acciones fraccionadas cuando Gestión de Riesgo está activa.
        `margen_riesgo`: cuánto puede pasarse del riesgo máximo (0.05 = un 5 %) una compra que ya hiciste.
        Devuelve (errores_bloqueantes, avisos_no_bloqueantes).
        """
        if not gestion_riesgo_activa:
            return [], []

        p_ent = _a_float_opt(precio_entrada)
        qty = _a_float_opt(cantidad)
        cap = _a_float_opt(capital_cuenta)
        if (
            p_ent is None
            or p_ent <= 0.0
            or qty is None
            or qty <= 0.0
            or cap is None
            or cap <= 0.0
        ):
            return [], []

        clase_par = pares.clase(ticker)
        cambio = pares.cambio(ticker, p_ent) or 1.0
        acc = "" if clase_par else " acc"

        def _fmt_max_acc(monto: float, denom: float) -> str:
            if monto <= 0.0 or denom <= 0.0:
                return pares.cantidad_texto(0.0, ticker) if clase_par else "0"
            raw_acc = monto / denom
            if clase_par:
                return pares.cantidad_texto(pares.caben(raw_acc, ticker, True), ticker)
            if not permitir_fraccionadas:
                return f"{int(math.floor(raw_acc + 1e-9))}"
            acc_dec = math.floor(raw_acc * 100.0 + 1e-9) / 100.0
            return f"{acc_dec:.2f}"

        errores: list[str] = []
        avisos: list[str] = []

        # 1) Regla de acciones fraccionadas
        de_lote = clase_par == pares.DIVISA and abs(qty / pares.MICRO - round(qty / pares.MICRO)) > 1e-6
        if de_lote or (not clase_par and not permitir_fraccionadas and abs(qty - round(qty)) > 1e-4):
            cambio_qty = (
                not es_edicion
                or cantidad_previa is None
                or abs(qty - float(cantidad_previa)) > 1e-4
            )
            msg_frac = "Las divisas van de 0.01 en 0.01 lotes." if de_lote else (
                "Las acciones fraccionadas están desactivadas en 💼 Gestión de Riesgo. "
                "Ingresa una cantidad entera (o activa 'Permitir acciones fraccionadas')."
            )
            if cambio_qty:
                errores.append(msg_frac)
            else:
                avisos.append(msg_frac)

        cap_info = cls.calcular_capital_disponible(
            posiciones_abiertas,
            capital_cuenta=cap,
            excluir_pos_id=(pos_id_actual if es_edicion else None),
            solo_ficticias=solo_ficticias,
        )
        cap_disp = float(cap_info["capital_disponible"])
        inv_op = pares.ocupa(ticker, p_ent, qty, apalancamiento, orden=apalancamiento)
        p_ent_prev_f = _a_float_opt(precio_entrada_previo)
        p_base_prev = (
            float(p_ent_prev_f)
            if (p_ent_prev_f is not None and p_ent_prev_f > 0.0)
            else float(p_ent)
        )
        inv_prev = (
            pares.ocupa(ticker, p_base_prev, cantidad_previa, apalancamiento, orden=apalancamiento)
            if (es_edicion and cantidad_previa is not None and float(cantidad_previa) > 0.0)
            else 0.0
        )
        aumentando_tamano = (not es_edicion) or (inv_op > inv_prev + 0.01)

        # 2) Capital disponible suficiente para operar
        if inv_op > cap_disp + 0.01:
            max_acc_cap = _fmt_max_acc(cap_disp, pares.ocupa(ticker, p_ent, 1.0, apalancamiento, orden=apalancamiento))
            if cap_disp <= 0.01:
                msg_cap = (
                    f"Sin capital disponible para operar: ya tienes ${cap_info['capital_invertido']:,.2f} "
                    f"invertidos de tu cuenta de ${cap:,.2f}. Cierra/reduce una posición o ajusta el Capital de Cuenta."
                )
            else:
                msg_cap = (
                    f"Capital disponible insuficiente: esta operación requiere ${inv_op:,.2f}, "
                    f"pero solo tienes ${cap_disp:,.2f} disponibles "
                    f"(de ${cap:,.2f} · ${cap_info['capital_invertido']:,.2f} invertidos). "
                    f"Máximo a {pares.texto(p_ent, ticker)}: {max_acc_cap}{acc}."
                )
            if aumentando_tamano:
                errores.append(msg_cap)
            else:
                avisos.append(msg_cap)

        # 3) Exposición máxima por operación (%)
        exp_pct = max(1.0, min(100.0, float(exposicion_max_pct or 50.0)))
        tope_exp = cap * (exp_pct / 100.0)
        if inv_op > tope_exp + 0.01:
            pct_op = (inv_op / cap) * 100.0
            max_acc_exp = _fmt_max_acc(tope_exp, pares.ocupa(ticker, p_ent, 1.0, apalancamiento, orden=apalancamiento))
            msg_exp = (
                f"Excede la Exposición Máx. por Operación ({exp_pct:.0f}% = ${tope_exp:,.2f}): "
                f"esta operación invierte ${inv_op:,.2f} ({pct_op:.1f}%). "
                f"Máximo permitido a {pares.texto(p_ent, ticker)}: {max_acc_exp}{acc}."
            )
            if aumentando_tamano:
                errores.append(msg_exp)
            else:
                avisos.append(msg_exp)

        # 4) Riesgo máximo por operación (%) cuando existe SL válido
        dir_norm = _normalizar_direccion(direccion)
        sl_f = _a_float_opt(sl)
        r_pct = float(riesgo_pct or 0.0)
        if r_pct > 0.5:
            # Resguardo defensivo si algún llamador pasó porcentaje (ej. 1.0 en vez de 0.01)
            r_pct = r_pct / 100.0
        if sl_f is not None and sl_f > 0.0 and r_pct > 0.0:
            r_unit = (p_ent - sl_f) if dir_norm == "LONG" else (sl_f - p_ent)
            if r_unit > (1e-9 if not clase_par else 0.0):
                riesgo_op = r_unit * qty * cambio
                tope_riesgo = cap * r_pct
                if riesgo_op > tope_riesgo * (1.0 + margen_riesgo) + 0.01:
                    pct_r_op = (riesgo_op / cap) * 100.0
                    max_acc_r = _fmt_max_acc(tope_riesgo, r_unit * cambio)
                    msg_r = (
                        f"Excede el Riesgo Máx. por Operación ({r_pct * 100.0:.2f}% = ${tope_riesgo:,.2f}): "
                        f"con SL en {pares.texto(sl_f, ticker)} arriesgas ${riesgo_op:,.2f} ({pct_r_op:.2f}%). "
                        f"Máximo con este SL: {max_acc_r}{acc}."
                    )
                    sl_prev_f = _a_float_opt(sl_previo)
                    riesgo_prev = 0.0
                    if es_edicion and sl_prev_f is not None and sl_prev_f > 0.0 and cantidad_previa:
                        r_unit_p = (p_base_prev - sl_prev_f) if dir_norm == "LONG" else (sl_prev_f - p_base_prev)
                        riesgo_prev = max(0.0, r_unit_p) * float(cantidad_previa) * cambio
                    # Al abrir o aumentar cantidad/riesgo respecto a un SL previo -> bloquea;
                    # al agregar un SL protector por primera vez a una posición sin SL -> advierte sin bloquear.
                    if (not es_edicion) or aumentando_tamano or (
                        sl_prev_f is not None and sl_prev_f > 0.0 and riesgo_op > riesgo_prev + 0.01
                    ):
                        errores.append(msg_r)
                    else:
                        avisos.append(msg_r)

        return errores, avisos

    @classmethod
    def es_duplicada_abierta(
        cls,
        posiciones: list[dict] | None,
        *,
        ticker: str,
        direccion: str,
        precio_entrada: float,
        cantidad: float,
        sl: float | None = None,
        tp: float | None = None,
        entrada_ts: str | pd.Timestamp | None = None,
        exigir_misma_hora: bool = False,
        ficticia: bool | None = None,
    ) -> bool:
        tk = str(ticker or "").strip().upper()
        dir_norm = _normalizar_direccion(direccion)
        ts_nuevo = _normalizar_ts_ny(entrada_ts)

        def _eq_opt(a, b) -> bool:
            fa = _a_float_opt(a)
            fb = _a_float_opt(b)
            if fa is None and fb is None:
                return True
            if fa is None or fb is None:
                return False
            return abs(fa - fb) < (1e-9 if pares.clase(tk) else 1e-4)

        for p in (posiciones or []):
            if str(p.get("estado", "")).upper() != "ABIERTA":
                continue
            if ficticia is not None and bool(p.get("ficticia", False)) != bool(ficticia):
                continue
            if (
                str(p.get("ticker", "")).strip().upper() == tk
                and _normalizar_direccion(p.get("direccion")) == dir_norm
                and _eq_opt(p.get("precio_entrada"), precio_entrada)
                and _eq_opt(p.get("cantidad"), cantidad)
                and _eq_opt(p.get("sl"), sl)
                and _eq_opt(p.get("tp"), tp)
            ):
                if not exigir_misma_hora or ts_nuevo is None:
                    return True
                ts_ex = _normalizar_ts_ny(p.get("entrada_ts"))
                if ts_ex is not None and abs((ts_nuevo - ts_ex).total_seconds()) < 60.0:
                    return True
        return False

    @classmethod
    def evaluar_horario_mercado_ny(cls, valor=None) -> dict:
        """
        Evalúa si `valor` (o la hora actual NY si es None) cae dentro del horario
        regular de mercado (lunes a viernes, 09:30–16:00 NY).
        """
        ts = _normalizar_ts_ny(valor) if valor is not None else pd.Timestamp(cls.ahora_ny())
        if ts is None:
            ts = pd.Timestamp(cls.ahora_ny())
        hora_txt = ts.strftime("%Y-%m-%d %H:%M NY")
        es_fds = bool(ts.weekday() >= 5)
        festivo = "" if es_fds else sesion_bolsa.festivo(ts)
        cierre = sesion_bolsa.hora_cierre(ts)
        en_reg = bool((not es_fds) and not festivo and dt_time(9, 30) <= ts.time() <= cierre)
        if en_reg:
            motivo = ""
        elif es_fds:
            motivo = (
                f"Fuera de horario de mercado ({hora_txt} · fin de semana). "
                "La bolsa opera de lunes a viernes, 09:30–16:00 NY."
            )
        elif festivo:
            motivo = f"Fuera de horario de mercado ({hora_txt} · la bolsa no abre: {festivo})."
        elif cierre != sesion_bolsa.CIERRE_NORMAL:
            motivo = (
                f"Fuera de horario regular de mercado ({hora_txt}). "
                f"Este día la bolsa cierra antes: la sesión es de 09:30–{cierre.strftime('%H:%M')} NY."
            )
        else:
            motivo = (
                f"Fuera de horario regular de mercado ({hora_txt}). "
                "La sesión regular es de 09:30–16:00 NY (lunes a viernes)."
            )
        return {
            "en_horario_regular": en_reg,
            "es_fin_de_semana": es_fds,
            "hora_ny_txt": hora_txt,
            "motivo": motivo,
        }

    @classmethod
    @_con_bloqueo_pos
    def abrir_posicion(
        cls,
        *,
        ticker: str,
        direccion: str,
        precio_entrada: float,
        cantidad: float,
        sl: float | None = None,
        tp: float | None = None,
        marco: str = "5m",
        setup: str = "-",
        entrada_ts: str | pd.Timestamp | None = None,
        nota: str = "",
        condiciones_cierre: dict | None = None,
        params_riesgo: dict | None = None,
        ignorar_limites_riesgo: bool = False,
        permitir_duplicado: bool = False,
        horario_extendido: bool = True,
        permitir_fuera_mercado: bool = False,
        ficticia: bool = False,
        contexto_entrada: dict | None = None,
        plan_entrada: dict | None = None,
        contar_vela_de_entrada: bool = False,
        portafolio_id: str | None = None,
        margen_riesgo: float = 0.0,
        salida_por_partes: bool = True,
        apalancamiento: float | None = None,
        comision: float | None = None,
    ) -> dict:
        """Abre una posición. `salida_por_partes`: el modo de salida, que conserva hasta cerrarse. `comision`: lo que
        cobró el bróker por la compra (USD), que se resta del resultado al cerrarla, en proporción a lo que se vende.

        `contar_vela_de_entrada`: la hora la escribió el usuario (no es la de la última vela cerrada, como desde el
        Radar o en Replay), así que la vela de 5m que empieza justo a esa hora ya vigila el Stop y el objetivo."""
        tk = str(ticker or "").strip().upper()
        p_ent = _a_float_opt(precio_entrada)
        qty = _a_float_opt(cantidad)
        if not tk:
            raise ValueError("El ticker no puede estar vacío.")

        dir_norm = _normalizar_direccion(direccion)
        sl_f = _a_float_opt(sl)
        sl_f = sl_f if (sl_f is not None and sl_f > 0.0) else None
        tp_f = _a_float_opt(tp)
        tp_f = tp_f if (tp_f is not None and tp_f > 0.0) else None

        errores = cls.validar_niveles_posicion(
            direccion=dir_norm,
            precio_entrada=p_ent,
            sl=sl_f,
            tp=tp_f,
            cantidad=qty,
            es_apertura=True,
            ticker=tk,
        )
        cond_norm = normalizar_condiciones_cierre(condiciones_cierre)
        errores.extend(cls.validar_condiciones_cierre(cond_norm))
        if errores:
            raise ValueError(" ".join(errores))

        ahora_ny_dt = cls.ahora_ny()
        ahora_ny = pd.Timestamp(ahora_ny_dt)
        ts_obj = _normalizar_ts_ny(entrada_ts)
        if ts_obj is None:
            ts_obj = pd.Timestamp(ahora_ny_dt.replace(microsecond=0))
        if ts_obj > ahora_ny + pd.Timedelta(minutes=2):
            raise ValueError(
                "La fecha y hora de entrada no pueden estar en el futuro."
            )
        if not permitir_fuera_mercado and (motivo := cls.motivo_mercado_cerrado(tk, ts_obj, horario_extendido=horario_extendido)):
            raise FueraDeMercado(motivo)
        ts_iso = ts_obj.isoformat()
        vigilar_desde = (ts_obj - pd.Timedelta(seconds=1)).isoformat() if contar_vela_de_entrada else ts_iso

        posiciones = cls.cargar_posiciones()
        if (
            not ignorar_limites_riesgo
            and isinstance(params_riesgo, dict)
            and bool(params_riesgo.get("gestion_riesgo_activa", False))
        ):
            errs_riesgo, _ = cls.validar_riesgo_y_capital_posicion(
                direccion=dir_norm,
                precio_entrada=float(p_ent),
                cantidad=float(qty),
                sl=sl_f,
                posiciones_abiertas=posiciones,
                gestion_riesgo_activa=True,
                capital_cuenta=float(params_riesgo.get("capital", 25000.0)),
                riesgo_pct=float(params_riesgo.get("riesgo_pct", 0.005)),
                exposicion_max_pct=float(params_riesgo.get("exposicion_max_pct", 50.0)),
                permitir_fraccionadas=bool(params_riesgo.get("permitir_fraccionadas", False)),
                es_edicion=False,
                solo_ficticias=bool(ficticia),
                margen_riesgo=margen_riesgo,
                ticker=tk,
                apalancamiento=apalancamiento,
            )
            if errs_riesgo:
                raise LimiteDeRiesgo(" ".join(errs_riesgo))
        duplicada_exacta = cls.es_duplicada_abierta(
            # La misma compra para dos portafolios guardados son dos posiciones.
            [p for p in posiciones if not portafolio_id or p.get("portafolio_id") in (None, "", portafolio_id)],
            ticker=tk,
            direccion=dir_norm,
            precio_entrada=float(p_ent),
            cantidad=float(qty),
            sl=sl_f,
            tp=tp_f,
            entrada_ts=ts_iso,
            exigir_misma_hora=bool(permitir_duplicado),
            ficticia=bool(ficticia),
        )
        if duplicada_exacta:
            etq_dup = " ficticia" if ficticia else ""
            raise ValueError(
                f"Ya existe una posición abierta{etq_dup} idéntica en {tk} ({dir_norm}). "
                "Cambia el precio, la cantidad o la hora si deseas registrar otra entrada."
            )

        nueva = {
            "id": f"pos_{uuid.uuid4().hex[:8]}",
            "ticker": tk,
            "direccion": dir_norm,
            "estado": "ABIERTA",
            "ficticia": bool(ficticia),
            "marco": str(marco or "5m").strip() or "5m",
            "setup": str(setup or "-").strip() or "-",
            "cantidad": float(qty),
            "precio_entrada": float(p_ent),
            "sl_inicial": sl_f,
            "sl": sl_f,
            "tp": tp_f,
            "entrada_ts": ts_iso,
            "sl_vigilado_desde": vigilar_desde,
            "tp_vigilado_desde": vigilar_desde,
            "sl_ignorado_ts": "",
            "tp_ignorado_ts": "",
            "condiciones_cierre": cond_norm,
            "condicion_ignorada_ts": "",
            "en_breakeven": False,
            "nota": str(nota or "").strip(),
            "salida_ts": "",
            "precio_salida": None,
            "motivo_cierre": "",
            "pnl_usd_realizado": None,
            "pnl_pct_realizado": None,
            "r_realizado": None,
        }
        if isinstance(contexto_entrada, dict) and contexto_entrada:
            nueva["contexto_entrada"] = dict(contexto_entrada)
        if isinstance(plan_entrada, dict) and plan_entrada.get("tramos"):
            # Las partes hechas se deducen de las acciones compradas en total (no de las que quedan abiertas).
            nueva["plan_entrada"] = {**plan_entrada, "acciones_compradas": float(qty)}
        if pares.clase(tk) == pares.DIVISA:
            nueva["apalancamiento"] = float(apalancamiento or pares.APALANCAMIENTO)
        elif apalancamiento and float(apalancamiento) > 1.0:
            # ⚖️ Operación apalancada: retiene solo el margen de tu capital.
            nueva["apalancamiento"] = float(apalancamiento)
        if not salida_por_partes:
            nueva["salida_por_partes"] = False
        if portafolio_id:
            nueva["portafolio_id"] = str(portafolio_id)
        if (com := _comision(comision)) > 0.0:
            nueva["comision"] = com
        posiciones.append(nueva)
        cls.guardar_posiciones(posiciones)
        return nueva

    @classmethod
    @_con_bloqueo_pos
    def enlazar_portafolio(cls, pos_id: str, portafolio_id: str | None, marco: str | None = None) -> None:
        """La posición, con las ventas parciales que ya tenga, pasa a ser de ese portafolio (o de ninguno).

        Con `marco`, la posición (no sus ventas ya hechas) se vigila desde ahora en ese."""
        posiciones = cls.cargar_posiciones()
        for p in posiciones:
            if pos_id in (p["id"], p.get("posicion_origen_id")):
                p["portafolio_id"] = portafolio_id
            if marco and p["id"] == pos_id:
                p["marco"] = marco
        cls.guardar_posiciones(posiciones)

    @classmethod
    @_con_bloqueo_pos
    def soltar_portafolios(cls, ids: list[str]) -> None:
        """Al borrar esos portafolios, sus posiciones se quedan como están, sin ser de ninguno."""
        posiciones = cls.cargar_posiciones()
        suyas = [p for p in posiciones if p.get("portafolio_id") in ids]
        for p in suyas:
            del p["portafolio_id"]
        if suyas:
            cls.guardar_posiciones(posiciones)

    @classmethod
    @_con_bloqueo_pos
    def actualizar_posicion(
        cls,
        pos_id: str,
        *,
        precio_entrada: float | None = None,
        sl: float | None = ...,
        tp: float | None = ...,
        cantidad: float | None = None,
        nota: str | None = None,
        en_breakeven: bool | None = None,
        condiciones_cierre: dict | None = ...,
        params_riesgo: dict | None = None,
        ignorar_limites_riesgo: bool = False,
        ts_referencia_iso: str | pd.Timestamp | None = None,
        precio_actual_ref: float | None = None,
        corrige_sl_inicial: bool = False,
        comision: float | None = None,
    ) -> dict | None:
        """`precio_actual_ref`: para no aceptar un Stop nuevo que el precio ya haya pasado. `corrige_sl_inicial`: el Stop
        anterior estaba mal escrito, así que el R se mide desde el nuevo. `comision`: la comisión de entrada que aún no
        se ha cobrado (0 la quita)."""
        posiciones = cls.cargar_posiciones()
        ts_ref_obj = _normalizar_ts_ny(ts_referencia_iso)
        ts_ref_str = (
            ts_ref_obj.isoformat()
            if ts_ref_obj is not None
            else datetime.now(TZ_NY).replace(microsecond=0).isoformat()
        )

        actualizada = None
        for p in posiciones:
            if p["id"] != pos_id:
                continue
            p_ent_prev = float(p["precio_entrada"])
            p_ent_cand = p_ent_prev if precio_entrada is None else _a_float_opt(precio_entrada)
            sl_cand = p.get("sl")
            if sl is not ...:
                sl_n = _a_float_opt(sl)
                sl_cand = sl_n if (sl_n is not None and sl_n > 0.0) else None
            tp_cand = p.get("tp")
            if tp is not ...:
                tp_n = _a_float_opt(tp)
                tp_cand = tp_n if (tp_n is not None and tp_n > 0.0) else None
            qty_cand = p.get("cantidad") if cantidad is None else _a_float_opt(cantidad)

            errores = cls.validar_niveles_posicion(
                direccion=str(p.get("direccion", "LONG")),
                precio_entrada=p_ent_cand,
                sl=sl_cand,
                tp=tp_cand,
                cantidad=qty_cand,
                es_apertura=False,
                precio_actual_ref=precio_actual_ref if sl_cand != p.get("sl") else None,
                ticker=p["ticker"],
            )
            cond_cand = None
            if condiciones_cierre is not ...:
                cond_cand = normalizar_condiciones_cierre(condiciones_cierre)
                errores.extend(cls.validar_condiciones_cierre(cond_cand))
            if (
                not ignorar_limites_riesgo
                and isinstance(params_riesgo, dict)
                and bool(params_riesgo.get("gestion_riesgo_activa", False))
            ):
                errs_riesgo_e, _ = cls.validar_riesgo_y_capital_posicion(
                    direccion=str(p.get("direccion", "LONG")),
                    precio_entrada=p_ent_cand,
                    cantidad=qty_cand,
                    sl=sl_cand,
                    posiciones_abiertas=posiciones,
                    gestion_riesgo_activa=True,
                    capital_cuenta=float(params_riesgo.get("capital", 25000.0)),
                    riesgo_pct=float(params_riesgo.get("riesgo_pct", 0.005)),
                    exposicion_max_pct=float(params_riesgo.get("exposicion_max_pct", 50.0)),
                    permitir_fraccionadas=bool(params_riesgo.get("permitir_fraccionadas", False)),
                    es_edicion=True,
                    pos_id_actual=pos_id,
                    cantidad_previa=float(p.get("cantidad") or 0.0),
                    sl_previo=_a_float_opt(p.get("sl")),
                    precio_entrada_previo=p_ent_prev,
                    solo_ficticias=bool(p.get("ficticia", False)),
                    ticker=p["ticker"],
                    apalancamiento=p.get("apalancamiento"),
                )
                errores.extend(errs_riesgo_e)
            if errores:
                raise ValueError(" ".join(errores))

            if precio_entrada is not None and p_ent_cand is not None and p_ent_cand > 0.0:
                p["precio_entrada"] = pares.exacto(p_ent_cand, p["ticker"])
            if sl is not ... and sl_cand != p.get("sl"):
                p["sl"] = sl_cand
                p["sl_vigilado_desde"] = ts_ref_str
                p["sl_ignorado_ts"] = ""
                if sl_cand is not None:
                    dir_p = _normalizar_direccion(p.get("direccion"))
                    p_ent_f = float(p["precio_entrada"])
                    dist_cand = (p_ent_f - sl_cand) if dir_p == "LONG" else (sl_cand - p_ent_f)
                    sl_ini_prev = _a_float_opt(p.get("sl_inicial"))
                    dist_prev = (
                        ((p_ent_f - sl_ini_prev) if dir_p == "LONG" else (sl_ini_prev - p_ent_f))
                        if sl_ini_prev is not None
                        else -1.0
                    )
                    # Un Stop más lejano que el inicial, o corregido, es el riesgo de verdad: el R se mide con él.
                    if dist_cand > 1e-9 and (corrige_sl_inicial or dist_cand > dist_prev + 1e-9):
                        p["sl_inicial"] = sl_cand
            if tp is not ... and tp_cand != p.get("tp"):
                p["tp"] = tp_cand
                p["tp_vigilado_desde"] = ts_ref_str
                p["tp_ignorado_ts"] = ""
            if comision is not None:
                if (com := _comision(comision)) > 0.0:
                    p["comision"] = com
                else:
                    p.pop("comision", None)
            if cantidad is not None and qty_cand is not None and qty_cand > 0.0:
                # Corregir la cantidad a mano también corrige lo comprado del plan de entrada por partes.
                delta_qty = float(qty_cand) - float(p.get("cantidad") or 0.0)
                plan_e = p.get("plan_entrada")
                if abs(delta_qty) > (1e-9 if pares.clase(p["ticker"]) else 1e-6) and isinstance(plan_e, dict):
                    compradas = plan_e.get("acciones_compradas")
                    if isinstance(compradas, (int, float)):
                        p["plan_entrada"] = {
                            **plan_e,
                            "acciones_compradas": pares.redondear_cantidad(max(float(qty_cand), float(compradas) + delta_qty), p["ticker"]),
                        }
                p["cantidad"] = float(qty_cand)
            if nota is not None:
                p["nota"] = str(nota).strip()
            if en_breakeven is not None:
                p["en_breakeven"] = bool(en_breakeven)
            elif precio_entrada is not None or sl is not ...:
                p["en_breakeven"] = bool(
                    p.get("sl") is not None
                    and abs(float(p["sl"]) - float(p["precio_entrada"])) < pares.tolerancia(p["precio_entrada"], p["ticker"])
                )
            if cond_cand is not None:
                if cond_cand != normalizar_condiciones_cierre(p.get("condiciones_cierre")):
                    p["condicion_ignorada_ts"] = ""
                p["condiciones_cierre"] = cond_cand
            _terminar_entrada_si_protegida(p)
            if precio_entrada is not None or sl is not ...:
                _reajustar_entrada(p, p_ent_prev)
            actualizada = dict(p)
            break

        if actualizada is not None:
            cls.guardar_posiciones(posiciones)
        return actualizada

    @classmethod
    def motivo_mercado_cerrado(cls, ticker: str, ts: pd.Timestamp, *, horario_extendido: bool = True) -> str:
        """Por qué no se pudo operar ese activo a esa hora (hora de Nueva York); «» si el mercado estaba abierto."""
        clase_par = pares.clase(ticker)
        if clase_par:
            # Las criptos no cierran nunca; las divisas, solo el fin de semana; los índices, también un rato cada día.
            return pares.horario_texto(clase_par) if pares.descansa(ts, clase_par) else ""
        if cls.es_fin_de_semana_ny(ts):
            return (
                "La bolsa no opera los fines de semana (sábado/domingo). "
                "Registra la entrada en un día hábil (lunes a viernes) o habilita operación fuera de mercado."
            )
        if sesion_bolsa.festivo(ts):
            return (
                f"La bolsa no abre el {ts.strftime('%d/%m')} ({sesion_bolsa.festivo(ts)}). "
                "Registra la entrada en un día hábil o habilita operación fuera de mercado."
            )
        if not cls.es_horario_bolsa_ny(ts, horario_extendido=horario_extendido):
            fin_h = (sesion_bolsa.hora_cierre_extendido if horario_extendido else sesion_bolsa.hora_cierre)(ts)
            rango_h = f"{'04:00' if horario_extendido else '09:30'}–{fin_h.strftime('%H:%M')} NY"
            return f"La bolsa no opera a las {ts.strftime('%H:%M')} NY. Horario permitido: {rango_h}."
        return ""

    @classmethod
    @_con_bloqueo_pos
    def cambiar_apalancamiento(cls, pos_id: str, valor: float) -> int:
        """⚖️ Corrige el apalancamiento de una posición, abierta o cerrada: en todas sus partes, porque una operación tiene uno solo.
        Solo cambia el capital que retiene, no lo que gana o pierde. Devuelve en cuántas se corrigió."""
        nuevo = float(valor)
        if not 1.0 <= nuevo <= 1000.0:
            raise ValueError("El apalancamiento va de ×1 a ×1000.")
        posiciones = cls.cargar_posiciones()
        pos = next((p for p in posiciones if p["id"] == pos_id), None)
        if pos is None:
            return 0
        raiz = pos.get("posicion_origen_id") or pos_id
        suyas = [p for p in posiciones if p["id"] == raiz or p.get("posicion_origen_id") == raiz]
        if nuevo > 1.0 and any(p.get("portafolio_id") for p in suyas):
            raise ValueError("Las posiciones de un portafolio guardado van sin apalancamiento.")
        for p in suyas:
            # Como al abrirla: una divisa lleva siempre el suyo; lo demás, solo si se apalancó.
            if nuevo > 1.0 or pares.clase(p["ticker"]) == pares.DIVISA:
                p["apalancamiento"] = nuevo
            else:
                p.pop("apalancamiento", None)
        cls.guardar_posiciones(posiciones)
        return len(suyas)

    @classmethod
    @_con_bloqueo_pos
    def cambiar_salida_ts(cls, pos_id: str, salida_ts: str | pd.Timestamp, *, horario_extendido: bool = False) -> dict | None:
        """Corrige la fecha y hora de salida de una operación cerrada (hora de Nueva York): con el mercado abierto, nunca en el
        futuro ni antes de su entrada. No toca el capital (lo reordena `capital_cuenta.al_mover_cierre`). Devuelve la
        posición o None."""
        nuevo = _normalizar_ts_ny(salida_ts)
        if nuevo is None:
            raise ValueError("La fecha y hora de salida no son válidas.")
        if nuevo > pd.Timestamp(cls.ahora_ny()) + pd.Timedelta(minutes=2):
            raise ValueError("La fecha y hora de salida no pueden estar en el futuro.")
        posiciones = cls.cargar_posiciones()
        pos = next((p for p in posiciones if p["id"] == pos_id and str(p.get("estado", "")).upper() == "CERRADA"), None)
        if pos is None:
            return None
        if motivo := cls.motivo_mercado_cerrado(pos["ticker"], nuevo, horario_extendido=horario_extendido):
            raise ValueError(motivo)
        entrada = _normalizar_ts_ny(pos.get("entrada_ts"))
        if entrada is not None and nuevo < entrada:
            raise ValueError(f"La salida no puede ser antes de la entrada ({entrada.strftime('%d/%m/%Y %H:%M')} NY).")
        pos["salida_ts"] = nuevo.isoformat()
        cls.guardar_posiciones(posiciones)
        return pos

    @classmethod
    @_con_bloqueo_pos
    def cambiar_entrada_ts(cls, pos_id: str, entrada_ts: str | pd.Timestamp, *, horario_extendido: bool = False) -> dict | None:
        """Corrige la fecha y hora de entrada de una posición abierta (hora de Nueva York). No puede estar en el futuro ni
        después de sus compras añadidas o de sus ventas parciales, que también la llevan. El Stop y el objetivo se vigilan
        desde la vela de 5m que empieza a esa hora, salvo que los cambiaras después. Devuelve la posición o None."""
        nuevo = _normalizar_ts_ny(entrada_ts)
        if nuevo is None:
            raise ValueError("La fecha y hora de entrada no son válidas.")
        if nuevo > pd.Timestamp(cls.ahora_ny()) + pd.Timedelta(minutes=2):
            raise ValueError("La fecha y hora de entrada no pueden estar en el futuro.")
        posiciones = cls.cargar_posiciones()
        pos = next((p for p in posiciones if p["id"] == pos_id and str(p.get("estado", "")).upper() == "ABIERTA"), None)
        if pos is None:
            return None
        if motivo := cls.motivo_mercado_cerrado(pos["ticker"], nuevo, horario_extendido=horario_extendido):
            raise ValueError(motivo)
        previo = _normalizar_ts_ny(pos.get("entrada_ts"))
        despues = [
            (t, "una compra que añadiste")
            for t in (_normalizar_ts_ny(h.get("ts")) for h in pos.get("historial_scale_in") or [] if isinstance(h, dict))
            if t is not None
        ] + [
            (t, "una venta parcial")
            for t in (
                _normalizar_ts_ny(v.get("salida_ts"))
                for v in posiciones
                if v.get("posicion_origen_id") == pos_id and str(v.get("estado", "")).upper() == "CERRADA"
            )
            if t is not None
        ]
        if despues and nuevo > (primero := min(despues, key=lambda x: x[0]))[0]:
            raise ValueError(
                f"La entrada no puede ser después de {primero[1]} ({primero[0].strftime('%d/%m/%Y %H:%M')} NY)."
            )
        iso = nuevo.isoformat()
        vigilar = (nuevo - pd.Timedelta(seconds=1)).isoformat()
        for p in posiciones:
            if p["id"] == pos_id:
                p["entrada_ts"] = iso
                for clave in ("sl_vigilado_desde", "tp_vigilado_desde"):
                    desde = _normalizar_ts_ny(p.get(clave))
                    # Desde la entrada de antes (no lo cambiaste después), o antes de la nueva: pasa a la nueva.
                    if desde is None or (previo is not None and desde <= previo) or desde < nuevo:
                        p[clave] = vigilar
            elif p.get("posicion_origen_id") == pos_id and previo is not None and _normalizar_ts_ny(p.get("entrada_ts")) == previo:
                p["entrada_ts"] = iso
        cls.guardar_posiciones(posiciones)
        return next((p for p in cls.cargar_posiciones() if p["id"] == pos_id), None)

    @classmethod
    @_con_bloqueo_pos
    def anadir_a_posicion(
        cls,
        pos_id: str,
        *,
        cantidad_extra: float,
        precio_extra: float,
        nota_extra: str | None = None,
        params_riesgo: dict | None = None,
        ignorar_limites_riesgo: bool = False,
        ts_referencia_iso: str | pd.Timestamp | None = None,
        parte_plan: int | None = None,
        margen_riesgo: float = 0.0,
        plan_nuevo: dict | None = None,
        niveles: tuple[float | None, float | None] | None = None,
        comision: float | None = None,
    ) -> dict | None:
        """Añade acciones (scale-in) a una posición abierta recalculando su precio promedio ponderado.

        `parte_plan`: número de la parte del plan de entrada escalonada que se está confirmando (si la hay).
        `plan_nuevo`: el plan por partes de la operación con la que se promedia (ya contado desde su precio): si la
        posición no tiene partes pendientes, sus partes se añaden a las de ella (`partes_entrada.anadir_plan`).
        `niveles`: (Stop, objetivo) nuevos de la posición, escritos o recalculados al promediar (None: sin él); sin `niveles`,
        se quedan los que tenga. Se validan con el precio medio que quedará, y el riesgo se mide ya con ese Stop."""
        qty_add = _a_float_opt(cantidad_extra)
        px_add = _a_float_opt(precio_extra)
        if qty_add is None or qty_add <= 0.0:
            raise ValueError("La cantidad a añadir debe ser mayor a 0.")
        if px_add is None or px_add <= 0.0:
            raise ValueError("El precio de la adición debe ser mayor a 0.")

        posiciones = cls.cargar_posiciones()
        ts_obj = _normalizar_ts_ny(ts_referencia_iso)
        ts_str = ts_obj.isoformat() if ts_obj is not None else cls.ahora_ny().replace(microsecond=0).isoformat()

        actualizada = None
        for p in posiciones:
            if p["id"] != pos_id or str(p.get("estado", "")).upper() != "ABIERTA":
                continue
            qty_prev = float(p["cantidad"])
            px_prev = float(p["precio_entrada"])
            qty_nueva = pares.redondear_cantidad(qty_prev + float(qty_add), p["ticker"])
            # Una posición que ya tiene fracciones se puede completar aunque hayas apagado las fraccionadas.
            fraccionadas = bool((params_riesgo or {}).get("permitir_fraccionadas", False)) or abs(qty_prev - round(qty_prev)) > 1e-4
            px_prom = pares.exacto(((qty_prev * px_prev) + (float(qty_add) * float(px_add))) / qty_nueva, p["ticker"])
            sl_prev, tp_prev = _a_float_opt(p.get("sl")), _a_float_opt(p.get("tp"))
            sl_ef, tp_ef = niveles if niveles is not None else (sl_prev, tp_prev)
            sl_ef = _a_float_opt(sl_ef) if sl_ef else None
            tp_ef = _a_float_opt(tp_ef) if tp_ef else None

            errores = cls.validar_niveles_posicion(
                direccion=str(p.get("direccion", "LONG")),
                precio_entrada=px_prom,
                sl=sl_ef,
                tp=tp_ef,
                cantidad=qty_nueva,
                es_apertura=False,
                ticker=p["ticker"],
            )
            solo_riesgo = not errores
            if (
                not ignorar_limites_riesgo
                and isinstance(params_riesgo, dict)
                and bool(params_riesgo.get("gestion_riesgo_activa", False))
            ):
                if (
                    not fraccionadas
                    and not pares.clase(p["ticker"])
                    and abs(float(qty_add) - round(float(qty_add))) > 1e-4
                ):
                    errores.append(
                        "Las acciones fraccionadas están desactivadas en 💼 Gestión de Riesgo. "
                        "Ingresa una cantidad entera para añadir (o activa 'Permitir acciones fraccionadas')."
                    )
                errs_riesgo_s, _ = cls.validar_riesgo_y_capital_posicion(
                    direccion=str(p.get("direccion", "LONG")),
                    precio_entrada=px_prom,
                    cantidad=qty_nueva,
                    sl=sl_ef,
                    posiciones_abiertas=posiciones,
                    gestion_riesgo_activa=True,
                    capital_cuenta=float(params_riesgo.get("capital", 25000.0)),
                    riesgo_pct=float(params_riesgo.get("riesgo_pct", 0.005)),
                    exposicion_max_pct=float(params_riesgo.get("exposicion_max_pct", 50.0)),
                    permitir_fraccionadas=fraccionadas,
                    es_edicion=True,
                    pos_id_actual=pos_id,
                    cantidad_previa=qty_prev,
                    sl_previo=sl_prev,
                    precio_entrada_previo=px_prev,
                    solo_ficticias=bool(p.get("ficticia", False)),
                    margen_riesgo=margen_riesgo,
                    ticker=p["ticker"],
                    apalancamiento=p.get("apalancamiento"),
                )
                for e_r in errs_riesgo_s:
                    if e_r not in errores:
                        errores.append(e_r)
            if errores:
                raise (LimiteDeRiesgo if solo_riesgo else ValueError)(" ".join(errores))

            p["cantidad"] = qty_nueva
            p["precio_entrada"] = px_prom
            if niveles is not None:
                # Los nuevos de la posición: se vigilan desde ahora, y un Stop más lejano que el inicial es el riesgo de verdad.
                if sl_ef != sl_prev:
                    p["sl"], p["sl_vigilado_desde"], p["sl_ignorado_ts"] = sl_ef, ts_str, ""
                    lado = 1.0 if _normalizar_direccion(p.get("direccion")) == "LONG" else -1.0
                    ini = _a_float_opt(p.get("sl_inicial"))
                    if sl_ef is not None and (ini is None or (ini - sl_ef) * lado > 1e-9):
                        p["sl_inicial"] = sl_ef
                if tp_ef != tp_prev:
                    p["tp"], p["tp_vigilado_desde"], p["tp_ignorado_ts"] = tp_ef, ts_str, ""
            p["en_breakeven"] = bool(
                p.get("sl") is not None and abs(float(p["sl"]) - px_prom) < pares.tolerancia(px_prom, p["ticker"])
            )
            hist_si = p.get("historial_scale_in")
            if not isinstance(hist_si, list):
                hist_si = []
            hist_si.append(
                {
                    "ts": ts_str,
                    "cantidad": pares.redondear_cantidad(qty_add, p["ticker"]),
                    "precio": pares.exacto(px_add, p["ticker"]),
                    "precio_promedio": px_prom,
                    **({"comision": com_add} if (com_add := _comision(comision)) > 0.0 else {}),
                }
            )
            p["historial_scale_in"] = hist_si
            # 💸 Lo que cobró el bróker por esta compra se suma a lo que la posición lleva sin cobrar.
            if com_add > 0.0:
                p["comision"] = round(float(p.get("comision") or 0.0) + com_add, 2)
            plan_e = p.get("plan_entrada")
            from nucleo import partes_entrada

            combinado = (
                partes_entrada.anadir_plan(plan_e, plan_nuevo, qty_prev, px_prev, qty_add, px_add, ts_str, p["ticker"])
                if plan_nuevo and not parte_plan and not partes_entrada.quedan_partes(plan_e)
                else None
            )
            if combinado:
                p["plan_entrada"] = combinado
            elif isinstance(plan_e, dict):
                hechas = [int(x) for x in (plan_e.get("entradas") or [1])]
                if parte_plan and int(parte_plan) not in hechas:
                    hechas.append(int(parte_plan))
                compradas = plan_e.get("acciones_compradas")
                base = float(compradas) if isinstance(compradas, (int, float)) else float(qty_prev)
                p["plan_entrada"] = {
                    **plan_e,
                    "entradas": sorted(hechas),
                    "acciones_compradas": pares.redondear_cantidad(base + float(qty_add), p["ticker"]),
                }
            if nota_extra is not None and str(nota_extra).strip():
                nota_prev = str(p.get("nota", "") or "").strip()
                nota_add = str(nota_extra).strip()
                p["nota"] = f"{nota_prev} | {nota_add}" if nota_prev else nota_add
            actualizada = dict(p)
            break

        if actualizada is not None:
            cls.guardar_posiciones(posiciones)
        return actualizada

    @classmethod
    def descartar_parte_plan(cls, pos_id: str, parte: int | None = None, todas: bool = False) -> dict | None:
        """Marca una parte del plan de entrada escalonada como descartada (no se volverá a proponer).

        Con `todas`, da la entrada por terminada: descarta todas las partes que no hayas hecho."""
        posiciones = cls.cargar_posiciones()
        actualizada = None
        for p in posiciones:
            if p["id"] != pos_id or str(p.get("estado", "")).upper() != "ABIERTA":
                continue
            plan_e = p.get("plan_entrada")
            if not isinstance(plan_e, dict):
                return None
            desc = [int(x) for x in (plan_e.get("descartadas") or [])]
            if todas:
                hechas = {int(x) for x in (plan_e.get("entradas") or [1])}
                for t in plan_e.get("tramos") or []:
                    n = int(t.get("parte") or 0)
                    if n and n not in hechas and n not in desc:
                        desc.append(n)
            elif parte and int(parte) not in desc:
                desc.append(int(parte))
            p["plan_entrada"] = {**plan_e, "descartadas": sorted(desc), **({"terminada": True, "por_stop": False} if todas else {})}
            actualizada = dict(p)
            break
        if actualizada is not None:
            cls.guardar_posiciones(posiciones)
        return actualizada

    @classmethod
    @_con_bloqueo_pos
    def mover_sl_breakeven(
        cls,
        pos_id: str,
        ts_referencia_iso: str | pd.Timestamp | None = None,
    ) -> dict | None:
        posiciones = cls.cargar_posiciones()
        for p in posiciones:
            if p["id"] == pos_id and p["estado"] == "ABIERTA":
                return cls.actualizar_posicion(
                    pos_id,
                    sl=float(p["precio_entrada"]),
                    en_breakeven=True,
                    ts_referencia_iso=ts_referencia_iso,
                )
        return None

    @classmethod
    def calcular_niveles_trailing_sl(
        cls,
        pos: dict | None,
        *,
        df_marco: pd.DataFrame | None = None,
        precio_actual: float | None = None,
    ) -> list[dict]:
        """
        Calcula niveles dinámicos/estructurales sugeridos de Trailing Stop (+1R, SuperTrend,
        EMA 9, EMA 21 y Mín./Máx. de la última vela) cuando la posición va a favor y el nivel
        mejora (ajusta) estrictamente el SL actual sin cruzar el precio actual ni el TP.
        """
        if not isinstance(pos, dict):
            return []

        p_ent = _a_float_opt(pos.get("precio_entrada"))
        p_act = _a_float_opt(
            precio_actual if precio_actual is not None else pos.get("precio_actual")
        )
        if p_ent is None or p_ent <= 0.0 or p_act is None or p_act <= 0.0:
            return []

        tk = str(pos.get("ticker") or "")
        tol, salto, minimo = pares.tolerancia(p_ent, tk), pares.tolerancia(p_ent, tk, 0.005), pares.tolerancia(p_ent, tk, 1e-6)
        dir_norm = _normalizar_direccion(pos.get("direccion"))
        en_ganancia = (p_act > p_ent + minimo) if dir_norm == "LONG" else (p_act < p_ent - minimo)
        if not en_ganancia:
            return []

        sl_actual = _a_float_opt(pos.get("sl"))
        sl_actual = sl_actual if (sl_actual is not None and sl_actual > 0.0) else None
        tp_actual = _a_float_opt(pos.get("tp"))
        tp_actual = tp_actual if (tp_actual is not None and tp_actual > 0.0) else None
        qty = _a_float_opt(pos.get("cantidad"))
        r_unit = cls.calcular_riesgo_unitario_inicial(pos)

        def _ultimo_val(col: str) -> float | None:
            if not isinstance(df_marco, pd.DataFrame) or df_marco.empty or col not in df_marco.columns:
                return None
            serie = pd.to_numeric(df_marco[col], errors="coerce").dropna()
            if serie.empty:
                return None
            return _a_float_opt(serie.iloc[-1])

        candidatos_raw: list[tuple[str, str, float | None]] = []

        if r_unit is not None and r_unit > 1e-9:
            nivel_1r = (p_ent + r_unit) if dir_norm == "LONG" else (p_ent - r_unit)
            candidatos_raw.append(("mas_1r", "+1R", nivel_1r))

        st_val = _ultimo_val("SuperTrend")
        st_dir = _ultimo_val("SuperTrend_Dir")
        st_ok = st_val is not None and (
            st_dir is None
            or (dir_norm == "LONG" and st_dir > 0)
            or (dir_norm == "SHORT" and st_dir < 0)
        )
        if st_ok:
            candidatos_raw.append(("supertrend", "SuperTrend", st_val))

        candidatos_raw.append(("ema_9", "EMA 9", _ultimo_val("EMA_9")))
        candidatos_raw.append(("ema_21", "EMA 21", _ultimo_val("EMA_21")))

        if dir_norm == "LONG":
            candidatos_raw.append(("ultima_vela", "Mín. vela", _ultimo_val("Low")))
        else:
            candidatos_raw.append(("ultima_vela", "Máx. vela", _ultimo_val("High")))

        sugerencias: list[dict] = []
        for cid, etq, raw_val in candidatos_raw:
            if raw_val is None or raw_val <= 0.0:
                continue
            nivel = _redondear_precio(raw_val, tk)
            if nivel <= 0.0:
                continue
            if dir_norm == "LONG":
                if nivel >= p_act - tol:
                    continue
                if tp_actual is not None and nivel >= tp_actual - tol:
                    continue
                if sl_actual is not None and nivel <= sl_actual + salto:
                    continue
                diff_ent = nivel - p_ent
                bloquea_ganancia = nivel >= p_ent - tol
            else:
                if nivel <= p_act + tol:
                    continue
                if tp_actual is not None and nivel <= tp_actual + tol:
                    continue
                if sl_actual is not None and nivel >= sl_actual - salto:
                    continue
                diff_ent = p_ent - nivel
                bloquea_ganancia = nivel <= p_ent + tol

            r_prot = (
                round(diff_ent / r_unit, 2)
                if (r_unit is not None and r_unit > 1e-9)
                else None
            )
            pnl_prot = (
                round(diff_ent * float(qty) * (pares.cambio(tk, p_act) or 1.0), 2)
                if (qty is not None and qty > 0.0)
                else None
            )
            sugerencias.append(
                {
                    "id": cid,
                    "etiqueta": etq,
                    "sl": nivel,
                    "bloquea_ganancia": bool(bloquea_ganancia),
                    "r_protegido": r_prot,
                    "pnl_protegido_usd": pnl_prot,
                }
            )
        return sugerencias

    @classmethod
    @_con_bloqueo_pos
    def aplicar_trailing_sl(
        cls,
        pos_id: str,
        *,
        nuevo_sl: float,
        precio_actual_ref: float | None = None,
        ts_referencia_iso: str | pd.Timestamp | None = None,
    ) -> dict | None:
        """Aplica un nuevo SL por trailing verificando que solo ajuste a favor sin retroceder."""
        sl_f = _a_float_opt(nuevo_sl)
        if sl_f is None or sl_f <= 0.0:
            raise ValueError("El nuevo Stop Loss de trailing debe ser mayor a 0.")
        posiciones = cls.cargar_posiciones()
        objetivo = next(
            (p for p in posiciones if p["id"] == pos_id and p["estado"] == "ABIERTA"),
            None,
        )
        if objetivo is None:
            return None

        tk = objetivo["ticker"]
        sl_rnd = _redondear_precio(sl_f, tk)
        dir_norm = _normalizar_direccion(objetivo.get("direccion"))
        p_ent = float(objetivo["precio_entrada"])
        tol, dec = pares.tolerancia(p_ent, tk), pares.decimales(p_ent, tk)
        sl_prev = _a_float_opt(objetivo.get("sl"))
        tp_prev = _a_float_opt(objetivo.get("tp"))

        errores = cls.validar_niveles_posicion(
            direccion=dir_norm,
            precio_entrada=p_ent,
            sl=sl_rnd,
            tp=tp_prev,
            cantidad=float(objetivo.get("cantidad") or 0.0),
            es_apertura=False,
            precio_actual_ref=precio_actual_ref,
            ticker=tk,
        )
        if sl_prev is not None and sl_prev > 0.0:
            if dir_norm == "LONG" and sl_rnd <= sl_prev + tol:
                errores.append(
                    f"El Trailing SL ({sl_rnd:,.{dec}f}) debe ser superior al SL actual ({sl_prev:,.{dec}f}) en LONG."
                )
            elif dir_norm == "SHORT" and sl_rnd >= sl_prev - tol:
                errores.append(
                    f"El Trailing SL ({sl_rnd:,.{dec}f}) debe ser inferior al SL actual ({sl_prev:,.{dec}f}) en SHORT."
                )
        if errores:
            raise ValueError(" ".join(errores))

        es_be = abs(sl_rnd - p_ent) < tol
        return cls.actualizar_posicion(
            pos_id,
            sl=sl_rnd,
            en_breakeven=es_be,
            ts_referencia_iso=ts_referencia_iso,
        )

    @classmethod
    @_con_bloqueo_pos
    def ignorar_toque_nivel(
        cls,
        pos_id: str,
        *,
        nivel: str = "AMBOS",
        hasta_ts_iso: str | pd.Timestamp | None = None,
    ) -> dict | None:
        """Avanza el cursor de vigilancia SL/TP hasta la vela indicada para no repetir un toque descartado."""
        posiciones = cls.cargar_posiciones()
        ts_obj = _normalizar_ts_ny(hasta_ts_iso)
        ts_str = (
            ts_obj.isoformat()
            if ts_obj is not None
            else datetime.now(TZ_NY).replace(microsecond=0).isoformat()
        )
        nv = str(nivel or "AMBOS").strip().upper()

        actualizada = None
        for p in posiciones:
            if p["id"] != pos_id:
                continue
            if nv in ("SL", "AMBOS"):
                p["sl_vigilado_desde"] = ts_str
                p["sl_ignorado_ts"] = ts_str
            if nv in ("TP", "AMBOS"):
                p["tp_vigilado_desde"] = ts_str
                p["tp_ignorado_ts"] = ts_str
            actualizada = dict(p)
            break

        if actualizada is not None:
            cls.guardar_posiciones(posiciones)
        return actualizada

    @classmethod
    @_con_bloqueo_pos
    def ignorar_condicion_cierre(
        cls,
        pos_id: str,
        *,
        hasta_ts_iso: str | pd.Timestamp | None = None,
    ) -> dict | None:
        """Marca la condición de salida actual como revisada hasta la vela indicada."""
        posiciones = cls.cargar_posiciones()
        ts_obj = _normalizar_ts_ny(hasta_ts_iso)
        ts_str = (
            ts_obj.isoformat()
            if ts_obj is not None
            else datetime.now(TZ_NY).replace(microsecond=0).isoformat()
        )
        actualizada = None
        for p in posiciones:
            if p["id"] != pos_id:
                continue
            p["condicion_ignorada_ts"] = ts_str
            actualizada = dict(p)
            break
        if actualizada is not None:
            cls.guardar_posiciones(posiciones)
        return actualizada

    @classmethod
    def ejecutar_cierres_automaticos_por_condicion(
        cls,
        evaluaciones_abiertas: list[dict] | None,
    ) -> list[dict]:
        """Cierra automáticamente las posiciones cuya condición de motor está en modo automático y se cumplió."""
        cerradas_auto: list[dict] = []
        for ev in evaluaciones_abiertas or []:
            if not isinstance(ev, dict):
                continue
            if ev.get("evento_critico") != "CONDICION_CIERRE":
                continue
            if str(ev.get("condicion_accion", "confirmar")) != "automatico":
                continue
            p_act = _a_float_opt(ev.get("precio_actual"))
            if p_act is None or p_act <= 0.0:
                continue
            motivos = list(ev.get("condicion_motivos") or [])
            detalle_mot = " · ".join(motivos) if motivos else ev.get("condicion_resumen", "Condición motor")
            nota_base = str(ev.get("nota", "") or "").strip()
            tag_nota = f"Auto-cierre ({ev.get('marco', '5m')}): {detalle_mot}"
            nota_final = f"{nota_base} | {tag_nota}" if nota_base else tag_nota
            cerr = cls.cerrar_posicion(
                str(ev["id"]),
                precio_salida=float(p_act),
                motivo_cierre="Condición",
                salida_ts=ev.get("ultima_vela_ts") or cls.ahora_ny().replace(microsecond=0).isoformat(),
                nota=nota_final,
            )
            if cerr is not None:
                cerr["condicion_motivos"] = motivos
                cerr["condicion_detalle"] = detalle_mot
                cerradas_auto.append(cerr)
        return cerradas_auto

    @classmethod
    @_con_bloqueo_pos
    def cerrar_posicion(
        cls,
        pos_id: str,
        *,
        precio_salida: float,
        motivo_cierre: str = "Manual",
        salida_ts: str | pd.Timestamp | None = None,
        nota: str | None = None,
        cantidad_cerrar: float | None = None,
        comision_cierre: float | None = None,
    ) -> dict | None:
        """`comision_cierre`: lo que cobró el bróker por esta venta (USD), que se resta de su resultado."""
        p_sal = _a_float_opt(precio_salida)
        if p_sal is None or p_sal <= 0.0:
            raise ValueError("El precio de salida debe ser mayor a 0.")

        posiciones = cls.cargar_posiciones()
        ts_obj = _normalizar_ts_ny(salida_ts)
        if ts_obj is None and salida_ts is not None and str(salida_ts).strip():
            raise ValueError("La fecha y hora de salida no son válidas.")
        if ts_obj is not None and ts_obj > pd.Timestamp(cls.ahora_ny()) + pd.Timedelta(minutes=2):
            raise ValueError("La fecha y hora de salida no pueden estar en el futuro.")
        ts_str = (
            ts_obj.isoformat()
            if ts_obj is not None
            else datetime.now(TZ_NY).replace(microsecond=0).isoformat()
        )
        motivo = str(motivo_cierre or "Manual").strip() or "Manual"

        cerrada = None
        nueva_parcial = None
        for p in posiciones:
            if p["id"] != pos_id or str(p.get("estado", "")).upper() != "ABIERTA":
                continue
            ts_ent = _normalizar_ts_ny(p.get("entrada_ts"))
            if ts_obj is not None and ts_ent is not None and ts_obj < ts_ent:
                # Los avisos mandan la hora de la última vela cerrada, que puede ser algo anterior a tu entrada.
                if ts_ent - ts_obj > pd.Timedelta(days=5):
                    raise ValueError("La fecha y hora de salida no pueden ser anteriores a la entrada.")
                ts_str = ts_ent.isoformat()
            tk = p["ticker"]
            p_ent = float(p["precio_entrada"])
            qty_total = float(p["cantidad"])
            minimo = 1e-9 if pares.clase(tk) else 1e-6
            qty_c = qty_total if cantidad_cerrar is None else _a_float_opt(cantidad_cerrar)
            if qty_c is None or pares.redondear_cantidad(qty_c, tk) <= 0.0:
                raise ValueError("La cantidad a cerrar debe ser mayor a 0.")
            if qty_c > qty_total + minimo:
                raise ValueError(
                    f"No puedes cerrar más ({pares.cantidad_texto(qty_c, tk)}) de lo que tienes abierto ({pares.cantidad_texto(qty_total, tk)})."
                    if pares.clase(tk)
                    else f"No puedes cerrar más acciones ({qty_c:g}) de las que tienes abiertas ({qty_total:g})."
                )

            es_parcial = qty_c < (qty_total - minimo)
            qty_efectiva = pares.redondear_cantidad(qty_c, tk) if es_parcial else qty_total
            dir_norm = _normalizar_direccion(p.get("direccion"))
            diff = (p_sal - p_ent) if dir_norm == "LONG" else (p_ent - p_sal)
            # 💸 La comisión de entrada que toca a lo que se vende (toda, al cerrar entera) se resta de lo ganado.
            com_total = float(p.get("comision") or 0.0)
            com_c = com_total if not es_parcial else round(com_total * qty_efectiva / qty_total, 2)
            com_sal = _comision(comision_cierre)
            pnl_usd = pares.ganado(tk, diff, qty_efectiva, p_sal) - com_c - com_sal
            pnl_pct = (diff / p_ent) * 100.0 if p_ent > 0.0 else 0.0
            r_unit = cls.calcular_riesgo_unitario_inicial(p)
            r_val = (diff / r_unit) if (r_unit is not None and r_unit > 0.0) else None

            if es_parcial:
                qty_restante = pares.redondear_cantidad(qty_total - qty_efectiva, tk)
                p["cantidad"] = qty_restante
                if com_total > 0.0:
                    p["comision"] = round(com_total - com_c, 2)
                # 🪜 Tras vender una parte ya no se proponen más partes de la entrada escalonada.
                if isinstance(p.get("plan_entrada"), dict):
                    p["plan_entrada"] = {**p["plan_entrada"], "terminada": True, "por_stop": False}
                nota_parc = (
                    str(nota).strip()
                    if nota is not None
                    else str(p.get("nota", "") or "").strip()
                )
                nueva_parcial = dict(p)
                nueva_parcial["id"] = f"pos_{uuid.uuid4().hex[:8]}"
                nueva_parcial["estado"] = "CERRADA"
                nueva_parcial["ficticia"] = bool(p.get("ficticia", False))
                nueva_parcial["es_parcial"] = True
                nueva_parcial["posicion_origen_id"] = pos_id
                nueva_parcial["cantidad"] = qty_efectiva
                nueva_parcial.pop("comision", None)
                if com_c > 0.0:
                    nueva_parcial["comision"] = com_c
                if com_sal > 0.0:
                    nueva_parcial["comision_cierre"] = com_sal
                nueva_parcial["salida_ts"] = ts_str
                nueva_parcial["precio_salida"] = pares.exacto(p_sal, tk)
                _anotar_cambio(nueva_parcial)
                nueva_parcial["motivo_cierre"] = motivo
                nueva_parcial["pnl_usd_realizado"] = round(float(pnl_usd), 2)
                nueva_parcial["pnl_pct_realizado"] = round(float(pnl_pct), 2)
                nueva_parcial["r_realizado"] = round(float(r_val), 2) if r_val is not None else None
                nueva_parcial["nota"] = nota_parc
                cerrada = dict(nueva_parcial)
                cerrada["cantidad_restante"] = qty_restante
            else:
                p["estado"] = "CERRADA"
                p["ficticia"] = bool(p.get("ficticia", False))
                p["salida_ts"] = ts_str
                p["precio_salida"] = pares.exacto(p_sal, tk)
                _anotar_cambio(p)
                p["motivo_cierre"] = motivo
                p["pnl_usd_realizado"] = round(float(pnl_usd), 2)
                p["pnl_pct_realizado"] = round(float(pnl_pct), 2)
                p["r_realizado"] = round(float(r_val), 2) if r_val is not None else None
                if com_sal > 0.0:
                    p["comision_cierre"] = com_sal
                if nota is not None:
                    p["nota"] = str(nota).strip()
                cerrada = dict(p)
                cerrada["es_parcial"] = False
                cerrada["cantidad_restante"] = 0.0
            break

        if nueva_parcial is not None:
            posiciones.append(nueva_parcial)
        if cerrada is not None:
            cls.guardar_posiciones(posiciones)
        return cerrada

    @classmethod
    @_con_bloqueo_pos
    def cerrar_todas_posiciones_abiertas(
        cls,
        evaluaciones_abiertas: list[dict] | None,
        *,
        motivo_cierre: str = "Cierre EOD",
        salida_ts: str | pd.Timestamp | None = None,
        nota: str | None = None,
        solo_con_precio_mercado: bool = True,
        solo_ficticias: bool | None = None,
        salvo_portafolios: set[str] | frozenset[str] = frozenset(),
        comision_cierre: float | None = None,
    ) -> dict:
        """
        `comision_cierre`: la que cobra el bróker por cada venta (USD), que se resta de cada una.
        Cierra en lote todas las posiciones abiertas usando el precio de mercado actual
        de cada evaluación (ideal para Flat EOD antes del cierre de sesión).
        Omite posiciones sin precio actual válido cuando `solo_con_precio_mercado=True` y las de `salvo_portafolios`.
        """
        precios_por_id: dict[str, float] = {}
        ts_por_id: dict[str, str] = {}
        for ev in evaluaciones_abiertas or []:
            if not isinstance(ev, dict):
                continue
            pid = str(ev.get("id", "")).strip()
            if not pid:
                continue
            p_act = _a_float_opt(ev.get("precio_actual"))
            if p_act is not None and p_act > 0.0:
                precios_por_id[pid] = float(p_act)
            if ev.get("ultima_vela_ts"):
                ts_por_id[pid] = str(ev["ultima_vela_ts"])

        posiciones = cls.cargar_posiciones()
        ts_obj = _normalizar_ts_ny(salida_ts)
        ts_global = (
            ts_obj.isoformat()
            if ts_obj is not None
            else datetime.now(TZ_NY).replace(microsecond=0).isoformat()
        )
        motivo = str(motivo_cierre or "Cierre EOD").strip() or "Cierre EOD"
        nota_extra = str(nota).strip() if nota is not None else ""

        cerradas: list[dict] = []
        omitidas: list[dict] = []
        pnl_total_usd = 0.0

        for p in posiciones:
            if str(p.get("estado", "")).upper() != "ABIERTA":
                continue
            if solo_ficticias is not None and bool(p.get("ficticia", False)) != bool(solo_ficticias):
                continue
            if p.get("portafolio_id") in salvo_portafolios:
                continue
            pid = str(p.get("id", ""))
            p_sal = precios_por_id.get(pid)
            if p_sal is None or p_sal <= 0.0:
                if solo_con_precio_mercado:
                    omitidas.append(
                        {
                            "id": pid,
                            "ticker": str(p.get("ticker", "")).upper(),
                            "motivo": "Sin precio de mercado actual",
                        }
                    )
                    continue
                p_sal = _a_float_opt(p.get("precio_entrada"))
                if p_sal is None or p_sal <= 0.0:
                    omitidas.append(
                        {
                            "id": pid,
                            "ticker": str(p.get("ticker", "")).upper(),
                            "motivo": "Sin precio válido",
                        }
                    )
                    continue

            p_ent = float(p["precio_entrada"])
            qty_total = float(p["cantidad"])
            dir_norm = _normalizar_direccion(p.get("direccion"))
            diff = (p_sal - p_ent) if dir_norm == "LONG" else (p_ent - p_sal)
            try:
                pnl_usd = (
                    pares.ganado(p["ticker"], diff, qty_total, p_sal) - float(p.get("comision") or 0.0) - _comision(comision_cierre)
                )
            except ValueError as exc:
                omitidas.append({"id": pid, "ticker": p["ticker"], "motivo": str(exc)})
                continue
            pnl_pct = (diff / p_ent) * 100.0 if p_ent > 0.0 else 0.0
            r_unit = cls.calcular_riesgo_unitario_inicial(p)
            r_val = (diff / r_unit) if (r_unit is not None and r_unit > 0.0) else None

            p["estado"] = "CERRADA"
            if ts_obj is not None:
                ts_item = ts_global
            elif bool(p.get("ficticia", False)) and ts_por_id.get(pid):
                ts_item_obj = _normalizar_ts_ny(ts_por_id[pid])
                ts_item = ts_item_obj.isoformat() if ts_item_obj is not None else ts_global
            else:
                ts_item = ts_global
            p["salida_ts"] = ts_item
            p["precio_salida"] = pares.exacto(p_sal, p["ticker"])
            _anotar_cambio(p)
            p["motivo_cierre"] = motivo
            p["pnl_usd_realizado"] = round(float(pnl_usd), 2)
            p["pnl_pct_realizado"] = round(float(pnl_pct), 2)
            p["r_realizado"] = round(float(r_val), 2) if r_val is not None else None
            if _comision(comision_cierre) > 0.0:
                p["comision_cierre"] = _comision(comision_cierre)
            if nota_extra:
                nota_prev = str(p.get("nota", "") or "").strip()
                p["nota"] = f"{nota_prev} | {nota_extra}" if nota_prev else nota_extra

            reg_c = dict(p)
            reg_c["es_parcial"] = False
            reg_c["cantidad_restante"] = 0.0
            cerradas.append(reg_c)
            pnl_total_usd += float(p["pnl_usd_realizado"])

        if cerradas:
            cls.guardar_posiciones(posiciones)

        return {
            "cerradas": cerradas,
            "omitidas": omitidas,
            "n_cerradas": len(cerradas),
            "n_omitidas": len(omitidas),
            "pnl_total_usd": round(pnl_total_usd, 2),
        }

    @classmethod
    @_con_bloqueo_pos
    def actualizar_posicion_cerrada(
        cls,
        pos_id: str,
        *,
        motivo_cierre: str | None = None,
        nota: str | None = None,
        precio_salida: float | None = None,
        precio_entrada: float | None = None,
        comision: float | None = None,
        comision_cierre: float | None = None,
    ) -> dict | None:
        """Permite corregir el motivo de cierre, la nota, los precios de entrada y de salida y las 💸 comisiones de apertura
        (`comision`, la parte que le tocó) y de cierre de una operación ya cerrada.

        Con otro precio o comisión se recalculan su ganancia o pérdida y su R."""
        p_sal, p_ent_n = None, None
        if precio_salida is not None:
            p_sal = _a_float_opt(precio_salida)
            if p_sal is None or round(p_sal, 12) <= 0.0:
                raise ValueError("El precio de salida debe ser mayor a 0.")
        if precio_entrada is not None:
            p_ent_n = _a_float_opt(precio_entrada)
            if p_ent_n is None or round(p_ent_n, 12) <= 0.0:
                raise ValueError("El precio de entrada debe ser mayor a 0.")
        posiciones = cls.cargar_posiciones()
        actualizada = None
        for p in posiciones:
            if p["id"] != pos_id or str(p.get("estado", "")).upper() != "CERRADA":
                continue
            tk = p["ticker"]
            for precio, cual in ((p_sal, "salida"), (p_ent_n, "entrada")):
                if precio is not None and pares.exacto(precio, tk) <= 0.0:
                    raise ValueError(f"El precio de {cual} debe ser mayor a 0.")
            if motivo_cierre is not None and str(motivo_cierre).strip():
                p["motivo_cierre"] = str(motivo_cierre).strip()
            if nota is not None:
                p["nota"] = str(nota).strip()
            for clave, valor in (("comision", comision), ("comision_cierre", comision_cierre)):
                if valor is not None:
                    if (com := _comision(valor)) > 0.0:
                        p[clave] = com
                    else:
                        p.pop(clave, None)
            con_comision = comision is not None or comision_cierre is not None
            cls.corregir_precios_cerrada(
                p, precio_salida=p_sal or (_a_float_opt(p.get("precio_salida")) if con_comision else None), precio_entrada=p_ent_n
            )
            actualizada = dict(p)
            break
        if actualizada is not None:
            cls.guardar_posiciones(posiciones)
        return actualizada

    @classmethod
    def corregir_precios_cerrada(cls, p: dict, *, precio_salida: float | None = None, precio_entrada: float | None = None) -> None:
        """Pone esos precios (ya validados) en la operación cerrada `p`, en su sitio, y recalcula su ganancia o pérdida y su R.
        También para las copias de la 🧠 memoria de un portafolio, que no están en la lista."""
        tk, p_sal = p["ticker"], precio_salida
        if precio_entrada is not None:
            p["precio_entrada"] = pares.exacto(precio_entrada, tk)
            p_sal = p_sal or _a_float_opt(p.get("precio_salida"))
        if p_sal is not None:
            p_ent = float(p["precio_entrada"])
            diff = (p_sal - p_ent) if _normalizar_direccion(p.get("direccion")) == "LONG" else (p_ent - p_sal)
            r_unit = cls.calcular_riesgo_unitario_inicial(p)
            p["precio_salida"] = pares.exacto(p_sal, tk)
            cambio = p.get("cambio_cierre")
            p["pnl_usd_realizado"] = round(
                (diff * float(p["cantidad"]) * cambio if cambio else pares.ganado(tk, diff, float(p["cantidad"]), p_sal))
                - float(p.get("comision") or 0.0)
                - float(p.get("comision_cierre") or 0.0),
                2,
            )
            p["pnl_pct_realizado"] = round(diff / p_ent * 100.0, 2)
            p["r_realizado"] = round(diff / r_unit, 2) if r_unit else None

    @classmethod
    @_con_bloqueo_pos
    def eliminar_posiciones_cerradas(cls, pos_ids: list[str] | set[str]) -> int:
        """Elimina en lote únicamente posiciones cerradas cuyos IDs coincidan (nunca toca abiertas)."""
        objetivos = {str(pid) for pid in (pos_ids or []) if str(pid).strip()}
        if not objetivos:
            return 0
        posiciones = cls.cargar_posiciones()
        nuevas = [
            p
            for p in posiciones
            if not (str(p.get("id")) in objetivos and str(p.get("estado", "")).upper() == "CERRADA")
        ]
        eliminadas = len(posiciones) - len(nuevas)
        if eliminadas > 0:
            cls.guardar_posiciones(nuevas)
        return eliminadas

    @classmethod
    @_con_bloqueo_pos
    def unir_posiciones(cls, pos_ids: list[str]) -> dict:
        """🔗 Une varias posiciones abiertas del mismo activo y dirección en una sola, con su precio medio: queda la que
        entró primero (con su Stop, su objetivo, sus condiciones y su plan) y las demás pasan a ser compras suyas, con su
        hora, su cantidad, su precio y su comisión. No toca el capital. ValueError si no se pueden unir."""
        ids = list(dict.fromkeys(str(i) for i in pos_ids or [] if str(i).strip()))
        posiciones = cls.cargar_posiciones()
        abiertas = [p for p in posiciones if p["id"] in ids and str(p.get("estado", "")).upper() == "ABIERTA"]
        if len(abiertas) < 2:
            raise ValueError("Marca al menos dos posiciones abiertas para unirlas.")

        def clave(p: dict, campo: str):
            return {
                "ticker": str(p.get("ticker", "")).upper(),
                "direccion": str(p.get("direccion", "LONG")).upper(),
                "ficticia": bool(p.get("ficticia")),
                "apalancamiento": float(p.get("apalancamiento") or 1.0),
                "portafolio_id": p.get("portafolio_id") or None,
            }[campo]

        for campo, texto in (
            ("ticker", "del mismo activo"),
            ("direccion", "de la misma dirección"),
            ("ficticia", "del mismo tipo (reales o ficticias)"),
            ("apalancamiento", "con el mismo apalancamiento"),
            ("portafolio_id", "del mismo portafolio guardado (o de ninguno)"),
        ):
            if len({clave(p, campo) for p in abiertas}) > 1:
                raise ValueError(f"Solo se pueden unir posiciones {texto}.")
        abiertas.sort(key=lambda p: _normalizar_ts_ny(p.get("entrada_ts")) or pd.Timestamp.max.tz_localize(TZ_NY))
        base, otras = abiertas[0], abiertas[1:]
        con_ventas = [p for p in otras if any(v.get("posicion_origen_id") == p["id"] for v in posiciones)]
        if con_ventas:
            raise ValueError(
                f"La posición de {con_ventas[0]['ticker']} del {str(con_ventas[0].get('entrada_ts', ''))[:10]} ya vendió una parte: "
                "solo puede quedarse como la que se conserva, la que entró primero."
            )
        tk = base["ticker"]
        qty = pares.redondear_cantidad(sum(float(p["cantidad"]) for p in abiertas), tk)
        px = pares.exacto(sum(float(p["cantidad"]) * float(p["precio_entrada"]) for p in abiertas) / qty, tk)
        # Sin Stop u objetivo propios, los de la primera que los tenga.
        sl = _a_float_opt(base.get("sl")) or next((_a_float_opt(p.get("sl")) for p in otras if _a_float_opt(p.get("sl"))), None)
        tp = _a_float_opt(base.get("tp")) or next((_a_float_opt(p.get("tp")) for p in otras if _a_float_opt(p.get("tp"))), None)
        errores = cls.validar_niveles_posicion(
            direccion=str(base.get("direccion", "LONG")), precio_entrada=px, sl=sl, tp=tp, cantidad=qty, es_apertura=False, ticker=tk
        )
        if errores:
            raise ValueError(" ".join(errores))
        hist = list(base.get("historial_scale_in") or [])
        for p in otras:
            hist.append(
                {
                    "ts": str(p.get("entrada_ts") or cls.ahora_ny().isoformat()),
                    "cantidad": pares.redondear_cantidad(float(p["cantidad"]), tk),
                    "precio": pares.exacto(float(p["precio_entrada"]), tk),
                    "precio_promedio": px,
                    **({"comision": c} if (c := _comision(p.get("comision"))) > 0.0 else {}),
                    "unida_de": p["id"],
                }
            )
        hist.sort(key=lambda h: _normalizar_ts_ny(h.get("ts")) or pd.Timestamp.max.tz_localize(TZ_NY))
        if sl is not None and _a_float_opt(base.get("sl")) is None:
            origen = next(p for p in otras if _a_float_opt(p.get("sl")) == sl)
            base["sl"], base["sl_inicial"] = sl, origen.get("sl_inicial", sl)
            base["sl_vigilado_desde"] = origen.get("sl_vigilado_desde", base.get("sl_vigilado_desde"))
        if tp is not None and _a_float_opt(base.get("tp")) is None:
            origen = next(p for p in otras if _a_float_opt(p.get("tp")) == tp)
            base["tp"], base["tp_vigilado_desde"] = tp, origen.get("tp_vigilado_desde", base.get("tp_vigilado_desde"))
        base["cantidad"], base["precio_entrada"], base["historial_scale_in"] = qty, px, hist
        base["en_breakeven"] = bool(base.get("sl") is not None and abs(float(base["sl"]) - px) < pares.tolerancia(px, tk))
        comision = round(sum(_comision(p.get("comision")) for p in abiertas), 2)
        if comision > 0.0:
            base["comision"] = comision
        notas = list(dict.fromkeys(str(p.get("nota") or "").strip() for p in abiertas if str(p.get("nota") or "").strip()))
        if notas:
            base["nota"] = " | ".join(notas)
        plan = base.get("plan_entrada")
        if isinstance(plan, dict) and isinstance(plan.get("acciones_compradas"), (int, float)):
            base["plan_entrada"] = {
                **plan,
                "acciones_compradas": pares.redondear_cantidad(float(plan["acciones_compradas"]) + sum(float(p["cantidad"]) for p in otras), tk),
            }
        quitar = {p["id"] for p in otras}
        cls.guardar_posiciones([p for p in posiciones if p["id"] not in quitar])
        return {"posicion": dict(base), "unidas": len(abiertas)}

    @classmethod
    @_con_bloqueo_pos
    def eliminar_posiciones_abiertas(cls, pos_ids: list[str] | set[str]) -> int:
        """Elimina en lote únicamente posiciones abiertas cuyos IDs coincidan (nunca toca cerradas)."""
        objetivos = {str(pid) for pid in (pos_ids or []) if str(pid).strip()}
        if not objetivos:
            return 0
        posiciones = cls.cargar_posiciones()
        nuevas = [
            p
            for p in posiciones
            if not (str(p.get("id")) in objetivos and str(p.get("estado", "")).upper() == "ABIERTA")
        ]
        eliminadas = len(posiciones) - len(nuevas)
        if eliminadas > 0:
            cls.guardar_posiciones(nuevas)
        return eliminadas

    @classmethod
    @_con_bloqueo_pos
    def recuperar_posiciones(cls, borradas: list[dict]) -> int:
        """Devuelve a la lista posiciones que se borraron, tal como estaban (las que ya están no se tocan)."""
        posiciones = cls.cargar_posiciones()
        estan = {p["id"] for p in posiciones}
        nuevas = [p for p in borradas if p["id"] not in estan]
        if nuevas:
            cls.guardar_posiciones([*posiciones, *nuevas])
        return len(nuevas)

    @classmethod
    @_con_bloqueo_pos
    def eliminar_posicion(cls, pos_id: str) -> bool:
        posiciones = cls.cargar_posiciones()
        nuevas = [p for p in posiciones if p["id"] != pos_id]
        if len(nuevas) == len(posiciones):
            return False
        cls.guardar_posiciones(nuevas)
        return True

    @classmethod
    def _construir_serie_velas_barrido(
        cls,
        info_tk: dict,
        ts_inicio: pd.Timestamp | None,
    ) -> tuple[pd.DataFrame, str]:
        """
        Construye una serie ordenada cronológicamente de velas OHLC posteriores a `ts_inicio`.
        Usa 5m para máxima precisión; si `ts_inicio` antecede a la primera vela de 5m,
        antepone velas diarias (1D) anteriores al inicio de 5m para no perder toques en swing.
        """
        if not isinstance(info_tk, dict):
            return pd.DataFrame(), ""

        df_5m = info_tk.get("5m")
        df_1d = info_tk.get("1D")

        if isinstance(df_5m, pd.DataFrame) and not df_5m.empty:
            idx_5m = _normalizar_indice_ny(df_5m, "5m")
            if idx_5m is not None:
                base_5m = pd.DataFrame(
                    {
                        "High": pd.to_numeric(df_5m["High"], errors="coerce"),
                        "Low": pd.to_numeric(df_5m["Low"], errors="coerce"),
                        "Close": pd.to_numeric(df_5m["Close"], errors="coerce"),
                        "_solo_fecha": False,
                    },
                    index=idx_5m,
                ).dropna(subset=["High", "Low", "Close"])
                base_5m = base_5m[~base_5m.index.duplicated(keep="last")].sort_index()

                partes = []
                if (
                    ts_inicio is not None
                    and not base_5m.empty
                    and ts_inicio < base_5m.index[0]
                    and isinstance(df_1d, pd.DataFrame)
                    and not df_1d.empty
                ):
                    idx_1d = _normalizar_indice_ny(df_1d, "1D")
                    if idx_1d is not None:
                        base_1d = pd.DataFrame(
                            {
                                "High": pd.to_numeric(df_1d["High"], errors="coerce"),
                                "Low": pd.to_numeric(df_1d["Low"], errors="coerce"),
                                "Close": pd.to_numeric(df_1d["Close"], errors="coerce"),
                                "_solo_fecha": True,
                            },
                            index=idx_1d,
                        ).dropna(subset=["High", "Low", "Close"])
                        fecha_corte_5m = base_5m.index[0].normalize()
                        mask_1d = (base_1d.index > ts_inicio) & (base_1d.index < fecha_corte_5m)
                        if mask_1d.any():
                            partes.append(base_1d.loc[mask_1d])

                if not base_5m.empty:
                    partes.append(base_5m)

                if partes:
                    combinado = pd.concat(partes).sort_index()
                    combinado = combinado[~combinado.index.duplicated(keep="last")]
                    return combinado, "5m"

        for m_alt in ("15m", "1h", "4h", "1D", "1W"):
            df_alt = info_tk.get(m_alt)
            if isinstance(df_alt, pd.DataFrame) and not df_alt.empty:
                idx_alt = _normalizar_indice_ny(df_alt, m_alt)
                if idx_alt is not None:
                    base_alt = pd.DataFrame(
                        {
                            "High": pd.to_numeric(df_alt["High"], errors="coerce"),
                            "Low": pd.to_numeric(df_alt["Low"], errors="coerce"),
                            "Close": pd.to_numeric(df_alt["Close"], errors="coerce"),
                            "_solo_fecha": m_alt in ("1D", "1W"),
                        },
                        index=idx_alt,
                    ).dropna(subset=["High", "Low", "Close"])
                    base_alt = base_alt[~base_alt.index.duplicated(keep="last")].sort_index()
                    if not base_alt.empty:
                        return base_alt, m_alt

        return pd.DataFrame(), ""

    @classmethod
    def precio_actual_de(cls, info_tk: dict | None, ticker: str = "") -> float | None:
        """El «Actual» de una posición de ese activo, con sus velas por marco. None si no hay ninguna."""
        serie, _ = cls._construir_serie_velas_barrido(info_tk or {}, None)
        return None if serie.empty else _redondear_precio(float(serie["Close"].iloc[-1]), ticker)

    @staticmethod
    def _pnl_del_dia(pos: dict, serie: pd.DataFrame, precio_actual: float, pnl_total: float) -> float:
        """Lo que ganó o perdió la posición el día de la última vela (sin lo que traía de días anteriores)."""
        dia = serie.index[-1].date()
        ts_entrada = _normalizar_ts_ny(pos.get("entrada_ts"))
        previas = serie.loc[serie.index < serie.index[-1].normalize()]
        if ts_entrada is None or ts_entrada.date() >= dia or previas.empty:
            return pnl_total
        signo = 1.0 if _normalizar_direccion(pos.get("direccion")) == "LONG" else -1.0
        cierre_previo = float(previas["Close"].iloc[-1])
        # Lo comprado ese mismo día cuenta desde su precio, no desde el cierre anterior.
        quedan, base = float(pos["cantidad"]), 0.0
        for h in pos.get("historial_scale_in") or []:
            t, n, px = _normalizar_ts_ny(h.get("ts")), _a_float_opt(h.get("cantidad")), _a_float_opt(h.get("precio"))
            if t is not None and t.date() == dia and n and px:
                n = min(n, quedan)
                quedan, base = quedan - n, base + n * px
        base += quedan * cierre_previo
        cambio = pares.cambio(pos.get("ticker"), precio_actual) or 1.0
        return _limpiar_cero(round(signo * (precio_actual * float(pos["cantidad"]) - base) * cambio, 2))

    @classmethod
    def evaluar_posicion_con_velas(
        cls,
        pos: dict,
        datos_mtf: dict | None,
        *,
        cuadro_est: pd.DataFrame | None = None,
        motor_por_tk_marco: dict | None = None,
        tickers_radar: set[str] | list[str] | None = None,
        marco_cuadro: str | None = None,
    ) -> dict:
        """
        Evalúa una posición abierta contra el histórico real de velas:
        - Calcula PnL flotante ($ / % / R), riesgo abierto real, MFE/MAE y distancias.
        - Barre TODAS las velas posteriores a la entrada (y cursores de vigilancia SL/TP)
          para detectar toques de SL o TP aunque el precio haya rebotado después.
        `marco_cuadro` es el marco de `cuadro_est`: el veredicto de otro marco no vale para esta posición.
        """
        tk = str(pos.get("ticker", "")).strip().upper()
        direccion = _normalizar_direccion(pos.get("direccion"))
        p_entrada = float(pos["precio_entrada"])
        cantidad = float(pos["cantidad"])
        sl = _a_float_opt(pos.get("sl"))
        tp = _a_float_opt(pos.get("tp"))
        r_unit_ini = cls.calcular_riesgo_unitario_inicial(pos)
        inversion_usd = pares.ocupa_posicion({**pos, "ticker": tk})

        ts_entrada = _normalizar_ts_ny(pos.get("entrada_ts"))
        ts_sl_desde = _normalizar_ts_ny(pos.get("sl_vigilado_desde")) or ts_entrada
        ts_tp_desde = _normalizar_ts_ny(pos.get("tp_vigilado_desde")) or ts_entrada
        ts_min_barrido = min(
            [t for t in (ts_entrada, ts_sl_desde, ts_tp_desde) if t is not None],
            default=None,
        )

        # Riesgo abierto real (0 si el SL ya está en breakeven o asegurando ganancia)
        riesgo_abierto_usd: float | None = None
        if sl is not None and sl > 0.0:
            riesgo_unit_actual = (p_entrada - sl) if direccion == "LONG" else (sl - p_entrada)
            riesgo_abierto_usd = round(max(0.0, riesgo_unit_actual) * cantidad * (pares.cambio(tk, p_entrada) or 1.0), 2)

        set_radar = (
            {str(t).strip().upper() for t in tickers_radar if str(t).strip()}
            if tickers_radar is not None
            else None
        )
        fuera_de_radar = bool(set_radar is not None and tk not in set_radar)

        info_tk = datos_mtf.get(tk) if isinstance(datos_mtf, dict) else None
        serie_velas, marco_barrido = cls._construir_serie_velas_barrido(
            info_tk if isinstance(info_tk, dict) else {},
            ts_min_barrido,
        )

        precio_actual: float | None = None
        ultima_vela_ts: pd.Timestamp | None = None
        pnl_usd: float | None = None
        pnl_hoy_usd: float | None = None
        pnl_pct: float | None = None
        r_actual: float | None = None
        dist_sl_pct: float | None = None
        dist_tp_pct: float | None = None
        mfe_pct: float | None = None
        mae_pct: float | None = None
        mfe_r: float | None = None
        mae_r: float | None = None
        velas_barridas = 0

        sl_tocado = False
        sl_tocado_ts: pd.Timestamp | None = None
        sl_tocado_solo_fecha = False
        sl_extremo_vela: float | None = None
        sl_extremo: float | None = None

        tp_tocado = False
        tp_tocado_ts: pd.Timestamp | None = None
        tp_tocado_solo_fecha = False
        tp_extremo_vela: float | None = None
        tp_extremo: float | None = None

        if not serie_velas.empty:
            ultima_vela_ts = serie_velas.index[-1]
            precio_actual = _redondear_precio(float(serie_velas["Close"].iloc[-1]), tk)

            diff_act = (precio_actual - p_entrada) if direccion == "LONG" else (p_entrada - precio_actual)
            cambio = pares.cambio(tk, precio_actual)
            if cambio is not None:
                pnl_usd = _limpiar_cero(round(diff_act * cantidad * cambio, 2))
                pnl_hoy_usd = cls._pnl_del_dia(pos, serie_velas, precio_actual, pnl_usd)
            pnl_pct = _limpiar_cero(round((diff_act / p_entrada) * 100.0, 2)) if p_entrada > 0.0 else 0.0
            if r_unit_ini is not None and r_unit_ini > 0.0:
                r_actual = _limpiar_cero(round(diff_act / r_unit_ini, 2))

            if sl is not None and sl > 0.0 and precio_actual > 0.0:
                dist_sl = (precio_actual - sl) if direccion == "LONG" else (sl - precio_actual)
                dist_sl_pct = round((dist_sl / precio_actual) * 100.0, 2)
            if tp is not None and tp > 0.0 and precio_actual > 0.0:
                dist_tp = (tp - precio_actual) if direccion == "LONG" else (precio_actual - tp)
                dist_tp_pct = round((dist_tp / precio_actual) * 100.0, 2)

            # MFE / MAE sobre todas las velas posteriores a la entrada. Lo mejor a favor (que decide el +1R) solo cuenta
            # desde la última compra: con el precio medio nuevo, lo de antes daría un +1R que nunca ocurrió.
            velas_post_entrada = (
                serie_velas.loc[serie_velas.index > ts_entrada]
                if ts_entrada is not None
                else serie_velas
            )
            velas_barridas = int(len(velas_post_entrada))
            if not velas_post_entrada.empty:
                max_h = float(velas_post_entrada["High"].max())
                min_l = float(velas_post_entrada["Low"].min())
                adv_abs = max(0.0, (p_entrada - min_l) if direccion == "LONG" else (max_h - p_entrada))
                ts_compra = ultima_compra_ts(pos)
                velas_fav = (
                    velas_post_entrada.loc[velas_post_entrada.index > ts_compra]
                    if ts_compra is not None
                    else velas_post_entrada
                )
                fav_abs = 0.0
                if not velas_fav.empty:
                    fav_abs = max(
                        0.0,
                        (float(velas_fav["High"].max()) - p_entrada)
                        if direccion == "LONG"
                        else (p_entrada - float(velas_fav["Low"].min())),
                    )
                mfe_pct = round((fav_abs / p_entrada) * 100.0, 2) if p_entrada > 0.0 else 0.0
                mae_pct = round((adv_abs / p_entrada) * 100.0, 2) if p_entrada > 0.0 else 0.0
                if r_unit_ini is not None and r_unit_ini > 0.0:
                    mfe_r = round(fav_abs / r_unit_ini, 2)
                    mae_r = round(adv_abs / r_unit_ini, 2)

            # Barrido de SL desde sl_vigilado_desde (más detección si el precio actual ya cruzó el SL)
            ts_sl_ign = _normalizar_ts_ny(pos.get("sl_ignorado_ts"))
            if sl is not None and sl > 0.0:
                velas_sl = (
                    serie_velas.loc[serie_velas.index > ts_sl_desde]
                    if ts_sl_desde is not None
                    else serie_velas
                )
                if not velas_sl.empty:
                    if direccion == "LONG":
                        hits_sl = velas_sl.loc[velas_sl["Low"] <= sl + 1e-9]
                        if not hits_sl.empty:
                            sl_tocado = True
                            sl_tocado_ts = hits_sl.index[0]
                            sl_tocado_solo_fecha = bool(hits_sl["_solo_fecha"].iloc[0])
                            sl_extremo_vela = pares.exacto(hits_sl["Low"].iloc[0], tk)
                            sl_extremo = pares.exacto(hits_sl["Low"].min(), tk)
                    else:
                        hits_sl = velas_sl.loc[velas_sl["High"] >= sl - 1e-9]
                        if not hits_sl.empty:
                            sl_tocado = True
                            sl_tocado_ts = hits_sl.index[0]
                            sl_tocado_solo_fecha = bool(hits_sl["_solo_fecha"].iloc[0])
                            sl_extremo_vela = pares.exacto(hits_sl["High"].iloc[0], tk)
                            sl_extremo = pares.exacto(hits_sl["High"].max(), tk)

                es_fict_eval = bool(pos.get("ficticia", False))
                if (
                    not sl_tocado
                    and precio_actual is not None
                    and ultima_vela_ts is not None
                    and (ts_sl_ign is None or ultima_vela_ts > ts_sl_ign)
                    and (not es_fict_eval or ts_entrada is None or ultima_vela_ts >= ts_entrada)
                ):
                    cruce_actual_sl = (
                        (precio_actual <= sl + 1e-9)
                        if direccion == "LONG"
                        else (precio_actual >= sl - 1e-9)
                    )
                    if cruce_actual_sl:
                        sl_tocado = True
                        sl_tocado_ts = ultima_vela_ts
                        sl_tocado_solo_fecha = bool(serie_velas["_solo_fecha"].iloc[-1])
                        sl_extremo_vela = precio_actual
                        sl_extremo = precio_actual

            # Barrido de TP desde tp_vigilado_desde (más detección si el precio actual ya alcanzó el TP)
            ts_tp_ign = _normalizar_ts_ny(pos.get("tp_ignorado_ts"))
            if tp is not None and tp > 0.0:
                velas_tp = (
                    serie_velas.loc[serie_velas.index > ts_tp_desde]
                    if ts_tp_desde is not None
                    else serie_velas
                )
                if not velas_tp.empty:
                    if direccion == "LONG":
                        hits_tp = velas_tp.loc[velas_tp["High"] >= tp - 1e-9]
                        if not hits_tp.empty:
                            tp_tocado = True
                            tp_tocado_ts = hits_tp.index[0]
                            tp_tocado_solo_fecha = bool(hits_tp["_solo_fecha"].iloc[0])
                            tp_extremo_vela = pares.exacto(hits_tp["High"].iloc[0], tk)
                            tp_extremo = pares.exacto(hits_tp["High"].max(), tk)
                    else:
                        hits_tp = velas_tp.loc[velas_tp["Low"] <= tp + 1e-9]
                        if not hits_tp.empty:
                            tp_tocado = True
                            tp_tocado_ts = hits_tp.index[0]
                            tp_tocado_solo_fecha = bool(hits_tp["_solo_fecha"].iloc[0])
                            tp_extremo_vela = pares.exacto(hits_tp["Low"].iloc[0], tk)
                            tp_extremo = pares.exacto(hits_tp["Low"].min(), tk)

                es_fict_eval_tp = bool(pos.get("ficticia", False))
                if (
                    not tp_tocado
                    and precio_actual is not None
                    and ultima_vela_ts is not None
                    and (ts_tp_ign is None or ultima_vela_ts > ts_tp_ign)
                    and (not es_fict_eval_tp or ts_entrada is None or ultima_vela_ts >= ts_entrada)
                ):
                    cruce_actual_tp = (
                        (precio_actual >= tp - 1e-9)
                        if direccion == "LONG"
                        else (precio_actual <= tp + 1e-9)
                    )
                    if cruce_actual_tp:
                        tp_tocado = True
                        tp_tocado_ts = ultima_vela_ts
                        tp_tocado_solo_fecha = bool(serie_velas["_solo_fecha"].iloc[-1])
                        tp_extremo_vela = precio_actual
                        tp_extremo = precio_actual

        # Determinar evento crítico prioritario respetando orden cronológico de velas
        en_ganancia_actual = bool(
            precio_actual is not None
            and (
                (precio_actual > p_entrada)
                if direccion == "LONG"
                else (precio_actual < p_entrada)
            )
        )
        alcanzo_1r = bool(
            (r_actual is not None and r_actual >= 1.0)
            or (mfe_r is not None and mfe_r >= 1.0)
        )
        listo_breakeven = bool(
            alcanzo_1r
            and en_ganancia_actual
            and not sl_tocado
            and not tp_tocado
            and not bool(pos.get("en_breakeven", False))
            and riesgo_abierto_usd is not None
            and riesgo_abierto_usd > 0.0
        )

        # Diagnóstico en vivo del motor (en el marco elegido para la condición o el marco de la posición)
        marco_pos = str(pos.get("marco", "5m") or "5m").strip() or "5m"
        cond_norm = normalizar_condiciones_cierre(pos.get("condiciones_cierre"))
        marco_eval_motor = (
            cond_norm["marco_eval"]
            if (cond_norm["activa"] and cond_norm["marco_eval"])
            else marco_pos
        )
        fila_m = None
        if isinstance(motor_por_tk_marco, dict):
            fila_m = (
                motor_por_tk_marco.get((tk, marco_eval_motor))
                or motor_por_tk_marco.get((tk, marco_pos))
                or motor_por_tk_marco.get(tk)
            )
        if (
            fila_m is None
            and marco_cuadro in (None, marco_eval_motor)
            and isinstance(cuadro_est, pd.DataFrame)
            and not cuadro_est.empty
            and "Ticker" in cuadro_est.columns
        ):
            coinc = cuadro_est[cuadro_est["Ticker"].astype(str).str.upper() == tk]
            if not coinc.empty:
                fila_m = coinc.iloc[0].to_dict()

        veredicto_motor = "-"
        confluencia_motor: float | None = None
        impulso_motor = "-"
        impulso_pct_motor: float | None = None
        quiebre_brusco_motor = False
        estado_previo_motor = ""
        desacelerando_en_mi_dir = False
        en_contra_motor = False
        if isinstance(fila_m, dict):
            veredicto_motor = str(fila_m.get("Veredicto", "-")).strip() or "-"
            confluencia_motor = _a_float_opt(fila_m.get("Score_Total"))
            impulso_motor = str(fila_m.get("Impulso", "-") or "-").strip()
            quiebre_brusco_motor = bool(fila_m.get("Quiebre_Brusco", False))
            estado_previo_motor = str(fila_m.get("Estado_Previo", "") or "").strip()
            ver_up = veredicto_motor.upper()
            if direccion == "LONG":
                desacelerando_en_mi_dir = ver_up == "COMPRA DESACELERANDO"
                en_contra_ver = ver_up.startswith("VENTA")
                en_mi_dir_ver = ver_up in ("COMPRA", "COMPRA DESACELERANDO")
                en_contra_motor = en_contra_ver or (
                    confluencia_motor is not None and confluencia_motor <= -3.0
                )
            else:
                desacelerando_en_mi_dir = ver_up == "VENTA DESACELERANDO"
                en_contra_ver = ver_up.startswith("COMPRA")
                en_mi_dir_ver = ver_up in ("VENTA", "VENTA DESACELERANDO")
                en_contra_motor = en_contra_ver or (
                    confluencia_motor is not None and confluencia_motor >= 3.0
                )

            imp_raw = _a_float_opt(fila_m.get("Impulso_%"))
            decel_raw = _a_float_opt(fila_m.get("Desaceleracion_%"))
            est_prev_up = estado_previo_motor.upper()
            quiebre_en_mi_dir = bool(
                quiebre_brusco_motor
                and (
                    est_prev_up in ("", "COMPRA", "COMPRA DESACELERANDO")
                    if direccion == "LONG"
                    else est_prev_up in ("", "VENTA", "VENTA DESACELERANDO")
                )
            )
            if quiebre_en_mi_dir or en_contra_ver:
                impulso_pct_motor = 0.0
            elif en_mi_dir_ver:
                if imp_raw is not None:
                    impulso_pct_motor = max(0.0, min(100.0, float(imp_raw)))
                elif impulso_motor != "-" and decel_raw is not None:
                    impulso_pct_motor = max(0.0, min(100.0, 100.0 - float(decel_raw)))
                elif decel_raw is not None and decel_raw > 0.0:
                    impulso_pct_motor = max(0.0, min(100.0, 100.0 - float(decel_raw)))
            elif ver_up in VEREDICTOS_NEUTRALES:
                impulso_pct_motor = 0.0
            elif _sin_direccion(ver_up):
                # Un filtro frena la señal: a tu favor conserva su impulso; si no, no te queda ninguno.
                a_favor = (confluencia_motor or 0.0) * (1 if direccion == "LONG" else -1) > 0.0
                if not a_favor:
                    impulso_pct_motor = 0.0
                elif imp_raw is not None:
                    impulso_pct_motor = max(0.0, min(100.0, float(imp_raw)))

        # Evaluar condiciones de salida basadas en el motor Warren
        cond_eval = cls.evaluar_condiciones_cierre_motor(
            direccion=direccion,
            precio_entrada=p_entrada,
            condiciones_cierre=pos.get("condiciones_cierre"),
            veredicto_motor=veredicto_motor,
            confluencia_motor=confluencia_motor,
            impulso_pct_motor=impulso_pct_motor,
            quiebre_brusco=quiebre_brusco_motor,
            estado_previo_motor=estado_previo_motor,
            precio_actual=precio_actual,
        )
        # «Mantener abierta» vale hasta la siguiente vela del marco que decide, no hasta la próxima de 5m.
        idx_motor = _normalizar_indice_ny(
            info_tk.get(marco_eval_motor) if isinstance(info_tk, dict) else None, marco_eval_motor
        )
        vela_motor_ts = idx_motor.max() if idx_motor is not None else ultima_vela_ts
        ts_cond_ign = _normalizar_ts_ny(pos.get("condicion_ignorada_ts"))
        cond_ignorada = bool(
            ts_cond_ign is not None
            and vela_motor_ts is not None
            and vela_motor_ts <= ts_cond_ign
        )
        condicion_cumplida = bool(cond_eval["cumplida"] and not cond_ignorada)

        evento_critico = "OK"
        if sl_tocado and tp_tocado:
            if sl_tocado_ts is not None and tp_tocado_ts is not None:
                if sl_tocado_ts < tp_tocado_ts:
                    evento_critico = "SL_TOCADO"
                elif tp_tocado_ts < sl_tocado_ts:
                    evento_critico = "TP_TOCADO"
                else:
                    evento_critico = "SL_Y_TP_MISMA_VELA"
            else:
                evento_critico = "SL_Y_TP_MISMA_VELA"
        elif sl_tocado:
            evento_critico = "SL_TOCADO"
        elif tp_tocado:
            evento_critico = "TP_TOCADO"
        elif condicion_cumplida:
            evento_critico = "CONDICION_CIERRE"
        elif listo_breakeven:
            evento_critico = "LISTO_BREAKEVEN"

        # Detectar si hubo rebote después de tocar SL o TP
        reboto_tras_sl = False
        if sl_tocado and sl is not None and precio_actual is not None:
            reboto_tras_sl = (precio_actual > sl) if direccion == "LONG" else (precio_actual < sl)
        retrocedio_tras_tp = False
        if tp_tocado and tp is not None and precio_actual is not None:
            retrocedio_tras_tp = (precio_actual < tp) if direccion == "LONG" else (precio_actual > tp)

        return {
            **pos,
            "ficticia": bool(pos.get("ficticia", False)),
            "fuera_de_radar": fuera_de_radar,
            "marco_barrido": marco_barrido,
            "velas_barridas": velas_barridas,
            "precio_actual": pares.exacto(precio_actual, tk) if precio_actual is not None else None,
            "ultima_vela_ts": ultima_vela_ts.isoformat() if ultima_vela_ts is not None else "",
            "vela_motor_ts": vela_motor_ts.isoformat() if vela_motor_ts is not None else "",
            "inversion_usd": round(inversion_usd, 2),
            "riesgo_abierto_usd": riesgo_abierto_usd,
            "pnl_usd": pnl_usd,
            "pnl_hoy_usd": pnl_hoy_usd,
            "pnl_pct": pnl_pct,
            "r_actual": r_actual,
            "dist_sl_pct": dist_sl_pct,
            "dist_tp_pct": dist_tp_pct,
            "mfe_pct": mfe_pct,
            "mae_pct": mae_pct,
            "mfe_r": mfe_r,
            "mae_r": mae_r,
            "alcanzo_1r": alcanzo_1r,
            "listo_breakeven": listo_breakeven,
            "sl_tocado": sl_tocado,
            "sl_tocado_ts": sl_tocado_ts.isoformat() if sl_tocado_ts is not None else "",
            "sl_tocado_etq": _formatear_ts_corto(sl_tocado_ts, sl_tocado_solo_fecha) if sl_tocado else "",
            "sl_extremo_vela": sl_extremo_vela,
            "sl_extremo": sl_extremo,
            "reboto_tras_sl": reboto_tras_sl,
            "tp_tocado": tp_tocado,
            "tp_tocado_ts": tp_tocado_ts.isoformat() if tp_tocado_ts is not None else "",
            "tp_tocado_etq": _formatear_ts_corto(tp_tocado_ts, tp_tocado_solo_fecha) if tp_tocado else "",
            "tp_extremo_vela": tp_extremo_vela,
            "tp_extremo": tp_extremo,
            "retrocedio_tras_tp": retrocedio_tras_tp,
            "evento_critico": evento_critico,
            "veredicto_motor": veredicto_motor,
            "confluencia_motor": round(confluencia_motor, 2) if confluencia_motor is not None else None,
            "impulso_motor": impulso_motor,
            "impulso_pct_motor": cond_eval["impulso_pct"],
            "quiebre_brusco_motor": cond_eval["quiebre_brusco"],
            "desacelerando_en_mi_dir": desacelerando_en_mi_dir,
            "en_contra_motor": en_contra_motor,
            "condicion_activa": cond_eval["activa"],
            "condicion_marco": marco_eval_motor,
            "condicion_accion": "confirmar",
            "condicion_logica": cond_eval["logica"],
            "condicion_resumen": resumir_condiciones_cierre(cond_norm, marco_fallback=marco_pos),
            "condicion_cumplida": condicion_cumplida,
            "condicion_cumplida_bruta": cond_eval["cumplida"],
            "condicion_motivos": cond_eval["motivos_cumplidos"] if condicion_cumplida else [],
        }

    @classmethod
    def evaluar_posiciones_abiertas(
        cls,
        posiciones: list[dict] | None,
        datos_mtf: dict | None,
        *,
        cuadro_est: pd.DataFrame | None = None,
        motor_por_tk_marco: dict | None = None,
        tickers_radar: set[str] | list[str] | None = None,
        datos_mtf_ficticias: dict | None = None,
        cuadro_est_ficticias: pd.DataFrame | None = None,
        motor_por_tk_marco_ficticias: dict | None = None,
        marco_cuadro: str | None = None,
    ) -> list[dict]:
        abiertas = [
            p for p in (posiciones or []) if str(p.get("estado", "")).upper() == "ABIERTA"
        ]
        resultado: list[dict] = []
        for p in abiertas:
            usar_fict = bool(p.get("ficticia", False)) and datos_mtf_ficticias is not None
            resultado.append(
                cls.evaluar_posicion_con_velas(
                    p,
                    datos_mtf_ficticias if usar_fict else datos_mtf,
                    cuadro_est=(cuadro_est_ficticias if usar_fict else cuadro_est),
                    motor_por_tk_marco=(
                        motor_por_tk_marco_ficticias if usar_fict else motor_por_tk_marco
                    ),
                    tickers_radar=tickers_radar,
                    marco_cuadro=marco_cuadro,
                )
            )
        return resultado

    @classmethod
    def _normalizar_fecha_ny(cls, valor) -> date | None:
        if valor is None or valor == "":
            return None
        if isinstance(valor, datetime):
            ts = _normalizar_ts_ny(valor)
            return ts.date() if ts is not None else valor.date()
        if isinstance(valor, date):
            return valor
        ts = _normalizar_ts_ny(valor)
        return ts.date() if ts is not None else None

    @classmethod
    def filtrar_cerradas_por_fechas(
        cls,
        posiciones_cerradas: list[dict] | None,
        *,
        fecha_desde: date | datetime | str | None = None,
        fecha_hasta: date | datetime | str | None = None,
    ) -> list[dict]:
        """Filtra posiciones cerradas por fecha NY de cierre (rango inclusivo [desde, hasta])."""
        lista = list(posiciones_cerradas or [])
        if not lista:
            return []
        d_ini = cls._normalizar_fecha_ny(fecha_desde)
        d_fin = cls._normalizar_fecha_ny(fecha_hasta)
        if d_ini is not None and d_fin is not None and d_ini > d_fin:
            d_ini, d_fin = d_fin, d_ini
        if d_ini is None and d_fin is None:
            return lista

        salida: list[dict] = []
        for p in lista:
            f_pos = cls._normalizar_fecha_ny(p.get("salida_ts") or p.get("entrada_ts"))
            if f_pos is None:
                continue
            if d_ini is not None and f_pos < d_ini:
                continue
            if d_fin is not None and f_pos > d_fin:
                continue
            salida.append(p)
        return salida

    @classmethod
    def filtrar_cerradas(
        cls,
        posiciones_cerradas: list[dict] | None,
        *,
        fecha_desde: date | datetime | str | None = None,
        fecha_hasta: date | datetime | str | None = None,
        tickers: list[str] | set[str] | None = None,
        motivos: list[str] | set[str] | None = None,
        tipo_operacion: str = "Todas",
    ) -> list[dict]:
        """Filtra operaciones cerradas por rango de fechas NY, tickers, motivos de cierre y tipo (real/ficticia)."""
        salida = cls.filtrar_cerradas_por_fechas(
            posiciones_cerradas,
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
        )
        tks_norm = {str(t).strip().upper() for t in (tickers or []) if str(t).strip()}
        if tks_norm:
            salida = [
                p for p in salida if str(p.get("ticker", "")).strip().upper() in tks_norm
            ]
        mots_norm = {str(m).strip().upper() for m in (motivos or []) if str(m).strip()}
        if mots_norm:
            salida = [
                p for p in salida if str(p.get("motivo_cierre", "")).strip().upper() in mots_norm
            ]
        tipo_norm = str(tipo_operacion or "Todas").strip().lower()
        if "real" in tipo_norm:
            salida = [p for p in salida if not bool(p.get("ficticia", False))]
        elif "fictic" in tipo_norm:
            salida = [p for p in salida if bool(p.get("ficticia", False))]
        return salida

    @classmethod
    def resumir_portafolio(
        cls,
        evaluaciones_abiertas: list[dict],
        posiciones_cerradas: list[dict],
        capital_cuenta: float = 25000.0,
    ) -> dict:
        inv_total = sum(float(e.get("inversion_usd") or 0.0) for e in evaluaciones_abiertas)
        pnl_flot = sum(float(e.get("pnl_usd") or 0.0) for e in evaluaciones_abiertas if e.get("pnl_usd") is not None)
        riesgo_abierto = sum(
            float(e.get("riesgo_abierto_usd") or 0.0)
            for e in evaluaciones_abiertas
            if e.get("riesgo_abierto_usd") is not None
        )
        riesgo_pct = (riesgo_abierto / capital_cuenta * 100.0) if capital_cuenta > 0.0 else 0.0
        n_alertas = sum(
            1
            for e in evaluaciones_abiertas
            if e.get("evento_critico") in ("SL_TOCADO", "TP_TOCADO", "SL_Y_TP_MISMA_VELA")
        )
        n_alertas_cond = sum(
            1
            for e in evaluaciones_abiertas
            if e.get("evento_critico") == "CONDICION_CIERRE"
        )

        # Una posición vendida en varias partes es una sola operación.
        posiciones_cerradas = unir_parciales(posiciones_cerradas)
        n_cerr = len(posiciones_cerradas)
        pnls = [
            float(p["pnl_usd_realizado"])
            for p in posiciones_cerradas
            if p.get("pnl_usd_realizado") is not None
        ]
        rs = [
            float(p["r_realizado"])
            for p in posiciones_cerradas
            if p.get("r_realizado") is not None
        ]
        n_gan = sum(1 for x in pnls if x > 0.01)
        n_per = sum(1 for x in pnls if x < -0.01)
        n_be = n_cerr - n_gan - n_per
        win_rate = (n_gan / (n_gan + n_per) * 100.0) if (n_gan + n_per) > 0 else np.nan
        pnl_real_total = sum(pnls) if pnls else 0.0
        gan_bruta = sum(x for x in pnls if x > 0.0)
        per_bruta = abs(sum(x for x in pnls if x < 0.0))
        if per_bruta > 0.0:
            profit_factor = gan_bruta / per_bruta
        elif gan_bruta > 0.0:
            profit_factor = float("inf")
        else:
            profit_factor = np.nan

        return {
            "n_abiertas": len(evaluaciones_abiertas),
            "inversion_total_usd": round(inv_total, 2),
            "capital_disponible_usd": round(max(0.0, float(capital_cuenta) - inv_total), 2),
            "deficit_capital_usd": round(max(0.0, inv_total - float(capital_cuenta)), 2),
            "pnl_flotante_usd": round(pnl_flot, 2),
            "riesgo_abierto_usd": round(riesgo_abierto, 2),
            "riesgo_abierto_pct": round(riesgo_pct, 2),
            "n_alertas_sl_tp": int(n_alertas),
            "n_alertas_condicion": int(n_alertas_cond),
            "n_alertas_salida": int(n_alertas + n_alertas_cond),
            "n_cerradas": n_cerr,
            "n_ganadoras": n_gan,
            "n_perdedoras": n_per,
            "n_breakeven": n_be,
            "win_rate_pct": round(win_rate, 1) if np.isfinite(win_rate) else np.nan,
            "ganancia_bruta_usd": round(gan_bruta, 2),
            "perdida_bruta_usd": round(per_bruta, 2),
            "ganancia_neta_usd": round(gan_bruta - per_bruta, 2),
            "pnl_realizado_total_usd": round(pnl_real_total, 2),
            "r_total": round(sum(rs), 2) if rs else np.nan,
            "r_promedio": round(float(np.mean(rs)), 2) if rs else np.nan,
            "profit_factor": round(profit_factor, 2) if np.isfinite(profit_factor) else profit_factor,
        }

    @classmethod
    def sumado_al_capital_hoy(cls, posiciones_cerradas: list[dict] | None, hoy: date | None = None) -> float:
        """Lo que los cierres de hoy (hora NY) ya sumaron al capital de 💼 Gestión de Riesgo."""
        hoy = hoy or cls.ahora_ny().date()
        return round(
            sum(
                float(p.get("pnl_usd_realizado") or 0.0)
                for p in (posiciones_cerradas or [])
                if isinstance(p, dict)
                and p.get("capital_cierre")
                and cls._normalizar_fecha_ny(p["capital_cierre"].get("ts")) == hoy
            ),
            2,
        )

    @classmethod
    def evaluar_limite_perdida_diaria(
        cls,
        evaluaciones_abiertas: list[dict] | None,
        posiciones_cerradas: list[dict] | None,
        *,
        capital_cuenta: float = 25000.0,
        activo: bool = False,
        tipo_limite: str = "%",
        valor_limite: float = 2.0,
        max_perdidas_seguidas: int = 0,
        incluir_flotante: bool = True,
        fecha_ref: date | None = None,
        max_operaciones_dia: int = 0,
        pausa_perdidas_seguidas: int = 0,
        pausa_minutos: int = 30,
        ahora_ref: datetime | None = None,
    ) -> dict:
        """
        Evalúa si se alcanzó el límite diario de pérdida (en $ o % de cuenta)
        o la racha máxima de operaciones perdedoras consecutivas del día (hora NY).
        Los cierres parciales de una misma posición se agrupan para no duplicar la racha.
        De las posiciones abiertas solo cuenta lo que ganaron o perdieron hoy, no lo que traían de días anteriores.

        Aparte (no dependen de `activo`): `max_operaciones_dia` > 0 cierra el día al llegar a ese número de
        operaciones reales abiertas hoy, y `pausa_perdidas_seguidas` > 0 sugiere una pausa de `pausa_minutos`
        desde la última pérdida cuando la racha llega a ese número (no cierra el día).
        """
        hoy = fecha_ref if isinstance(fecha_ref, date) else cls.ahora_ny().date()
        cerradas_hoy = [
            p
            for p in (posiciones_cerradas or [])
            if isinstance(p, dict)
            and not bool(p.get("ficticia", False))
            and cls._normalizar_fecha_ny(p.get("salida_ts") or p.get("entrada_ts")) == hoy
        ]
        pnl_realizado_hoy = round(
            sum(float(p.get("pnl_usd_realizado") or 0.0) for p in cerradas_hoy), 2
        )
        pnl_flotante_abiertas = round(
            sum(
                float(ev.get("pnl_usd") or 0.0)
                for ev in (evaluaciones_abiertas or [])
                if isinstance(ev, dict)
                and not bool(ev.get("ficticia", False))
                and ev.get("pnl_usd") is not None
            ),
            2,
        )
        pnl_flotante_hoy = 0.0
        for ev in evaluaciones_abiertas or []:
            if not isinstance(ev, dict) or bool(ev.get("ficticia", False)) or ev.get("pnl_usd") is None:
                continue
            if ev.get("pnl_hoy_usd") is None:
                pnl_flotante_hoy += float(ev["pnl_usd"])
            elif cls._normalizar_fecha_ny(ev.get("ultima_vela_ts")) == hoy:
                pnl_flotante_hoy += float(ev["pnl_hoy_usd"])
        pnl_flotante_hoy = round(pnl_flotante_hoy, 2)
        pnl_efectivo_hoy = round(
            pnl_realizado_hoy + (pnl_flotante_hoy if incluir_flotante else 0.0), 2
        )
        perdida_hoy_usd = max(0.0, round(-pnl_efectivo_hoy, 2))

        tipo_norm = "$" if str(tipo_limite or "%").strip() == "$" else "%"
        val_lim = max(0.0, float(valor_limite or 0.0))
        # El capital ya suma los cierres de hoy: el límite se mide con el que tenías al empezar el día.
        cap = max(0.0, float(capital_cuenta or 0.0) - cls.sumado_al_capital_hoy(posiciones_cerradas, hoy))
        limite_usd = round(val_lim if tipo_norm == "$" else (cap * (val_lim / 100.0)), 2)

        pct_consumido = (
            round((perdida_hoy_usd / limite_usd) * 100.0, 1) if limite_usd > 0.0 else 0.0
        )
        restante_usd = max(0.0, round(limite_usd - perdida_hoy_usd, 2)) if limite_usd > 0.0 else 0.0

        # Racha de pérdidas consecutivas de hoy (agrupando parciales por posición origen)
        grupos_hoy: dict[str, dict] = {}
        for p in cerradas_hoy:
            gid = str(p.get("posicion_origen_id") or p.get("id") or "")
            ts_s = str(p.get("salida_ts") or p.get("entrada_ts") or "")
            pnl_p = float(p.get("pnl_usd_realizado") or 0.0)
            if gid not in grupos_hoy:
                grupos_hoy[gid] = {"pnl": pnl_p, "ts": ts_s}
            else:
                grupos_hoy[gid]["pnl"] += pnl_p
                if ts_s > grupos_hoy[gid]["ts"]:
                    grupos_hoy[gid]["ts"] = ts_s

        orden_grupos = sorted(
            grupos_hoy.values(), key=lambda g: g["ts"], reverse=True
        )
        perdidas_seguidas = 0
        for g in orden_grupos:
            if float(g["pnl"]) < -1e-6:
                perdidas_seguidas += 1
            else:
                break

        max_seg = max(0, int(max_perdidas_seguidas or 0))

        # Operaciones reales abiertas hoy (una por posición: los parciales cuentan con su origen).
        ids_operaciones_hoy: set[str] = set()
        for p in list(posiciones_cerradas or []) + list(evaluaciones_abiertas or []):
            if not isinstance(p, dict) or bool(p.get("ficticia", False)):
                continue
            if cls._normalizar_fecha_ny(p.get("entrada_ts")) != hoy:
                continue
            # Comprar un portafolio de 8 activos no son 8 operaciones del día.
            if p.get("portafolio_id"):
                continue
            ids_operaciones_hoy.add(
                str(p.get("posicion_origen_id") or p.get("id") or p.get("entrada_ts") or "")
            )
        operaciones_hoy = len(ids_operaciones_hoy)
        max_ops = max(0, int(max_operaciones_dia or 0))

        # Pausa tras racha de pérdidas: cuenta desde la hora de la última pérdida.
        n_pausa = max(0, int(pausa_perdidas_seguidas or 0))
        min_pausa = max(1, int(pausa_minutos or 30))
        pausa_activa = False
        pausa_hasta_iso = ""
        pausa_min_restantes = 0
        if n_pausa > 0 and perdidas_seguidas >= n_pausa and orden_grupos:
            ts_ultima = _normalizar_ts_ny(orden_grupos[0]["ts"])
            ahora_ts = _normalizar_ts_ny(ahora_ref if ahora_ref is not None else cls.ahora_ny())
            if ts_ultima is not None and ahora_ts is not None:
                hasta_ts = ts_ultima + pd.Timedelta(minutes=min_pausa)
                if ahora_ts < hasta_ts:
                    pausa_activa = True
                    pausa_hasta_iso = hasta_ts.isoformat()
                    pausa_min_restantes = max(
                        1, int(math.ceil((hasta_ts - ahora_ts).total_seconds() / 60.0))
                    )
        pausa_texto = (
            f"Llevas {perdidas_seguidas} pérdidas seguidas: tómate una pausa hasta las "
            f"{pd.Timestamp(pausa_hasta_iso).strftime('%H:%M')} NY (quedan {pausa_min_restantes} min)"
            if pausa_activa
            else ""
        )

        motivos: list[str] = []
        if activo:
            if limite_usd > 0.0 and perdida_hoy_usd >= limite_usd - 1e-6:
                etq_lim = (
                    f"${limite_usd:,.2f}"
                    if tipo_norm == "$"
                    else f"{val_lim:.1f}% (${limite_usd:,.2f})"
                )
                motivos.append(
                    f"Pérdida diaria (${perdida_hoy_usd:,.2f}) alcanzó el tope de {etq_lim}"
                )
            if max_seg > 0 and perdidas_seguidas >= max_seg:
                motivos.append(
                    f"Racha de {perdidas_seguidas} pérdidas seguidas hoy (tope: {max_seg})"
                )

        if max_ops > 0 and operaciones_hoy >= max_ops:
            motivos.append(f"Ya abriste {operaciones_hoy} operaciones hoy (tope: {max_ops})")

        alcanzado = bool(len(motivos) > 0)
        alerta_preventiva = bool(
            activo and not alcanzado and limite_usd > 0.0 and pct_consumido >= 80.0
        )

        return {
            "activo": bool(activo),
            "alcanzado": alcanzado,
            "alerta_preventiva": alerta_preventiva,
            "motivos": motivos,
            "fecha_ny": hoy.isoformat(),
            "pnl_realizado_hoy": pnl_realizado_hoy,
            "pnl_flotante_abiertas": pnl_flotante_abiertas,
            "pnl_flotante_hoy": pnl_flotante_hoy,
            "pnl_efectivo_hoy": pnl_efectivo_hoy,
            "perdida_hoy_usd": perdida_hoy_usd,
            "limite_usd": limite_usd,
            "tipo_limite": tipo_norm,
            "valor_limite": val_lim,
            "pct_consumido": pct_consumido,
            "restante_usd": restante_usd,
            "perdidas_seguidas_hoy": perdidas_seguidas,
            "max_perdidas_seguidas": max_seg,
            "incluir_flotante": bool(incluir_flotante),
            "operaciones_hoy": operaciones_hoy,
            "max_operaciones_dia": max_ops,
            "pausa_activa": pausa_activa,
            "pausa_hasta": pausa_hasta_iso,
            "pausa_min_restantes": pausa_min_restantes,
            "pausa_texto": pausa_texto,
        }

    @classmethod
    def resumen_cerradas_por_setup(cls, posiciones_cerradas: list[dict]) -> pd.DataFrame:
        if not posiciones_cerradas:
            return pd.DataFrame()
        df = pd.DataFrame(unir_parciales(posiciones_cerradas))
        df["setup"] = df.get("setup", "-").fillna("-").astype(str).replace("", "-")
        filas = []
        for setup_val, grp in df.groupby("setup", dropna=False):
            pnls = pd.to_numeric(grp.get("pnl_usd_realizado"), errors="coerce").dropna()
            rs = pd.to_numeric(grp.get("r_realizado"), errors="coerce").dropna()
            n_gan = int((pnls > 0.01).sum())
            n_per = int((pnls < -0.01).sum())
            wr = (n_gan / (n_gan + n_per) * 100.0) if (n_gan + n_per) > 0 else np.nan
            gan_b = float(pnls[pnls > 0.0].sum())
            per_b = abs(float(pnls[pnls < 0.0].sum()))
            pf = (gan_b / per_b) if per_b > 0.0 else (float("inf") if gan_b > 0.0 else np.nan)
            filas.append(
                {
                    "Setup": str(setup_val),
                    "Ops": int(len(grp)),
                    "Win Rate": f"{wr:.1f}%" if np.isfinite(wr) else "-",
                    "R prom.": f"{float(rs.mean()):+.2f}R" if not rs.empty else "-",
                    "R total": f"{float(rs.sum()):+.2f}R" if not rs.empty else "-",
                    "Profit Factor": "∞" if pf == float("inf") else (f"{pf:.2f}" if np.isfinite(pf) else "-"),
                    "PnL $": round(float(pnls.sum()), 2) if not pnls.empty else 0.0,
                }
            )
        return pd.DataFrame(filas).sort_values("Ops", ascending=False).reset_index(drop=True)
