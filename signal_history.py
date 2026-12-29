from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import io
import json
import logging
import os
import shutil
import sqlite3
import uuid
from zoneinfo import ZoneInfo

try:  # macOS / Linux
    import fcntl
except ImportError:  # Windows: no existe fcntl; se usa msvcrt
    fcntl = None
    import msvcrt


def _bloquear_archivo(fh) -> None:
    """Bloqueo exclusivo entre procesos del archivo .lock (espera hasta conseguirlo)."""
    if fcntl is not None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        return
    while True:
        try:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)  # reintenta ~10 s antes de fallar
            return
        except OSError:
            continue


def _desbloquear_archivo(fh) -> None:
    if fcntl is not None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return
    try:
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
import numpy as np
import pandas as pd
import config
from advisor.contexto_evaluador import ContextoMercadoMixin
from nucleo import pares
from stop_loss_calculator import normalizar_direccion_veredicto


TZ_NY = ZoneInfo("America/New_York")

_ETIQUETAS_MODO_MACRO = {
    "NORMAL": "Normal",
    "RIESGO_ON": "Apetito de riesgo",
    "RIESGO_OFF": "Cautela / Defensivo",
    "EVENTO_PROXIMO": "Evento próximo",
}

_ETIQUETAS_SESGO_MACRO = {
    "NEUTRAL": "Neutral",
    "ALCISTA": "Alcista",
    "BAJISTA": "Bajista",
}

COLUMNAS_HISTORIAL = [
    "id",
    "fecha_ny",
    "hora_ny",
    "vela_ts",
    "ticker",
    "marco",
    "veredicto",
    "origen",
    "precio_senal",
    "confluencia",
    "setup",
    "regimen",
    "espacio",
    "objetivo_r",
    "metodo_r",
    "rvol",
    "contexto_macro",
    "ajustes_avanzados",
    "config_snapshot",
    "operada",
    "nota",
    "atr_senal",
    "sl_senal",
    "tp_senal",
    "exito_1r",
    "mfe_r_final",
    "mae_r_final",
    "evaluada_definitiva",
]

_SIGNAL_HISTORY_RETRO_REV = 7

# Candado de proceso para leer-modificar-escribir el historial (la grabación retrospectiva
# puede correr en un hilo en segundo plano). Se guarda en `sys` para sobrevivir a recargas.
import sys as _sys
import threading as _threading

_LOCK_HISTORIAL = getattr(_sys, "_warren_lock_historial", None)
if _LOCK_HISTORIAL is None:
    _LOCK_HISTORIAL = _threading.RLock()
    setattr(_sys, "_warren_lock_historial", _LOCK_HISTORIAL)

# Bloqueo entre PROCESOS (motor + interfaz) sobre un archivo .lock junto a la base de datos.
# Reentrante dentro del mismo hilo gracias a un contador local.
_TLS_BLOQUEO = getattr(_sys, "_warren_tls_bloqueo_historial", None)
if _TLS_BLOQUEO is None:
    _TLS_BLOQUEO = _threading.local()
    setattr(_sys, "_warren_tls_bloqueo_historial", _TLS_BLOQUEO)

_TABLA_SENALES = "senales"

_log = logging.getLogger(__name__)


class HistorialNoLegible(RuntimeError):
    """No se pudo leer el historial (base bloqueada, error de disco...): NO es lo mismo que "vacío"."""


class HistorialProtegido(RuntimeError):
    """Se intentó guardar un historial con menos señales de las que hay, sin pedir borrar explícitamente."""

ALCANCES_GRABACION_SENALES: tuple[str, ...] = (
    "Todos los activos",
    "Favoritos",
    "Activos específicos",
    "Por sector",
)


DIRECCIONES_GRABACION_SENALES: tuple[str, ...] = (
    "Ambos",
    "Compras",
    "Ventas",
)


def normalizar_direccion_grabacion(val) -> str:
    txt = str(val or "").strip()
    if txt in DIRECCIONES_GRABACION_SENALES:
        return txt
    return "Ambos"


def direccion_permitida_grabacion(direccion: str | None, filtro) -> bool:
    """True si la dirección ('COMPRA'/'VENTA') pasa el filtro 'Ambos'/'Compras'/'Ventas'."""
    f = normalizar_direccion_grabacion(filtro)
    if f == "Compras":
        return direccion == "COMPRA"
    if f == "Ventas":
        return direccion == "VENTA"
    return direccion in ("COMPRA", "VENTA")


def normalizar_alcance_grabacion(val) -> str:
    txt = str(val or "").strip()
    if txt in ALCANCES_GRABACION_SENALES:
        return txt
    return "Todos los activos"


def normalizar_origen_senal(val) -> str:
    txt = str(val or "").strip().lower()
    if txt.startswith("retro"):
        return "Retrospectiva"
    return "En vivo"


def _parsear_bool(val, default: bool = False) -> bool:
    if isinstance(val, bool):
        return val
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    txt = str(val).strip().lower()
    if txt in ("true", "1", "yes", "si", "sí"):
        return True
    if txt in ("false", "0", "no"):
        return False
    return default


def _a_float(val, default: float = np.nan) -> float:
    try:
        num = float(val)
        return num if np.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _normalizar_indice_ny(df: pd.DataFrame, marco: str) -> pd.DatetimeIndex | None:
    if not isinstance(df, pd.DataFrame) or df.empty or not isinstance(df.index, pd.DatetimeIndex):
        return None
    idx = df.index
    if idx.tz is None:
        if str(marco) in ("1D", "1W"):
            return idx.tz_localize("America/New_York")
        return idx.tz_localize("UTC").tz_convert("America/New_York")
    return idx.tz_convert("America/New_York")


def _cierre_vela_senal(ts_senal: pd.Timestamp, marco: str, ticker: str) -> pd.Timestamp:
    """Cuándo cierra la vela de la señal (`ts_senal` es cuándo empieza): su precio es el de ese cierre."""
    from sync_scheduler import calcular_fin_vela_ny

    if marco == "1W":
        return ts_senal.normalize() + pd.DateOffset(days=7 - ts_senal.weekday())
    if marco == "1D":
        return ts_senal.normalize() + pd.DateOffset(days=1)
    # Con el horario extendido la última de 1h y 4h acaba más tarde; en el regular no hay velas en ese rato.
    fin = calcular_fin_vela_ny(ts_senal, marco, incluir_extendido=True, clase=pares.clase(ticker))
    return fin if fin is not None else ts_senal


def _tras_la_senal(idx_ny: pd.DatetimeIndex, ts_senal: pd.Timestamp, marco: str, marco_velas: str, ticker: str):
    """Qué velas de `marco_velas` empiezan cuando la señal ya existía. Las de 5m que forman su propia vela no cuentan:
    son de antes de la señal."""
    if marco_velas == marco:
        return idx_ny > ts_senal
    return idx_ny >= _cierre_vela_senal(ts_senal, marco, ticker)


class SignalHistoryManager:
    """Gestiona la grabación explícita, persistencia en CSV y evaluación de precio de señales."""

    @classmethod
    def ruta_csv(cls) -> str:
        env_ruta = os.environ.get("TRADING_SIGNALS_CSV", "").strip()
        if env_ruta:
            return os.path.abspath(env_ruta)

        ruta_cfg = getattr(config, "ARCHIVO_HISTORIAL_SENALES_CSV", "")
        if ruta_cfg:
            if os.path.isabs(ruta_cfg):
                return os.path.abspath(ruta_cfg)
            base_dir = os.path.dirname(os.path.abspath(__file__))
            return os.path.abspath(os.path.join(base_dir, ruta_cfg))

        base_dir = os.path.dirname(os.path.abspath(__file__))
        return os.path.abspath(os.path.join(base_dir, "senales_historial.csv"))

    @classmethod
    def ruta_db(cls) -> str:
        """Base de datos SQLite del historial (junto al CSV, con el mismo nombre y extensión .db)."""
        env_db = os.environ.get("TRADING_DB_PATH", "").strip()
        if env_db:
            return os.path.abspath(env_db)
        return os.path.splitext(cls.ruta_csv())[0] + ".db"

    @classmethod
    @contextmanager
    def bloqueo_historial(cls):
        """Exclusión mutua para leer-modificar-escribir el historial entre hilos y procesos."""
        with _LOCK_HISTORIAL:
            prof = int(getattr(_TLS_BLOQUEO, "profundidad", 0))
            fh = None
            if prof == 0:
                ruta_lock = cls.ruta_db() + ".lock"
                carpeta = os.path.dirname(ruta_lock)
                if carpeta:
                    os.makedirs(carpeta, exist_ok=True)
                fh = open(ruta_lock, "a+")
                _bloquear_archivo(fh)
                _TLS_BLOQUEO.fh = fh
            _TLS_BLOQUEO.profundidad = prof + 1
            try:
                yield
            finally:
                _TLS_BLOQUEO.profundidad = int(getattr(_TLS_BLOQUEO, "profundidad", 1)) - 1
                if _TLS_BLOQUEO.profundidad <= 0:
                    _TLS_BLOQUEO.profundidad = 0
                    fh_c = getattr(_TLS_BLOQUEO, "fh", None)
                    _TLS_BLOQUEO.fh = None
                    if fh_c is not None:
                        try:
                            _desbloquear_archivo(fh_c)
                        finally:
                            fh_c.close()

    @classmethod
    def _conectar_db(cls) -> sqlite3.Connection:
        ruta = cls.ruta_db()
        carpeta = os.path.dirname(ruta)
        if carpeta:
            os.makedirs(carpeta, exist_ok=True)
        con = sqlite3.connect(ruta, timeout=30)
        try:
            con.execute("PRAGMA journal_mode=WAL")
        except sqlite3.DatabaseError:
            pass
        cols_sql = ", ".join(f'"{c}" TEXT NOT NULL DEFAULT \'\'' for c in COLUMNAS_HISTORIAL)
        con.execute(f'CREATE TABLE IF NOT EXISTS "{_TABLA_SENALES}" ({cols_sql})')
        con.execute('CREATE TABLE IF NOT EXISTS "meta" (clave TEXT PRIMARY KEY, valor TEXT)')
        # Columnas nuevas de versiones futuras: se agregan sin perder datos
        existentes = {r[1] for r in con.execute(f'PRAGMA table_info("{_TABLA_SENALES}")')}
        for c in COLUMNAS_HISTORIAL:
            if c not in existentes:
                con.execute(f'ALTER TABLE "{_TABLA_SENALES}" ADD COLUMN "{c}" TEXT NOT NULL DEFAULT \'\'')
        con.commit()
        cls._migrar_csv_a_db_si_hace_falta(con)
        return con

    @classmethod
    def _migrar_csv_a_db_si_hace_falta(cls, con: sqlite3.Connection) -> None:
        """Primera vez: copia el historial del CSV a la base de datos (y deja un respaldo del CSV)."""
        fila = con.execute("SELECT valor FROM meta WHERE clave='migrado_desde_csv'").fetchone()
        if fila is not None:
            return
        ruta_csv = cls.ruta_csv()
        df_txt = None
        if os.path.exists(ruta_csv):
            try:
                df_txt = pd.read_csv(ruta_csv, dtype=str, keep_default_na=False)
            except Exception:
                df_txt = None
            try:
                sello = datetime.now().strftime("%Y%m%d_%H%M%S")
                shutil.copy2(ruta_csv, f"{ruta_csv}.respaldo_migracion_{sello}")
            except Exception:
                pass
        con.execute("BEGIN IMMEDIATE")
        try:
            # Otro proceso pudo migrar mientras tanto
            if con.execute("SELECT valor FROM meta WHERE clave='migrado_desde_csv'").fetchone() is None:
                n_actual = con.execute(f'SELECT COUNT(*) FROM "{_TABLA_SENALES}"').fetchone()[0]
                if n_actual == 0 and isinstance(df_txt, pd.DataFrame) and not df_txt.empty:
                    cls._insertar_filas_texto(con, df_txt)
                con.execute(
                    "INSERT OR REPLACE INTO meta (clave, valor) VALUES ('migrado_desde_csv', ?)",
                    (datetime.now().isoformat(),),
                )
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise

    @staticmethod
    def _insertar_filas_texto(con: sqlite3.Connection, df_txt: pd.DataFrame) -> None:
        df_i = df_txt.copy()
        for c in COLUMNAS_HISTORIAL:
            if c not in df_i.columns:
                df_i[c] = ""
        df_i = df_i[COLUMNAS_HISTORIAL].fillna("").astype(str)
        cols_q = ", ".join(f'"{c}"' for c in COLUMNAS_HISTORIAL)
        marcas = ", ".join("?" for _ in COLUMNAS_HISTORIAL)
        con.executemany(
            f'INSERT INTO "{_TABLA_SENALES}" ({cols_q}) VALUES ({marcas})',
            df_i.itertuples(index=False, name=None),
        )

    @classmethod
    def df_vacio(cls) -> pd.DataFrame:
        return pd.DataFrame(columns=COLUMNAS_HISTORIAL)

    @classmethod
    def cargar_historial(cls, estricto: bool = False) -> pd.DataFrame:
        """Historial completo. Si la lectura falla devuelve vacío (para mostrar), salvo con `estricto=True`,
        que lanza `HistorialNoLegible`: lo usan las rutas que leen, modifican y vuelven a guardar, para no
        confundir un error de lectura con un historial vacío (y acabar sobrescribiéndolo)."""
        # Fuente de verdad: base de datos SQLite (el CSV queda como copia exportada).
        try:
            con = cls._conectar_db()
            try:
                cols_q = ", ".join(f'"{c}"' for c in COLUMNAS_HISTORIAL)
                df = pd.read_sql(f'SELECT {cols_q} FROM "{_TABLA_SENALES}" ORDER BY rowid', con)
            finally:
                con.close()
            if df.empty:
                return cls.df_vacio()
            df = df.fillna("").astype(str)
        except Exception as exc:
            if estricto:
                raise HistorialNoLegible(str(exc)) from exc
            _log.warning("No se pudo leer el historial de señales: %s", exc)
            return cls.df_vacio()

        for col in COLUMNAS_HISTORIAL:
            if col not in df.columns:
                df[col] = ""

        df = df[COLUMNAS_HISTORIAL].copy()
        df["id"] = [
            str(v).strip() or f"sig_{uuid.uuid4().hex[:8]}"
            for v in df["id"]
        ]
        df["ticker"] = df["ticker"].astype(str).str.strip().str.upper()
        df["marco"] = df["marco"].astype(str).str.strip()
        df["veredicto"] = df["veredicto"].astype(str).str.strip().str.upper()
        df["origen"] = df["origen"].apply(normalizar_origen_senal)
        df["objetivo_r"] = df["objetivo_r"].fillna("").astype(str).str.strip()
        df["metodo_r"] = df["metodo_r"].fillna("").astype(str).str.strip()
        df["precio_senal"] = pd.to_numeric(df["precio_senal"], errors="coerce")
        df["confluencia"] = pd.to_numeric(df["confluencia"], errors="coerce")
        df["rvol"] = pd.to_numeric(df["rvol"], errors="coerce")
        df["operada"] = df["operada"].apply(lambda v: _parsear_bool(v, False))
        df["contexto_macro"] = df["contexto_macro"].fillna("").astype(str)
        df["ajustes_avanzados"] = df["ajustes_avanzados"].fillna("").astype(str)
        df["config_snapshot"] = df["config_snapshot"].fillna("").astype(str)
        df["nota"] = df["nota"].astype(str)
        df["atr_senal"] = pd.to_numeric(df["atr_senal"], errors="coerce")
        df["sl_senal"] = pd.to_numeric(df["sl_senal"], errors="coerce")
        df["tp_senal"] = pd.to_numeric(df["tp_senal"], errors="coerce")
        df["mfe_r_final"] = pd.to_numeric(df["mfe_r_final"], errors="coerce")
        df["mae_r_final"] = pd.to_numeric(df["mae_r_final"], errors="coerce")
        df["evaluada_definitiva"] = df["evaluada_definitiva"].apply(lambda v: _parsear_bool(v, False))
        df["exito_1r"] = df["exito_1r"].astype(str).str.strip().apply(
            lambda v: v if v in ("0", "1") else ""
        )
        df = df[df["ticker"] != ""].reset_index(drop=True)
        return df

    @classmethod
    def contar_senales(cls) -> int:
        """Nº de señales grabadas, sin cargar el historial entero (para mostrar el total)."""
        try:
            con = cls._conectar_db()
            try:
                fila = con.execute(
                    f'SELECT COUNT(*) FROM "{_TABLA_SENALES}" WHERE TRIM("ticker") <> \'\''
                ).fetchone()
            finally:
                con.close()
            return int(fila[0]) if fila else 0
        except Exception:
            return 0

    @classmethod
    def huella_historial(cls) -> tuple | None:
        """Huella barata del historial (nº de filas, ids extremos, tamaño de los textos de configuración):
        cambia si se graban, borran o editan señales. None si falla."""
        try:
            con = cls._conectar_db()
            try:
                fila = con.execute(
                    f'SELECT COUNT(*), MIN("id"), MAX("id"), TOTAL(LENGTH("config_snapshot")), '
                    f'TOTAL(LENGTH("exito_1r")), TOTAL(LENGTH("nota")) FROM "{_TABLA_SENALES}"'
                ).fetchone()
            finally:
                con.close()
            return tuple(fila) if fila else None
        except Exception:
            return None

    @classmethod
    def _respaldar_db(cls, con: sqlite3.Connection) -> None:
        """Copia de seguridad de la base antes de borrar señales (se sobrescribe la anterior)."""
        try:
            destino = sqlite3.connect(f"{cls.ruta_db()}.respaldo_antes_de_borrar")
            try:
                con.backup(destino)
            finally:
                destino.close()
        except Exception as exc:
            _log.warning("No se pudo respaldar el historial antes de borrar: %s", exc)

    @classmethod
    def eliminar_senales_por_id(cls, ids) -> int:
        """Borra solo las señales con esos ids, sobre el historial ACTUAL (no pisa las que se hayan
        grabado mientras tanto). Devuelve cuántas se borraron."""
        ids_set = {str(i) for i in (ids or [])}
        if not ids_set:
            return 0
        with cls.bloqueo_historial():
            actual = cls.cargar_historial(estricto=True)
            if actual.empty:
                return 0
            mask = actual["id"].astype(str).isin(ids_set)
            n = int(mask.sum())
            if n:
                cls.guardar_historial(actual[~mask].reset_index(drop=True), permitir_borrar=True)
            return n

    @classmethod
    def guardar_historial(cls, df: pd.DataFrame, permitir_borrar: bool = False) -> str:
        """Reescribe el historial. Si `df` trae MENOS señales de las que hay guardadas y no se pide
        `permitir_borrar`, no guarda nada y lanza `HistorialProtegido` (evita perder señales por una
        lectura fallida o una copia vieja). Antes de borrar señales deja una copia de seguridad."""
        ruta = cls.ruta_csv()
        carpeta = os.path.dirname(ruta)
        if carpeta:
            os.makedirs(carpeta, exist_ok=True)

        salida = cls.df_vacio() if df is None or df.empty else df.copy()
        for col in COLUMNAS_HISTORIAL:
            if col not in salida.columns:
                salida[col] = ""
        salida = salida[COLUMNAS_HISTORIAL].copy()
        if not salida.empty:
            salida["origen"] = salida["origen"].apply(normalizar_origen_senal)
            salida["objetivo_r"] = salida["objetivo_r"].fillna("").astype(str).str.strip()
            salida["metodo_r"] = salida["metodo_r"].fillna("").astype(str).str.strip()
            salida["operada"] = salida["operada"].apply(lambda v: bool(_parsear_bool(v, False)))
            salida["evaluada_definitiva"] = salida["evaluada_definitiva"].apply(
                lambda v: bool(_parsear_bool(v, False))
            )
            salida["exito_1r"] = salida["exito_1r"].astype(str).str.strip().apply(
                lambda v: v if v in ("0", "1") else ""
            )
            salida["nota"] = salida["nota"].fillna("").astype(str)
        # Mismo texto que tendría el CSV (así la base de datos guarda exactamente lo mismo).
        texto_csv = salida.to_csv(index=False)
        df_txt = pd.read_csv(io.StringIO(texto_csv), dtype=str, keep_default_na=False)
        with cls.bloqueo_historial():
            con = cls._conectar_db()
            try:
                n_guardadas = con.execute(
                    f'SELECT COUNT(*) FROM "{_TABLA_SENALES}" WHERE TRIM("ticker") <> \'\''
                ).fetchone()[0]
                if len(df_txt) < n_guardadas:
                    if not permitir_borrar:
                        raise HistorialProtegido(
                            f"Se iban a guardar {len(df_txt)} señales sobre {n_guardadas}: no se guarda."
                        )
                    cls._respaldar_db(con)
                con.execute("BEGIN IMMEDIATE")
                try:
                    con.execute(f'DELETE FROM "{_TABLA_SENALES}"')
                    if not df_txt.empty:
                        cls._insertar_filas_texto(con, df_txt)
                    con.execute("COMMIT")
                except Exception:
                    con.execute("ROLLBACK")
                    raise
            finally:
                con.close()
            # Copia exportada en CSV (escritura atómica) para abrirla o volver a la versión anterior
            try:
                ruta_tmp = f"{ruta}.tmp"
                with open(ruta_tmp, "w", encoding="utf-8", newline="") as fh:
                    fh.write(texto_csv)
                os.replace(ruta_tmp, ruta)
            except Exception:
                pass
        return ruta

    @classmethod
    def limpiar_historial(cls) -> None:
        cls.guardar_historial(cls.df_vacio(), permitir_borrar=True)

    @staticmethod
    def _extraer_precio_y_vela(
        ticker: str,
        marco: str,
        datos_mtf: dict | None,
        cuadro_ind: pd.DataFrame | None,
    ) -> tuple[float, str, str, str]:
        ahora_ny = datetime.now(TZ_NY)
        fecha_def = ahora_ny.strftime("%Y-%m-%d")
        hora_def = ahora_ny.strftime("%H:%M")
        ts_def = ahora_ny.isoformat()

        precio = np.nan
        fecha_ny = fecha_def
        hora_ny = hora_def
        vela_ts = ts_def

        df_m = None
        if isinstance(datos_mtf, dict):
            info_tk = datos_mtf.get(ticker)
            if isinstance(info_tk, dict):
                df_m = info_tk.get(marco)
                if not isinstance(df_m, pd.DataFrame) or df_m.empty:
                    for alt in ("5m", "15m", "1h", "4h", "1D", "1W"):
                        cand = info_tk.get(alt)
                        if isinstance(cand, pd.DataFrame) and not cand.empty:
                            df_m = cand
                            break

        if isinstance(df_m, pd.DataFrame) and not df_m.empty:
            if "Close" in df_m.columns:
                s_close = pd.to_numeric(df_m["Close"], errors="coerce").dropna()
                if not s_close.empty:
                    precio = float(s_close.iloc[-1])
            idx_ny = _normalizar_indice_ny(df_m, marco)
            if idx_ny is not None and len(idx_ny) > 0:
                ts_ult = idx_ny[-1]
                fecha_ny = ts_ult.strftime("%Y-%m-%d")
                hora_ny = hora_def if str(marco) in ("1D", "1W") else ts_ult.strftime("%H:%M")
                vela_ts = ts_ult.isoformat()

        if np.isnan(precio) and isinstance(cuadro_ind, pd.DataFrame) and not cuadro_ind.empty:
            if "Ticker" in cuadro_ind.columns and "Precio" in cuadro_ind.columns:
                sub = cuadro_ind[
                    cuadro_ind["Ticker"].astype(str).str.strip().str.upper() == ticker
                ]
                if not sub.empty:
                    precio = _a_float(sub.iloc[-1]["Precio"], np.nan)

        return precio, fecha_ny, hora_ny, vela_ts

    @classmethod
    def construir_snapshot_config(
        cls,
        params: dict | None,
        marco: str,
        mult_macro: float | None = None,
    ) -> tuple[str, str, str]:
        """Genera (resumen_macro, resumen_avanzados, json_snapshot) sin ningún dato de capital/sizing."""
        if not isinstance(params, dict) or not params:
            return "", "", ""

        marco_str = str(marco or "5m").strip()

        # --- 1. Contexto Macro y Eventos ---
        macro_activo = bool(params.get("contexto_macro_activo", True))
        escena_macro = str(params.get("escena_macro", "Día normal")).strip()
        # 🤖 Con la escena «Automático»: el régimen detectado, si `params` lo trae ya aplicado. Va aparte del entorno
        # guardado para que la señal cuente como tomada con los mismos ajustes, hubiera el mercado que hubiera.
        regimen_auto = str(params.get("_macro_automatico_regimen") or "") if macro_activo else ""
        modo_raw = str(params.get("modo_macro", "NORMAL")).strip().upper()
        sesgo_raw = str(params.get("sesgo_macro", "NEUTRAL")).strip().upper()
        pausa_noticia = bool(params.get("pausa_inmediata_noticia", False))
        alcance_pausa = str(params.get("alcance_pausa_noticia", "Todos los activos")).strip()
        tickers_pausa = str(params.get("tickers_pausa_noticia", "")).strip().upper()
        bloquear_ev = bool(params.get("bloquear_evento_macro", False))
        ventana_min = int(params.get("ventana_macro_min", 15))
        mult_ev = round(float(params.get("mult_evento_macro", 0.65)), 2)

        eventos_raw = params.get("eventos_macro") or []
        eventos_activos: list[dict] = []
        from nucleo.eventos_macro import cuenta_ese_dia, momento

        hoy_ev = momento(params).date().isoformat()
        if isinstance(eventos_raw, pd.DataFrame):
            eventos_iter = eventos_raw.to_dict(orient="records")
        elif isinstance(eventos_raw, list):
            eventos_iter = eventos_raw
        else:
            eventos_iter = []
        for ev in eventos_iter:
            if not isinstance(ev, dict):
                continue
            if _parsear_bool(ev.get("activo", False), False) and cuenta_ese_dia(ev, hoy_ev):
                eventos_activos.append(
                    {
                        "hora_ny": str(ev.get("hora_ny", "")).strip(),
                        "evento": str(ev.get("evento", "")).strip(),
                        "impacto": str(ev.get("impacto", "ALTO")).strip().upper(),
                        "activos": str(ev.get("activos", "TODOS")).strip().upper(),
                        "todo_el_dia": bool(_parsear_bool(ev.get("todo_el_dia", False), False)),
                    }
                )

        mult_val = _a_float(mult_macro, np.nan)
        mult_json = round(float(mult_val), 2) if np.isfinite(mult_val) else None

        if not macro_activo:
            resumen_macro = "Desactivado"
        else:
            modo_etq = _ETIQUETAS_MODO_MACRO.get(modo_raw, modo_raw)
            sesgo_etq = _ETIQUETAS_SESGO_MACRO.get(sesgo_raw, sesgo_raw)
            partes_m = [f"{modo_etq} / {sesgo_etq}"]
            if mult_json is not None:
                partes_m[0] += f" ({mult_json:.2f}x)"
            if regimen_auto:
                partes_m.append("Automático")
            if pausa_noticia:
                partes_m.append("Pausa noticia")
            if eventos_activos:
                partes_m.append(f"{len(eventos_activos)} ev.")
            resumen_macro = " · ".join(partes_m)

        # --- 2. Ajustes Avanzados (estrictamente sin campos de capital/sizing) ---
        usar_umbral = bool(params.get("usar_umbral_personalizado", False))
        umbral_ver = round(float(params.get("umbral_veredicto", 7.0)), 2)
        comb_activo = bool(params.get("filtros_combustible_activos", False))
        rvol_sen = round(float(params.get("rvol_min_senal", 1.10)), 2)
        rvol_rup = round(float(params.get("rvol_min_ruptura", 1.25)), 2)
        orb_min = round(float(params.get("rango_orb_min_pct", 0.25)), 2)
        anti_chasing = bool(params.get("filtro_anti_chasing", True))
        max_ext = round(float(params.get("max_ext_vwap_atr", 2.50)), 2)
        filtro_chop = bool(params.get("filtro_regimen_chop", True))
        mod_reg = bool(
            params.get("mod_confluencia_regimen", params.get("mult_estructura_activo", True))
        )
        mod_setup = bool(
            params.get("mod_confluencia_setup", params.get("mult_estructura_activo", True))
        )
        mod_rvol = bool(params.get("mod_confluencia_rvol", True))
        mod_ext_esp = bool(params.get("mod_confluencia_ext_espacio", True))
        mult_est_activo = bool(mod_reg or mod_setup)
        filtro_vela = bool(params.get("filtro_calidad_vela", True))
        filtro_espacio = bool(params.get("filtro_espacio_niveles", True))
        esp_tp_pct = round(float(params.get("espacio_min_tp_pct", 50.0)), 1)
        esp_atr = round(float(params.get("espacio_min_atr", 1.50)), 2)
        esp_solo_ver = bool(params.get("espacio_solo_con_veredicto", False))
        esp_orb = bool(params.get("espacio_incluir_orb", True))
        gestion_riesgo_on = bool(params.get("gestion_riesgo_activa", True))

        exigir_mtf = bool(params.get("exigir_alineacion_mtf", True))
        mtf_modo = str(params.get("mtf_modo_seleccion", "Automático")).strip()
        if mtf_modo not in ("Automático", "Manual"):
            mtf_modo = "Automático"
        marcos_manual = list(params.get("marcos_consenso_mtf", ["5m", "15m", "1h"]))
        marcos_efectivos = (
            ContextoMercadoMixin.marcos_superiores_para(marco_str)
            if mtf_modo == "Automático"
            else marcos_manual
        )
        mtf_estricto = bool(params.get("consenso_mtf_estricto", True))

        pond_activo = bool(params.get("ponderacion_personalizada_activa", False))
        w_est = round(float(params.get("peso_estrategias", 0.50)), 2)
        w_ind = round(float(params.get("peso_indicadores", 0.30)), 2)
        w_flujo = round(float(params.get("peso_flujo", 0.20)), 2)

        busq_1d = bool(params.get("busqueda_direccional_1d", False))
        modo_1d = str(params.get("modo_busqueda_1d", "Solo compras")).strip()
        desac_activa = bool(params.get("deteccion_desaceleracion_activa", True))
        sens_desac = str(params.get("sensibilidad_desaceleracion", "Balanceada")).strip()
        desac_bajar_umb = bool(params.get("desac_al_bajar_umbral", False))
        absorcion_on = bool(params.get("absorcion_impulso_activa", True))
        absorcion_ventas = bool(params.get("absorcion_en_ventas", False))
        pausa_sana_on = bool(params.get("pausa_sana_impulso_activa", True))
        desac_umb_bajar = round(float(params.get("desac_umbral_bajar", 7.0)), 2)
        conf_ent_on = bool(params.get("confirmacion_entrada_activa", False))
        conf_ent_velas = int(params.get("confirmacion_entrada_velas", 2))
        conf_qb_on = bool(params.get("confirmacion_quiebre_activa", False))
        conf_qb_velas = int(params.get("confirmacion_quiebre_velas", 2))
        etq_lateral = bool(params.get("etiqueta_neutral_lateral", False))
        ignorar_saltos = bool(params.get("ignorar_saltos_indicadores", False)) and marco_str in ("5m", "15m", "1h")
        histeresis_on = bool(params.get("histeresis_activa", False))
        histeresis_umb = round(float(params.get("histeresis_umbral_mantener", 4.0)), 2)
        desac_sal_on = bool(params.get("desac_salida_personalizada_activa", False))
        desac_sal_conf = bool(params.get("desac_salida_por_confluencia", True))
        desac_umb_conf = round(float(params.get("desac_umbral_confluencia_salida", 2.0)), 2)
        desac_sal_imp = bool(params.get("desac_salida_por_impulso", True))
        desac_umb_imp = round(float(params.get("desac_umbral_impulso_salida", 20.0)), 0)

        partes_av = [f"Umbral: {umbral_ver:g}"]
        if exigir_mtf:
            regla_txt = "100%" if mtf_estricto else "Mayoría"
            modo_corto = "Auto" if mtf_modo == "Automático" else "Manual"
            partes_av.append(
                f"MTF: {modo_corto} ({','.join(marcos_efectivos)} · {regla_txt})"
            )
        else:
            partes_av.append("MTF: Off")

        if busq_1d:
            partes_av.append(f"1D: {modo_1d}")

        filtros_on: list[str] = []
        if comb_activo:
            filtros_on.append(f"Comb(RVOL≥{rvol_sen:g})")
        if anti_chasing:
            filtros_on.append(f"Chasing({max_ext:g})")
        if filtro_chop:
            filtros_on.append("Chop")
        if ignorar_saltos:
            filtros_on.append("SinSaltos")
        mods_conf: list[str] = []
        if mod_reg:
            mods_conf.append("Rég")
        if mod_setup:
            mods_conf.append("Setup")
        if mod_rvol:
            mods_conf.append("RVOL")
        if mod_ext_esp:
            mods_conf.append("Ext+Esp")
        if mods_conf:
            filtros_on.append(f"Mod({'+'.join(mods_conf)})")
        if filtro_vela:
            filtros_on.append("Vela")
        if filtro_espacio:
            etq_esp = f"{esp_tp_pct:g}%" if gestion_riesgo_on else f"{esp_atr:g} ATR"
            filtros_on.append(f"Espacio({etq_esp})")
        partes_av.append(f"Filtros: {', '.join(filtros_on) if filtros_on else 'Ninguno'}")

        if pond_activo:
            suma_w = w_est + w_ind + w_flujo
            if suma_w > 0:
                pe = int(round((w_est / suma_w) * 100))
                pi = int(round((w_ind / suma_w) * 100))
                pf = max(0, 100 - pe - pi)
                partes_av.append(f"Pesos: {pe}/{pi}/{pf}")

        if desac_activa:
            etq_desac = f"Desac: {sens_desac}"
            if desac_bajar_umb:
                etq_desac += f" · Conf<{desac_umb_bajar:g}"
            if desac_sal_on and (desac_sal_conf or desac_sal_imp):
                conds_sal: list[str] = []
                if desac_sal_conf:
                    conds_sal.append(f"Conf≤{desac_umb_conf:g}")
                if desac_sal_imp:
                    conds_sal.append(f"Imp≤{int(desac_umb_imp)}%")
                etq_desac += f" (Cierre: {' o '.join(conds_sal)})"
            partes_av.append(etq_desac)
        else:
            partes_av.append("Desac: Off")

        resumen_avanzados = " | ".join(partes_av)

        snapshot = {
            "contexto_macro": {
                "activo": macro_activo,
                "escena": escena_macro,
                "modo": "NORMAL" if regimen_auto else modo_raw,
                "sesgo": "NEUTRAL" if regimen_auto else sesgo_raw,
                **({"regimen": regimen_auto, "regimen_sesgo": sesgo_raw} if regimen_auto else {}),
                "mult_macro": mult_json,
                "pausa_inmediata_noticia": pausa_noticia,
                "alcance_pausa_noticia": alcance_pausa,
                "tickers_pausa_noticia": tickers_pausa,
                "bloquear_evento_macro": bloquear_ev,
                "ventana_macro_min": ventana_min,
                "mult_evento_macro": mult_ev,
                "eventos_activos": eventos_activos,
            },
            "ajustes_avanzados": {
                "usar_umbral_personalizado": usar_umbral,
                "umbral_veredicto": umbral_ver,
                "filtros_combustible_activos": comb_activo,
                "rvol_min_senal": rvol_sen,
                "rvol_min_ruptura": rvol_rup,
                "rango_orb_min_pct": orb_min,
                "filtro_anti_chasing": anti_chasing,
                "max_ext_vwap_atr": max_ext,
                "filtro_regimen_chop": filtro_chop,
                # Solo se anota cuando está activo en intradía: las señales grabadas antes
                # siguen coincidiendo con la configuración "desactivada".
                **({"ignorar_saltos_indicadores": True} if ignorar_saltos else {}),
                "mod_confluencia_regimen": mod_reg,
                "mod_confluencia_setup": mod_setup,
                "mod_confluencia_rvol": mod_rvol,
                "mod_confluencia_ext_espacio": mod_ext_esp,
                "mult_estructura_activo": mult_est_activo,
                "filtro_calidad_vela": filtro_vela,
                "filtro_espacio_niveles": filtro_espacio,
                "espacio_min_tp_pct": esp_tp_pct,
                "espacio_min_atr": esp_atr,
                "espacio_solo_con_veredicto": esp_solo_ver,
                # Solo se anota cuando está activo: las señales grabadas antes de existir esta
                # opción (sin ORB) siguen coincidiendo con la configuración "desactivada".
                **({"espacio_incluir_orb": True} if esp_orb else {}),
                "exigir_alineacion_mtf": exigir_mtf,
                "mtf_modo_seleccion": mtf_modo,
                "marcos_consenso_mtf": marcos_efectivos,
                "consenso_mtf_estricto": mtf_estricto,
                "ponderacion_personalizada_activa": pond_activo,
                "peso_estrategias": w_est,
                "peso_indicadores": w_ind,
                "peso_flujo": w_flujo,
                "busqueda_direccional_1d": busq_1d,
                "modo_busqueda_1d": modo_1d,
                "deteccion_desaceleracion_activa": desac_activa,
                "sensibilidad_desaceleracion": sens_desac,
                "desac_al_bajar_umbral": desac_bajar_umb,
                "absorcion_impulso_activa": absorcion_on,
                "absorcion_en_ventas": absorcion_ventas,
                "pausa_sana_impulso_activa": pausa_sana_on,
                "desac_umbral_bajar": desac_umb_bajar,
                "confirmacion_entrada_activa": conf_ent_on,
                "confirmacion_entrada_velas": conf_ent_velas,
                "confirmacion_quiebre_activa": conf_qb_on,
                "confirmacion_quiebre_velas": conf_qb_velas,
                "etiqueta_neutral_lateral": etq_lateral,
                "histeresis_activa": histeresis_on,
                "histeresis_umbral_mantener": histeresis_umb,
                "desac_salida_personalizada_activa": desac_sal_on,
                "desac_salida_por_confluencia": desac_sal_conf,
                "desac_umbral_confluencia_salida": desac_umb_conf,
                "desac_salida_por_impulso": desac_sal_imp,
                "desac_umbral_impulso_salida": desac_umb_imp,
            },
        }
        return resumen_macro, resumen_avanzados, json.dumps(snapshot, ensure_ascii=False)

    @staticmethod
    def _firma_config_desde_snapshot(
        snap_raw: str | dict | None,
        *,
        ajustes_txt: str = "",
        contexto_txt: str = "",
        objetivo_r: str = "",
        metodo_r: str = "",
    ) -> str:
        """Firma canónica de la configuración con la que se tomó una señal (ajustes avanzados,
        contexto macro —sin `mult_macro` ni el régimen automático, que salen de las velas— y configuración de 1R/+R)."""
        obj = None
        if isinstance(snap_raw, dict):
            obj = snap_raw
        elif isinstance(snap_raw, str) and snap_raw.strip():
            try:
                parsed = json.loads(snap_raw)
                if isinstance(parsed, dict):
                    obj = parsed
            except Exception:
                obj = None
        if isinstance(obj, dict) and obj:
            cm = obj.get("contexto_macro")
            cm_norm = (
                {k: v for k, v in cm.items() if k not in ("mult_macro", "regimen", "regimen_sesgo")}
                if isinstance(cm, dict)
                else {}
            )
            av = obj.get("ajustes_avanzados") if isinstance(obj.get("ajustes_avanzados"), dict) else {}
            cr = obj.get("config_r") if isinstance(obj.get("config_r"), dict) else {}
            return json.dumps(
                {"contexto_macro": cm_norm, "ajustes_avanzados": av, "config_r": cr},
                sort_keys=True,
                default=str,
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "ajustes_avanzados": str(ajustes_txt or "").strip(),
                "contexto_macro": str(contexto_txt or "").strip(),
                "objetivo_r": str(objetivo_r or "").strip(),
                "metodo_r": str(metodo_r or "").strip(),
            },
            sort_keys=True,
            ensure_ascii=False,
        )

    @classmethod
    def _firma_config_actual(cls, params: dict | None, marco: str) -> str:
        """Firma canónica de la configuración vigente (mismo formato que `_firma_config_desde_snapshot`)."""
        from advisor.calibracion_probabilidad import resolver_config_r_calibracion

        marco_str = str(marco or "5m").strip()
        cfg_r_sig = resolver_config_r_calibracion(params)
        config_r_snapshot = {
            "objetivo_r": float(cfg_r_sig.get("objetivo_r", 1.0) or 1.0),
            "gestion_riesgo_activa": bool(cfg_r_sig.get("gestion_riesgo_activa", False)),
            **{
                k: v
                for k, v in (cfg_r_sig.get("sl_cfg") or {}).items()
                if k != "delta_sl_pct"
            },
        }
        ctx_txt, av_txt, cfg_json = cls.construir_snapshot_config(params=params, marco=marco_str)
        snap_obj = None
        if cfg_json:
            try:
                parsed = json.loads(cfg_json)
                if isinstance(parsed, dict):
                    parsed["config_r"] = config_r_snapshot
                    snap_obj = parsed
            except Exception:
                snap_obj = None
        return cls._firma_config_desde_snapshot(
            snap_obj,
            ajustes_txt=av_txt,
            contexto_txt=ctx_txt,
            objetivo_r=str(cfg_r_sig.get("etiqueta_r", "+1R") or "+1R").strip(),
            metodo_r=str(cfg_r_sig.get("metodo_sl", "ATR + Piso mínimo") or "ATR + Piso mínimo").strip(),
        )

    @classmethod
    def _claves_existentes_para_config(
        cls,
        hist: pd.DataFrame,
        firma_cfg: str | None,
    ) -> set[tuple[str, str, str, str]]:
        """Devuelve las claves `(fecha_ny, marco, ticker, veredicto)` ya grabadas cuya configuración
        coincide con `firma_cfg` (si `firma_cfg` es None, devuelve todas sin distinguir configuración)."""
        claves: set[tuple[str, str, str, str]] = set()
        if hist is None or hist.empty:
            return claves
        if firma_cfg is None:
            claves.update(
                zip(
                    hist["fecha_ny"].astype(str).str.strip(),
                    hist["marco"].astype(str).str.strip(),
                    hist["ticker"].astype(str).str.strip().str.upper(),
                    hist["veredicto"].astype(str).str.strip().str.upper(),
                )
            )
            return claves
        for _, row in hist.iterrows():
            firma_row = cls._firma_config_desde_snapshot(
                row.get("config_snapshot"),
                ajustes_txt=str(row.get("ajustes_avanzados", "") or ""),
                contexto_txt=str(row.get("contexto_macro", "") or ""),
                objetivo_r=str(row.get("objetivo_r", "") or ""),
                metodo_r=str(row.get("metodo_r", "") or ""),
            )
            if firma_row == firma_cfg:
                claves.add(
                    (
                        str(row.get("fecha_ny", "")).strip(),
                        str(row.get("marco", "")).strip(),
                        str(row.get("ticker", "")).strip().upper(),
                        str(row.get("veredicto", "")).strip().upper(),
                    )
                )
        return claves

    @staticmethod
    def resolver_tickers_permitidos_grabacion(
        alcance: str,
        tickers_especificos: list[str] | tuple[str, ...] | set[str] | None = None,
        favoritos: list[str] | tuple[str, ...] | set[str] | None = None,
        sectores: list[str] | None = None,
        radar: list[str] | None = None,
    ) -> set[str] | None:
        """
        Devuelve `None` si se deben grabar todos los activos del Radar, o un `set[str]`
        con los tickers permitidos cuando el alcance es 'Favoritos', 'Activos específicos' o
        'Por sector' (los de `radar` que están en `sectores`).
        """
        alc = normalizar_alcance_grabacion(alcance)
        if alc == "Todos los activos":
            return None
        if alc == "Por sector":
            from nucleo import alcance_sector

            return set(alcance_sector.filtrar(radar, sectores))
        fuente = favoritos if alc == "Favoritos" else tickers_especificos
        return {
            str(t).strip().upper()
            for t in (fuente or [])
            if str(t).strip()
        }

    @classmethod
    def registrar_senales_desde_cuadro(cls, *args, **kwargs) -> int:
        """Registra señales nuevas (deduplicadas) protegiendo el ciclo leer-modificar-escribir."""
        with cls.bloqueo_historial():
            return cls._registrar_senales_desde_cuadro_sin_lock(*args, **kwargs)

    @classmethod
    def _registrar_senales_desde_cuadro_sin_lock(
        cls,
        cuadro_est: pd.DataFrame | None,
        marco: str,
        datos_mtf: dict | None = None,
        cuadro_ind: pd.DataFrame | None = None,
        grabar_activo: bool = False,
        claves_suprimidas: set[tuple[str, str, str, str]] | None = None,
        params: dict | None = None,
        origen: str = "En vivo",
        tickers_permitidos: set[str] | list[str] | tuple[str, ...] | None = None,
        direccion_grabacion: str | None = None,
    ) -> int:
        """Graba nuevas señales COMPRA/VENTA (sin datos de capital/sizing) solo si grabar_activo=True."""
        if not grabar_activo:
            return 0
        if cuadro_est is None or cuadro_est.empty:
            return 0
        if "Ticker" not in cuadro_est.columns or "Veredicto" not in cuadro_est.columns:
            return 0
        permitidos_set: set[str] | None = None
        if tickers_permitidos is not None:
            permitidos_set = {
                str(t).strip().upper()
                for t in tickers_permitidos
                if str(t).strip()
            }
            if not permitidos_set:
                return 0
        origen_norm = normalizar_origen_senal(origen)
        if direccion_grabacion is None and isinstance(params, dict):
            direccion_grabacion = params.get("grabar_direccion")
        filtro_direccion = normalizar_direccion_grabacion(direccion_grabacion)

        try:
            hist = cls.cargar_historial(estricto=True)
        except HistorialNoLegible as exc:
            # Sin poder leer lo ya grabado no se graba nada (se reintenta en la siguiente vela).
            _log.warning("No se graban señales: no se pudo leer el historial (%s)", exc)
            return 0
        marco_str = str(marco or "5m").strip()
        firma_cfg_actual = (
            cls._firma_config_actual(params, marco_str)
            if isinstance(params, dict) and params
            else None
        )
        if isinstance(params, dict) and params:
            # 🤖 Con «Automático» se graba el mercado que había, no «Normal / Neutral».
            from nucleo import macro_automatico

            params = macro_automatico.aplicar(params, datos_mtf)
        claves_existentes: set[tuple[str, str, str, str]] = set()
        if isinstance(claves_suprimidas, (set, list, tuple)):
            claves_existentes.update(claves_suprimidas)
        if not hist.empty:
            claves_existentes.update(cls._claves_existentes_para_config(hist, firma_cfg_actual))

        nuevas_filas: list[dict] = []
        from advisor.calibracion_probabilidad import resolver_config_r_calibracion

        cfg_r_sig = resolver_config_r_calibracion(params)
        objetivo_r_txt = str(cfg_r_sig.get("etiqueta_r", "+1R") or "+1R").strip()
        metodo_r_txt = str(cfg_r_sig.get("metodo_sl", "ATR + Piso mínimo") or "ATR + Piso mínimo").strip()
        # Configuración completa de 1R al momento de grabar (para poder reutilizarla en Calibración).
        config_r_snapshot = {
            "objetivo_r": float(cfg_r_sig.get("objetivo_r", 1.0) or 1.0),
            "gestion_riesgo_activa": bool(cfg_r_sig.get("gestion_riesgo_activa", False)),
            **{
                k: v
                for k, v in (cfg_r_sig.get("sl_cfg") or {}).items()
                if k != "delta_sl_pct"
            },
        }

        for _, fila in cuadro_est.iterrows():
            direccion = normalizar_direccion_veredicto(fila.get("Veredicto"))
            if direccion is None:
                continue
            if not direccion_permitida_grabacion(direccion, filtro_direccion):
                continue

            ticker = str(fila.get("Ticker", "")).strip().upper()
            if not ticker:
                continue
            if permitidos_set is not None and ticker not in permitidos_set:
                continue

            precio_senal, fecha_ny, hora_ny, vela_ts = cls._extraer_precio_y_vela(
                ticker=ticker,
                marco=marco_str,
                datos_mtf=datos_mtf,
                cuadro_ind=cuadro_ind,
            )
            if np.isnan(precio_senal) or precio_senal <= 0.0:
                continue

            clave = (fecha_ny, marco_str, ticker, direccion)
            if clave in claves_existentes:
                continue
            claves_existentes.add(clave)

            confluencia = _a_float(
                fila.get("Score_Total", fila.get("Confluencia", np.nan)), np.nan
            )
            rvol = _a_float(fila.get("RVOL", np.nan), np.nan)
            atr_senal = _a_float(fila.get("ATR", np.nan), np.nan)
            if not (np.isfinite(atr_senal) and atr_senal > 0.0):
                df_m_atr = (
                    datos_mtf.get(ticker, {}).get(marco_str)
                    if isinstance(datos_mtf, dict) and isinstance(datos_mtf.get(ticker), dict)
                    else None
                )
                if isinstance(df_m_atr, pd.DataFrame) and not df_m_atr.empty:
                    for col_a in ("ATR", "ATR_14"):
                        if col_a in df_m_atr.columns:
                            s_a = pd.to_numeric(df_m_atr[col_a], errors="coerce").dropna()
                            if not s_a.empty and float(s_a.iloc[-1]) > 0.0:
                                atr_senal = float(s_a.iloc[-1])
                                break
            sl_senal = _a_float(fila.get("SL", np.nan), np.nan)
            tp_senal = _a_float(fila.get("TP", np.nan), np.nan)
            if not (np.isfinite(sl_senal) and sl_senal > 0.0):
                from stop_loss_calculator import calcular_distancia_stop_loss

                sl_cfg_sig = pares.sin_montos_fijos(cfg_r_sig.get("sl_cfg") or {}, ticker)
                df_m_sl = (
                    datos_mtf.get(ticker, {}).get(marco_str)
                    if isinstance(datos_mtf, dict) and isinstance(datos_mtf.get(ticker), dict)
                    else None
                )
                atr_ref_sig = (
                    atr_senal
                    if (np.isfinite(atr_senal) and atr_senal > 0.0)
                    else precio_senal * 0.004
                )
                try:
                    dist_sig = calcular_distancia_stop_loss(
                        precio=precio_senal,
                        atr=atr_ref_sig,
                        veredicto=direccion,
                        df_marco=df_m_sl,
                        metodo_sl=str(sl_cfg_sig.get("metodo_sl", "ATR + Piso mínimo")),
                        mult_atr_sl=float(sl_cfg_sig.get("mult_atr_sl", 1.50)),
                        piso_sl_pct=float(sl_cfg_sig.get("piso_sl_pct", 0.20)),
                        tipo_piso_sl=str(sl_cfg_sig.get("tipo_piso_sl", "%")),
                        sl_pct_fijo=float(sl_cfg_sig.get("sl_pct_fijo", 0.50)),
                        lookback_estructura_sl=int(sl_cfg_sig.get("lookback_estructura_sl", 20)),
                        mult_rango_sl=float(sl_cfg_sig.get("mult_rango_sl", 1.00)),
                        delta_sl_valor=sl_cfg_sig.get("delta_sl_valor", sl_cfg_sig.get("delta_sl_pct", 0.10)),
                        tipo_delta_sl=str(sl_cfg_sig.get("tipo_delta_sl", "%")),
                        delta_sl_pct=float(sl_cfg_sig.get("delta_sl_pct", 0.10)),
                    )
                except Exception:
                    dist_sig = max(precio_senal * 0.002, 1.50 * atr_ref_sig)
                if np.isfinite(dist_sig) and float(dist_sig) > 1e-12:
                    sl_senal = (
                        max(pares.paso_precio(precio_senal, ticker), precio_senal - float(dist_sig))
                        if direccion == "COMPRA"
                        else precio_senal + float(dist_sig)
                    )
            setup = str(fila.get("Setup", "-") or "-").strip()
            regimen = str(fila.get("Regimen", "-") or "-").strip()
            espacio = str(fila.get("Espacio", "-") or "-").strip()
            mult_macro_fila = _a_float(fila.get("Mult_Macro", np.nan), np.nan)
            ctx_macro_txt, av_txt, cfg_json = cls.construir_snapshot_config(
                params=params,
                marco=marco_str,
                mult_macro=mult_macro_fila if np.isfinite(mult_macro_fila) else None,
            )
            try:
                snap_obj = json.loads(cfg_json) if cfg_json else {}
                if isinstance(snap_obj, dict):
                    snap_obj["config_r"] = config_r_snapshot
                    cfg_json = json.dumps(snap_obj, ensure_ascii=False)
            except Exception:
                pass

            nuevas_filas.append(
                {
                    "id": f"sig_{uuid.uuid4().hex[:8]}",
                    "fecha_ny": fecha_ny,
                    "hora_ny": hora_ny,
                    "vela_ts": vela_ts,
                    "ticker": ticker,
                    "marco": marco_str,
                    "veredicto": direccion,
                    "origen": origen_norm,
                    "precio_senal": pares.exacto(precio_senal, ticker),
                    "confluencia": round(float(confluencia), 2) if np.isfinite(confluencia) else np.nan,
                    "setup": setup,
                    "regimen": regimen,
                    "espacio": espacio,
                    "objetivo_r": objetivo_r_txt,
                    "metodo_r": metodo_r_txt,
                    "rvol": round(float(rvol), 2) if np.isfinite(rvol) else np.nan,
                    "contexto_macro": ctx_macro_txt,
                    "ajustes_avanzados": av_txt,
                    "config_snapshot": cfg_json,
                    "operada": False,
                    "nota": "",
                    "atr_senal": pares.exacto(atr_senal, ticker) if (np.isfinite(atr_senal) and atr_senal > 0.0) else np.nan,
                    "sl_senal": pares.exacto(sl_senal, ticker) if (np.isfinite(sl_senal) and sl_senal > 0.0) else np.nan,
                    "tp_senal": pares.exacto(tp_senal, ticker) if (np.isfinite(tp_senal) and tp_senal > 0.0) else np.nan,
                    "exito_1r": "",
                    "mfe_r_final": np.nan,
                    "mae_r_final": np.nan,
                    "evaluada_definitiva": False,
                }
            )

        if not nuevas_filas:
            return 0

        df_nuevas = pd.DataFrame(nuevas_filas, columns=COLUMNAS_HISTORIAL)
        combinado = df_nuevas if hist.empty else pd.concat([hist, df_nuevas], ignore_index=True)
        cls.guardar_historial(combinado)
        return len(nuevas_filas)

    @staticmethod
    def _normalizar_ts_ny_seguro(valor) -> pd.Timestamp | None:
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

    @classmethod
    def seleccionar_instantes_retrospectivos(
        cls,
        instantes: list[pd.Timestamp] | tuple[pd.Timestamp, ...],
        *,
        desde_ts_iso: str,
        hasta_ts_iso: str | None = None,
        incluir_desde: bool = False,
    ) -> list[pd.Timestamp]:
        """
        Devuelve los instantes en orden cronológico estricto comprendidos entre
        `desde_ts_iso` (inclusivo o exclusivo) y `hasta_ts_iso` (inclusivo, o hasta el final si es None).
        """
        if not instantes:
            return []
        ts_desde = cls._normalizar_ts_ny_seguro(desde_ts_iso)
        if ts_desde is None:
            return []
        ts_hasta = cls._normalizar_ts_ny_seguro(hasta_ts_iso) if hasta_ts_iso else None

        norm_list: list[pd.Timestamp] = []
        for raw_ts in instantes:
            ts_n = cls._normalizar_ts_ny_seguro(raw_ts)
            if ts_n is not None:
                norm_list.append(ts_n)
        norm_list.sort()

        salida: list[pd.Timestamp] = []
        for ts_n in norm_list:
            if incluir_desde:
                if ts_n < ts_desde:
                    continue
            else:
                if ts_n <= ts_desde:
                    continue
            if ts_hasta is not None and ts_n > ts_hasta:
                continue
            salida.append(ts_n)
        return salida

    @classmethod
    def ejecutar_barrido_retrospectivo(
        cls,
        *,
        instantes: list[pd.Timestamp] | tuple[pd.Timestamp, ...],
        datos_mtf_raw: dict,
        marco: str,
        params: dict,
        desde_ts_iso: str,
        hasta_ts_iso: str | None = None,
        incluir_desde: bool = False,
        claves_suprimidas: set[tuple[str, str, str, str]] | None = None,
        recortador_fn=None,
        evaluador_fn=None,
        snapshot_actual: tuple[str, pd.DataFrame, pd.DataFrame, dict] | None = None,
        tickers_permitidos: set[str] | list[str] | tuple[str, ...] | None = None,
        max_velas: int | None = None,
    ) -> dict:
        """
        Si `max_velas` se indica, procesa como máximo esa cantidad de velas y devuelve
        `completado=False` cuando quedan velas pendientes (para continuar por bloques).

        Recorre cronológicamente las velas hacia adelante desde `desde_ts_iso` hasta
        `hasta_ts_iso` (o la última vela disponible si no se indica fin) y registra
        las señales nuevas marcadas como `Retrospectiva` con deduplicación compartida.
        """
        permitidos_set: set[str] | None = None
        if tickers_permitidos is not None:
            permitidos_set = {
                str(t).strip().upper()
                for t in tickers_permitidos
                if str(t).strip()
            }
            if not permitidos_set:
                return {"velas_evaluadas": 0, "senales_nuevas": 0, "ultimo_ts_iso": None, "completado": True, "velas_restantes": 0}

        objetivo = cls.seleccionar_instantes_retrospectivos(
            instantes,
            desde_ts_iso=desde_ts_iso,
            hasta_ts_iso=hasta_ts_iso,
            incluir_desde=incluir_desde,
        )
        if not objetivo or not isinstance(datos_mtf_raw, dict) or not datos_mtf_raw:
            return {"velas_evaluadas": 0, "senales_nuevas": 0, "ultimo_ts_iso": None, "completado": True, "velas_restantes": 0}
        velas_restantes = 0
        if max_velas is not None and int(max_velas) > 0 and len(objetivo) > int(max_velas):
            velas_restantes = len(objetivo) - int(max_velas)
            objetivo = list(objetivo)[: int(max_velas)]

        datos_mtf_eval = (
            {
                tk: v
                for tk, v in datos_mtf_raw.items()
                if str(tk).strip().upper() in permitidos_set
            }
            if permitidos_set is not None
            else dict(datos_mtf_raw)
        )
        if not datos_mtf_eval:
            return {"velas_evaluadas": 0, "senales_nuevas": 0, "ultimo_ts_iso": None, "completado": True, "velas_restantes": 0}
        # SPY es la referencia de mercado del motor (fuerza relativa): se conserva aunque no se grabe.
        if "SPY" in datos_mtf_raw and "SPY" not in datos_mtf_eval:
            datos_mtf_eval["SPY"] = datos_mtf_raw["SPY"]

        # --- Eficiencia: no re-evaluar activos cuya señal del día ya está grabada ---
        p_base = params if isinstance(params, dict) else {}
        filtro_dir = normalizar_direccion_grabacion(p_base.get("grabar_direccion"))
        dirs_permitidas = (
            ("COMPRA",) if filtro_dir == "Compras" else ("VENTA",) if filtro_dir == "Ventas" else ("COMPRA", "VENTA")
        )
        tickers_cfg = [
            str(t).strip().upper() for t in (p_base.get("tickers") or []) if str(t).strip()
        ]
        universo = [
            tk
            for tk in (tickers_cfg or [str(k).strip().upper() for k in datos_mtf_eval])
            if tk in datos_mtf_eval and (permitidos_set is None or tk in permitidos_set)
        ]
        marco_str = str(marco or "5m").strip()
        # Con la bolsa cerrada solo se mueven las criptos y las divisas: las acciones ya se evaluaron en su última vela.
        de_bolsa: set[pd.Timestamp] | None = None
        if any(pares.clase(tk) for tk in universo) and not all(pares.clase(tk) for tk in universo):
            from replay_engine import obtener_instantes_disponibles

            acciones = [tk for tk in universo if not pares.clase(tk)]
            de_bolsa = set(
                obtener_instantes_disponibles({t: v for t, v in datos_mtf_raw.items() if not pares.clase(t)}, marco_str, acciones)
            )
        firma_cfg_actual = (
            cls._firma_config_actual(p_base, marco_str)
            if isinstance(p_base, dict) and p_base
            else None
        )

        def _claves_grabadas() -> set[tuple[str, str, str, str]]:
            claves: set[tuple[str, str, str, str]] = set()
            if isinstance(claves_suprimidas, (set, list, tuple)):
                claves.update(claves_suprimidas)
            hist_c = cls.cargar_historial()
            if not hist_c.empty:
                claves.update(cls._claves_existentes_para_config(hist_c, firma_cfg_actual))
            return claves

        claves_ya = _claves_grabadas()

        if recortador_fn is None:
            from replay_engine import recortar_datos_mtf_en_instante

            recortador_fn = recortar_datos_mtf_en_instante
        if evaluador_fn is None:
            from nucleo.market_service import MarketDataService

            evaluador_fn = MarketDataService.construir_advisor_y_tableros

        snap_ts_ny = None
        if (
            isinstance(snapshot_actual, tuple)
            and len(snapshot_actual) == 4
            and snapshot_actual[0]
        ):
            snap_ts_ny = cls._normalizar_ts_ny_seguro(snapshot_actual[0])

        velas_eval = 0
        senales_nuevas = 0
        ultimo_ts_iso: str | None = None
        for ts_obj in objetivo:
            ts_iso = ts_obj.isoformat()
            if snap_ts_ny is not None and ts_obj == snap_ts_ny:
                cuadro_est_t = snapshot_actual[1]
                cuadro_ind_t = snapshot_actual[2]
                datos_t = snapshot_actual[3]
            else:
                ts_ny_obj = cls._normalizar_ts_ny_seguro(ts_iso)
                fecha_obj = ts_ny_obj.strftime("%Y-%m-%d") if ts_ny_obj is not None else ""
                pendientes = [
                    tk
                    for tk in universo
                    if (de_bolsa is None or pares.clase(tk) or ts_obj in de_bolsa)
                    and (not fecha_obj or any((fecha_obj, marco_str, tk, d) not in claves_ya for d in dirs_permitidas))
                ]
                if not pendientes:
                    # Todas las señales posibles de ese día ya están grabadas: no hace falta evaluar la vela.
                    velas_eval += 1
                    ultimo_ts_iso = ts_iso
                    continue
                datos_sub = {tk: datos_mtf_eval[tk] for tk in pendientes}
                if "SPY" in datos_mtf_eval:
                    datos_sub["SPY"] = datos_mtf_eval["SPY"]
                datos_t = recortador_fn(datos_sub, ts_iso, marco_activo=marco)
                if not datos_t:
                    continue
                _, cuadro_ind_t, cuadro_est_t = evaluador_fn(
                    params={**p_base, "tickers": pendientes, "replay_ts_iso": ts_iso}, datos_mtf=datos_t
                )
            velas_eval += 1
            ultimo_ts_iso = ts_iso
            n_nuevas_t = cls.registrar_senales_desde_cuadro(
                cuadro_est=cuadro_est_t,
                marco=marco,
                datos_mtf=datos_t,
                cuadro_ind=cuadro_ind_t,
                grabar_activo=True,
                claves_suprimidas=claves_suprimidas,
                params=params,
                origen="Retrospectiva",
                tickers_permitidos=permitidos_set,
            )
            senales_nuevas += n_nuevas_t
            if n_nuevas_t > 0:
                claves_ya = _claves_grabadas()

        if ultimo_ts_iso is None and objetivo:
            # Ninguna vela produjo datos: avanzar igualmente para no quedarse atascado
            ultimo_ts_iso = objetivo[-1].isoformat()
        return {
            "velas_evaluadas": velas_eval,
            "senales_nuevas": senales_nuevas,
            "ultimo_ts_iso": ultimo_ts_iso,
            "completado": velas_restantes == 0,
            "velas_restantes": velas_restantes,
        }

    @staticmethod
    def evaluar_resultado_1r_en_velas(
        direccion: str,
        precio_senal: float,
        r_unit: float,
        post_df: pd.DataFrame,
        *,
        objetivo_r: float = 1.0,
    ) -> dict:
        """
        Evalúa en orden cronológico vela por vela si el precio alcanza +kR antes de tocar -1R
        (por defecto k=1.0 → +1R). Si ambos se tocan en la misma vela, aplica criterio conservador (exito_1r = 0).
        """
        try:
            mult_r = float(objetivo_r)
        except (TypeError, ValueError):
            mult_r = 1.0
        if not np.isfinite(mult_r) or mult_r <= 0.0:
            mult_r = 1.0
        if (
            not isinstance(post_df, pd.DataFrame)
            or post_df.empty
            or not np.isfinite(precio_senal)
            or precio_senal <= 0.0
            or not np.isfinite(r_unit)
            or r_unit <= 1e-9
            or direccion not in ("COMPRA", "VENTA")
        ):
            return {"resuelta": False, "exito_1r": None, "mfe_r": np.nan, "mae_r": np.nan}

        if direccion == "COMPRA":
            objetivo_1r = precio_senal + (mult_r * r_unit)
            stop_1r = precio_senal - r_unit
        else:
            objetivo_1r = precio_senal - (mult_r * r_unit)
            stop_1r = precio_senal + r_unit

        highs = pd.to_numeric(post_df["High"], errors="coerce").to_numpy(dtype=float)
        lows = pd.to_numeric(post_df["Low"], errors="coerce").to_numpy(dtype=float)

        mfe_r = 0.0
        mae_r = 0.0
        for h_v, l_v in zip(highs, lows):
            if not (np.isfinite(h_v) and np.isfinite(l_v)):
                continue
            if direccion == "COMPRA":
                fav_r = max(0.0, (h_v - precio_senal) / r_unit)
                adv_r = max(0.0, (precio_senal - l_v) / r_unit)
                toco_sl = l_v <= stop_1r + 1e-9
                toco_1r = h_v >= objetivo_1r - 1e-9
            else:
                fav_r = max(0.0, (precio_senal - l_v) / r_unit)
                adv_r = max(0.0, (h_v - precio_senal) / r_unit)
                toco_sl = h_v >= stop_1r - 1e-9
                toco_1r = l_v <= objetivo_1r + 1e-9
            mfe_r = max(mfe_r, fav_r)
            mae_r = max(mae_r, adv_r)
            if toco_sl and toco_1r:
                return {
                    "resuelta": True,
                    "exito_1r": 0,
                    "mfe_r": round(mfe_r, 2),
                    "mae_r": round(mae_r, 2),
                }
            if toco_sl:
                return {
                    "resuelta": True,
                    "exito_1r": 0,
                    "mfe_r": round(mfe_r, 2),
                    "mae_r": round(mae_r, 2),
                }
            if toco_1r:
                return {
                    "resuelta": True,
                    "exito_1r": 1,
                    "mfe_r": round(mfe_r, 2),
                    "mae_r": round(mae_r, 2),
                }
        return {
            "resuelta": False,
            "exito_1r": None,
            "mfe_r": round(mfe_r, 2),
            "mae_r": round(mae_r, 2),
        }

    @classmethod
    def evaluar_historial_con_datos(
        cls,
        df_hist: pd.DataFrame | None,
        datos_mtf: dict | None,
        *,
        persistir_resueltas: bool = False,
    ) -> pd.DataFrame:
        """Agrega seguimiento de precio y congela el resultado cronológico +1R/-1R."""
        if df_hist is None or df_hist.empty:
            return cls.df_vacio()

        out = df_hist.copy().reset_index(drop=True)
        for col_extra, val_def in (
            ("atr_senal", np.nan),
            ("sl_senal", np.nan),
            ("tp_senal", np.nan),
            ("exito_1r", ""),
            ("mfe_r_final", np.nan),
            ("mae_r_final", np.nan),
            ("evaluada_definitiva", False),
        ):
            if col_extra not in out.columns:
                out[col_extra] = val_def

        precios_actuales: list[float] = []
        vars_pct: list[float] = []
        max_favor_list: list[float] = []
        max_contra_list: list[float] = []
        estados: list[str] = []
        exitos_1r: list[str] = []
        mfes_r: list[float] = []
        maes_r: list[float] = []
        definitivas: list[bool] = []
        hubo_nuevas_resueltas = False

        for _, row in out.iterrows():
            ticker = str(row.get("ticker", "")).strip().upper()
            marco = str(row.get("marco", "5m")).strip()
            direccion = normalizar_direccion_veredicto(row.get("veredicto"))
            p_senal = _a_float(row.get("precio_senal"), np.nan)
            vela_ts_raw = str(row.get("vela_ts", "")).strip()

            exito_prev = str(row.get("exito_1r", "") or "").strip()
            ya_def = _parsear_bool(row.get("evaluada_definitiva", False)) and exito_prev in ("0", "1")
            mfe_r_val = _a_float(row.get("mfe_r_final"), np.nan)
            mae_r_val = _a_float(row.get("mae_r_final"), np.nan)
            exito_val = exito_prev if ya_def else ""
            es_def = ya_def

            atr_s = _a_float(row.get("atr_senal"), np.nan)
            sl_s = _a_float(row.get("sl_senal"), np.nan)
            r_unit = np.nan
            if np.isfinite(p_senal) and p_senal > 0.0:
                if np.isfinite(sl_s) and sl_s > 0.0:
                    d_sl = (p_senal - sl_s) if direccion == "COMPRA" else (sl_s - p_senal)
                    if d_sl > 1e-12:
                        r_unit = float(d_sl)
                if not np.isfinite(r_unit) and np.isfinite(atr_s) and atr_s > 0.0:
                    r_unit = max(p_senal * 0.002, 1.5 * atr_s)

            precio_act = np.nan
            var_pct = np.nan
            max_fav = np.nan
            max_con = np.nan
            estado = "Sin datos"

            df_eval = None
            marco_eval = marco
            if isinstance(datos_mtf, dict) and isinstance(datos_mtf.get(ticker), dict):
                info_tk = datos_mtf[ticker]
                orden_busqueda = (
                    ["5m", marco, "15m", "1h", "4h", "1D", "1W"]
                    if marco in ("5m", "15m", "1h", "4h")
                    else [marco, "1D", "1W", "1h", "5m"]
                )
                for m_cand in orden_busqueda:
                    cand = info_tk.get(m_cand)
                    if isinstance(cand, pd.DataFrame) and not cand.empty:
                        df_eval = cand
                        marco_eval = m_cand
                        break

            if (
                df_eval is not None
                and np.isfinite(p_senal)
                and p_senal > 0.0
                and direccion in ("COMPRA", "VENTA")
                and "Close" in df_eval.columns
            ):
                s_close = pd.to_numeric(df_eval["Close"], errors="coerce").dropna()
                if not s_close.empty:
                    precio_act = float(s_close.iloc[-1])
                    if direccion == "COMPRA":
                        var_pct = ((precio_act - p_senal) / p_senal) * 100.0
                    else:
                        var_pct = ((p_senal - precio_act) / p_senal) * 100.0

                idx_ny = _normalizar_indice_ny(df_eval, marco_eval)
                ts_senal = None
                if vela_ts_raw:
                    try:
                        ts_tmp = pd.Timestamp(vela_ts_raw)
                        if ts_tmp.tzinfo is None:
                            ts_tmp = ts_tmp.tz_localize("America/New_York")
                        else:
                            ts_tmp = ts_tmp.tz_convert("America/New_York")
                        ts_senal = ts_tmp
                    except Exception:
                        ts_senal = None

                post_df = pd.DataFrame()
                if idx_ny is not None and ts_senal is not None:
                    mask_post = _tras_la_senal(idx_ny, ts_senal, marco, marco_eval, ticker)
                    if mask_post.any():
                        post_df = df_eval.loc[mask_post]

                if not np.isfinite(r_unit) and "ATR" in df_eval.columns:
                    s_a_fb = pd.to_numeric(df_eval["ATR"], errors="coerce").dropna()
                    if not s_a_fb.empty and float(s_a_fb.iloc[-1]) > 0.0:
                        r_unit = max(p_senal * 0.002, 1.5 * float(s_a_fb.iloc[-1]))
                if not np.isfinite(r_unit):
                    r_unit = max(pares.paso_precio(p_senal, ticker), p_senal * 0.005)

                if post_df.empty:
                    estado = "Reciente"
                    var_pct = np.nan
                else:
                    highs = (
                        pd.to_numeric(post_df["High"], errors="coerce").dropna()
                        if "High" in post_df.columns
                        else pd.Series(dtype=float)
                    )
                    lows = (
                        pd.to_numeric(post_df["Low"], errors="coerce").dropna()
                        if "Low" in post_df.columns
                        else pd.Series(dtype=float)
                    )
                    if not highs.empty and not lows.empty:
                        if direccion == "COMPRA":
                            max_fav = max(0.0, ((float(highs.max()) - p_senal) / p_senal) * 100.0)
                            max_con = max(0.0, ((p_senal - float(lows.min())) / p_senal) * 100.0)
                        else:
                            max_fav = max(0.0, ((p_senal - float(lows.min())) / p_senal) * 100.0)
                            max_con = max(0.0, ((float(highs.max()) - p_senal) / p_senal) * 100.0)

                    if not ya_def:
                        res_1r = cls.evaluar_resultado_1r_en_velas(
                            direccion=direccion,
                            precio_senal=p_senal,
                            r_unit=r_unit,
                            post_df=post_df,
                        )
                        if res_1r["resuelta"] and res_1r["exito_1r"] in (0, 1):
                            exito_val = str(res_1r["exito_1r"])
                            mfe_r_val = res_1r["mfe_r"]
                            mae_r_val = res_1r["mae_r"]
                            es_def = True
                            hubo_nuevas_resueltas = True
                        else:
                            mfe_r_val = res_1r["mfe_r"]
                            mae_r_val = res_1r["mae_r"]

                    if np.isfinite(var_pct):
                        if var_pct > 0.10:
                            estado = "A favor"
                        elif var_pct < -0.10:
                            estado = "En contra"
                        else:
                            estado = "Plano"

            precios_actuales.append(pares.redondear(precio_act, ticker) if np.isfinite(precio_act) else np.nan)
            vars_pct.append(round(var_pct, 2) if np.isfinite(var_pct) else np.nan)
            max_favor_list.append(round(max_fav, 2) if np.isfinite(max_fav) else np.nan)
            max_contra_list.append(round(max_con, 2) if np.isfinite(max_con) else np.nan)
            estados.append(estado)
            exitos_1r.append(exito_val)
            mfes_r.append(round(mfe_r_val, 2) if np.isfinite(mfe_r_val) else np.nan)
            maes_r.append(round(mae_r_val, 2) if np.isfinite(mae_r_val) else np.nan)
            definitivas.append(bool(es_def))

        out["precio_actual"] = precios_actuales
        out["var_pct"] = vars_pct
        out["max_favor_pct"] = max_favor_list
        out["max_contra_pct"] = max_contra_list
        out["estado"] = estados
        out["exito_1r"] = exitos_1r
        out["mfe_r_final"] = mfes_r
        out["mae_r_final"] = maes_r
        out["evaluada_definitiva"] = definitivas

        if persistir_resueltas and hubo_nuevas_resueltas:
            try:
                cls._persistir_resultados_por_id(out)
            except Exception:
                pass
        return out

    @classmethod
    def _persistir_resultados_por_id(cls, df_res: pd.DataFrame) -> None:
        """
        Guarda solo las columnas de resultado (+R/-1R) de las señales evaluadas, sobre el historial
        ACTUAL: no borra señales que otro proceso o hilo haya agregado mientras tanto.
        """
        cols_res = [c for c in ("exito_1r", "mfe_r_final", "mae_r_final", "evaluada_definitiva") if c in df_res.columns]
        if not cols_res or "id" not in df_res.columns:
            return
        por_id = df_res.set_index(df_res["id"].astype(str))[cols_res]
        por_id = por_id[~por_id.index.duplicated(keep="last")]
        with cls.bloqueo_historial():
            actual = cls.cargar_historial(estricto=True)
            if actual.empty:
                return
            ids = actual["id"].astype(str)
            mask = ids.isin(por_id.index)
            if not mask.any():
                return
            for c in cols_res:
                actual.loc[mask, c] = ids[mask].map(por_id[c]).values
            cls.guardar_historial(actual)

    @classmethod
    def evaluar_historial_para_objetivo_r(
        cls,
        df_hist: pd.DataFrame | None,
        datos_mtf: dict | None,
        *,
        objetivo_r: float = 1.0,
        sl_cfg: dict | None = None,
        filtrar_por_config_grabada: bool = True,
        params_ajustes: dict | None = None,
        ajustes_objetivo: str | None = None,
    ) -> pd.DataFrame:
        """
        Evalúa el historial grabado para el múltiplo objetivo `+kR` y método de Stop Loss
        activos (`sl_cfg`). Cuando `filtrar_por_config_grabada=True` (por defecto), solo
        incluye señales grabadas cuyo `objetivo_r` y `metodo_r` coinciden con la configuración
        consultada (las señales antiguas sin esos campos solo aplican a `+1R` y `ATR + Piso mínimo`).
        Si además se pasa `params_ajustes`, solo incluye señales cuyos `ajustes_avanzados`
        grabados coinciden con los Ajustes Avanzados actuales (las que no los tienen se excluyen).
        Si se pasa `ajustes_objetivo` (texto de Ajustes Avanzados grabado), se compara contra ese
        texto en lugar de la configuración actual.
        Deja en `out.attrs["excluidas_config"]` el conteo de señales excluidas por cada motivo.
        No modifica ni sobrescribe el archivo CSV en disco.
        """
        if df_hist is None or df_hist.empty:
            return cls.df_vacio()

        from advisor.calibracion_probabilidad import formatear_etiqueta_r
        from stop_loss_calculator import calcular_distancia_stop_loss, normalizar_metodo_sl

        mult_r = max(0.5, round(float(objetivo_r) * 2.0) / 2.0)
        etq_obj_buscado = formatear_etiqueta_r(mult_r)
        cfg_sl = dict(sl_cfg) if isinstance(sl_cfg, dict) else {}
        metodo_sl = normalizar_metodo_sl(cfg_sl.get("metodo_sl", "ATR + Piso mínimo"))
        mult_atr_sl = float(cfg_sl.get("mult_atr_sl", 1.50))
        piso_sl_pct = float(cfg_sl.get("piso_sl_pct", 0.20))
        tipo_piso_sl = str(cfg_sl.get("tipo_piso_sl", "%"))
        sl_pct_fijo = float(cfg_sl.get("sl_pct_fijo", 0.50))
        lookback_sl = int(cfg_sl.get("lookback_estructura_sl", 20))
        mult_rango_sl = float(cfg_sl.get("mult_rango_sl", 1.00))
        delta_sl_val = cfg_sl.get("delta_sl_valor", cfg_sl.get("delta_sl_pct", 0.10))
        tipo_delta_sl = str(cfg_sl.get("tipo_delta_sl", "%"))
        delta_sl_pct = float(cfg_sl.get("delta_sl_pct", 0.10))

        out = df_hist.copy().reset_index(drop=True)
        exitos_out: list[str] = []
        mfes_out: list[float] = []
        maes_out: list[float] = []
        # Factores de contexto en la vela de la señal (VWAP, hora, régimen, RVOL, SPY), para el ajuste
        # de Prob. Éxito por factores. Solo se añaden a esta copia; no se graban en el historial.
        from advisor import factores_probabilidad as _fp

        buscador_f = _fp._BuscadorVelas()
        valores_out: list[dict] = []
        excluidas = {"objetivo_r": 0, "metodo_r": 0, "ajustes_avanzados": 0}
        av_actual_por_marco: dict[str, str] = {}

        def _av_actual(marco_row: str) -> str:
            if marco_row not in av_actual_por_marco:
                try:
                    av_actual_por_marco[marco_row] = str(
                        cls.construir_snapshot_config(params_ajustes, marco=marco_row)[1] or ""
                    ).strip()
                except Exception:
                    av_actual_por_marco[marco_row] = ""
            return av_actual_por_marco[marco_row]

        for _, row in out.iterrows():
            if filtrar_por_config_grabada:
                row_obj = str(row.get("objetivo_r", "") or "").strip()
                row_met = str(row.get("metodo_r", "") or "").strip()
                obj_ok = (
                    (row_obj == etq_obj_buscado)
                    if row_obj
                    else (abs(mult_r - 1.0) <= 1e-6)
                )
                met_ok = (
                    (normalizar_metodo_sl(row_met) == metodo_sl)
                    if row_met
                    else (metodo_sl == "ATR + Piso mínimo")
                )
                av_ok = True
                if obj_ok and met_ok:
                    row_av = str(row.get("ajustes_avanzados", "") or "").strip()
                    if ajustes_objetivo is not None and str(ajustes_objetivo).strip():
                        av_ok = bool(row_av) and row_av == str(ajustes_objetivo).strip()
                    elif isinstance(params_ajustes, dict) and params_ajustes:
                        marco_row = str(row.get("marco", "5m") or "5m").strip()
                        av_ok = bool(row_av) and row_av == _av_actual(marco_row)
                if not obj_ok:
                    excluidas["objetivo_r"] += 1
                elif not met_ok:
                    excluidas["metodo_r"] += 1
                elif not av_ok:
                    excluidas["ajustes_avanzados"] += 1
                if not (obj_ok and met_ok and av_ok):
                    exitos_out.append("")
                    mfes_out.append(np.nan)
                    maes_out.append(np.nan)
                    valores_out.append({})
                    continue

            ticker = str(row.get("ticker", "")).strip().upper()
            marco = str(row.get("marco", "5m")).strip()
            direccion = normalizar_direccion_veredicto(row.get("veredicto"))
            p_senal = _a_float(row.get("precio_senal"), np.nan)
            vela_ts_raw = str(row.get("vela_ts", "")).strip()
            atr_s = _a_float(row.get("atr_senal"), np.nan)
            sl_s = _a_float(row.get("sl_senal"), np.nan)

            df_eval = None
            marco_eval = marco
            df_5m_tk = None
            if isinstance(datos_mtf, dict) and isinstance(datos_mtf.get(ticker), dict):
                info_tk = datos_mtf[ticker]
                df_5m_tk = info_tk.get("5m")
                orden_busqueda = (
                    ["5m", marco, "15m", "1h", "4h", "1D", "1W"]
                    if marco in ("5m", "15m", "1h", "4h")
                    else [marco, "1D", "1W", "1h", "5m"]
                )
                for m_cand in orden_busqueda:
                    cand = info_tk.get(m_cand)
                    if isinstance(cand, pd.DataFrame) and not cand.empty:
                        df_eval = cand
                        marco_eval = m_cand
                        break

            post_df = pd.DataFrame()
            pre_df = None
            orb_h, orb_l = None, None
            ts_senal = cls._normalizar_ts_ny_seguro(vela_ts_raw) if vela_ts_raw else None
            if df_eval is not None and ts_senal is not None:
                idx_ny = _normalizar_indice_ny(df_eval, marco_eval)
                if idx_ny is not None:
                    mask_post = _tras_la_senal(idx_ny, ts_senal, marco, marco_eval, ticker)
                    if mask_post.any():
                        post_df = df_eval.loc[mask_post]
                    if (~mask_post).any():
                        pre_df = df_eval.loc[~mask_post]
                # El Stop y el ATR se miden con las velas del marco de la señal, como cuando salió, no con las de 5m.
                df_propio = info_tk.get(marco)
                idx_propio = _normalizar_indice_ny(df_propio, marco) if marco_eval != marco else None
                if idx_propio is not None and (idx_propio <= ts_senal).any():
                    pre_df = df_propio.loc[idx_propio <= ts_senal]
                if isinstance(df_5m_tk, pd.DataFrame) and not df_5m_tk.empty:
                    idx_5m = _normalizar_indice_ny(df_5m_tk, "5m")
                    if idx_5m is not None:
                        try:
                            dia_s = ts_senal.date()
                            hasta_senal = (
                                idx_5m <= ts_senal
                                if marco in ("1D", "1W")
                                else ~_tras_la_senal(idx_5m, ts_senal, marco, "5m", ticker)
                            )
                            orb_df = df_5m_tk[
                                (idx_5m.date == dia_s) & hasta_senal
                            ].between_time("09:30", "09:44")
                            if not orb_df.empty:
                                orb_h = float(orb_df["High"].max())
                                orb_l = float(orb_df["Low"].min())
                        except Exception:
                            pass

            r_unit = np.nan
            if np.isfinite(p_senal) and p_senal > 0.0 and direccion in ("COMPRA", "VENTA"):
                atr_ref = atr_s if (np.isfinite(atr_s) and atr_s > 0.0) else 0.0
                if atr_ref <= 0.0 and pre_df is not None and not pre_df.empty:
                    for col_a in ("ATR", "ATR_14"):
                        if col_a in pre_df.columns:
                            s_a = pd.to_numeric(pre_df[col_a], errors="coerce").dropna()
                            if not s_a.empty and float(s_a.iloc[-1]) > 0.0:
                                atr_ref = float(s_a.iloc[-1])
                                break
                if atr_ref <= 0.0:
                    atr_ref = p_senal * 0.004
                try:
                    d_calc = calcular_distancia_stop_loss(
                        precio=p_senal,
                        atr=atr_ref,
                        veredicto=direccion,
                        df_marco=pre_df,
                        orb_high=orb_h,
                        orb_low=orb_l,
                        metodo_sl=metodo_sl,
                        mult_atr_sl=mult_atr_sl,
                        sl_pct_fijo=sl_pct_fijo,
                        lookback_estructura_sl=lookback_sl,
                        mult_rango_sl=mult_rango_sl,
                        **pares.sin_montos_fijos({
                            "piso_sl_pct": piso_sl_pct, "tipo_piso_sl": tipo_piso_sl,
                            "delta_sl_valor": delta_sl_val, "tipo_delta_sl": tipo_delta_sl, "delta_sl_pct": delta_sl_pct,
                        }, ticker),
                    )
                    if np.isfinite(d_calc) and float(d_calc) > 1e-12:
                        r_unit = float(d_calc)
                except Exception:
                    pass
                if not np.isfinite(r_unit) and np.isfinite(sl_s) and sl_s > 0.0:
                    d_sl = (p_senal - sl_s) if direccion == "COMPRA" else (sl_s - p_senal)
                    if d_sl > 1e-12:
                        r_unit = float(d_sl)
                if not np.isfinite(r_unit):
                    r_unit = max(p_senal * 0.002, mult_atr_sl * atr_ref)

            exito_val = ""
            mfe_val = np.nan
            mae_val = np.nan
            if not post_df.empty and np.isfinite(r_unit) and r_unit > 1e-9:
                res_k = cls.evaluar_resultado_1r_en_velas(
                    direccion=direccion,
                    precio_senal=p_senal,
                    r_unit=r_unit,
                    post_df=post_df,
                    objetivo_r=mult_r,
                )
                if res_k["resuelta"] and res_k["exito_1r"] in (0, 1):
                    exito_val = str(res_k["exito_1r"])
                mfe_val = res_k["mfe_r"]
                mae_val = res_k["mae_r"]
            else:
                # Señal antigua fuera de ventana descargada: respaldo seguro para +1R o fallo previo en -1R
                ex_prev = str(row.get("exito_1r", "") or "").strip()
                mfe_prev = _a_float(row.get("mfe_r_final"), np.nan)
                mae_prev = _a_float(row.get("mae_r_final"), np.nan)
                if abs(mult_r - 1.0) <= 1e-6 and ex_prev in ("0", "1"):
                    exito_val = ex_prev
                elif ex_prev == "0" and mult_r >= 1.0:
                    exito_val = "0"
                mfe_val = mfe_prev
                mae_val = mae_prev

            exitos_out.append(exito_val)
            try:
                valores_out.append(
                    _fp.valores_factores(datos_mtf, ticker, marco, ts_senal, buscador=buscador_f)
                    if ts_senal is not None
                    else {}
                )
            except Exception:
                valores_out.append({})
            mfes_out.append(round(mfe_val, 2) if np.isfinite(mfe_val) else np.nan)
            maes_out.append(round(mae_val, 2) if np.isfinite(mae_val) else np.nan)

        out["exito_1r"] = exitos_out
        out["mfe_r_final"] = mfes_out
        out["mae_r_final"] = maes_out
        for col_f in _fp.COLUMNAS_VALORES:
            out[col_f] = [v.get(col_f, np.nan) for v in valores_out]
        out.attrs["excluidas_config"] = dict(excluidas)
        return out
