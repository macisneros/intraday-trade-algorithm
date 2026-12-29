from datetime import datetime
import time

import numpy as np
import pandas as pd
import yfinance as yf

from nucleo import coinbase, contado, pares
from sync_scheduler import asegurar_hora_ny, filtrar_velas_cerradas_intradia

# Días de cada periodo de Yahoo, para pedir lo mismo a Coinbase (las criptos cotizan todos los días).
_DIAS_PERIODO = {"5d": 5, "1mo": 31, "60d": 60}

_MARKET_DATA_REV = 2
# Si Yahoo no devuelve nada: pausa antes de repetir el lote y tope de la descarga uno a uno.
_PAUSA_REINTENTO_S = 2.0
_MAX_SEG_UNO_A_UNO = 15.0


class YFinanceMultiTimeframeHandler:
    """Descarga velas de 5m, 1d y 1wk desde yfinance y construye 15m, 1h, 4h, 1D y 1W."""

    MARCOS_INTRADIA = ("5m", "15m", "1h", "4h")

    def __init__(
        self,
        tickers: list[str] | None = None,
        period: str = "5d",
        incluir_extendido: bool = False,
        solo_velas_cerradas: bool = False,
    ):
        self.tickers = tickers or []
        self.period = period
        self.incluir_extendido = bool(incluir_extendido)
        self.solo_velas_cerradas = bool(solo_velas_cerradas)

    def obtener_datos_mtf(
        self,
        incluir_extendido: bool | None = None,
        solo_velas_cerradas: bool | None = None,
    ) -> dict[str, dict[str, pd.DataFrame]]:
        ext = (
            self.incluir_extendido
            if incluir_extendido is None
            else bool(incluir_extendido)
        )
        cerradas = (
            self.solo_velas_cerradas
            if solo_velas_cerradas is None
            else bool(solo_velas_cerradas)
        )
        return self.descargar_watchlist_mtf(
            self.tickers,
            periodo=self.period,
            incluir_extendido=ext,
            solo_velas_cerradas=cerradas,
        )

    @classmethod
    def recortar_sesion_regular(
        cls,
        datos_mtf: dict[str, dict[str, pd.DataFrame]],
        incluir_extendido: bool = False,
    ) -> dict[str, dict[str, pd.DataFrame]]:
        """Garantiza que al desactivar horario extendido solo queden velas de 09:30 a 15:59 NY."""
        if bool(incluir_extendido) or not isinstance(datos_mtf, dict):
            return datos_mtf

        limpio: dict[str, dict[str, pd.DataFrame]] = {}
        for ticker, marcos in datos_mtf.items():
            if not isinstance(marcos, dict) or pares.clase(ticker):
                limpio[ticker] = marcos
                continue
            nuevos_marcos: dict[str, pd.DataFrame] = {}
            for tf, df in marcos.items():
                if (
                    tf in cls.MARCOS_INTRADIA
                    and isinstance(df, pd.DataFrame)
                    and not df.empty
                    and isinstance(df.index, pd.DatetimeIndex)
                ):
                    d = df.copy()
                    if d.index.tz is None:
                        d.index = d.index.tz_localize("UTC").tz_convert(
                            "America/New_York"
                        )
                    else:
                        d.index = d.index.tz_convert("America/New_York")
                    n_antes = len(d)
                    d = d.between_time("09:30", "15:59").copy()
                    if not d.empty and (len(d) != n_antes or "VWAP" not in d.columns or "SuperTrend" not in d.columns):
                        d["Fecha"] = d.index.date
                        ventana_rvol = 78 if tf == "5m" else 20
                        reiniciar_vwap = tf in ("5m", "15m", "1h")
                        d = cls._calcular_indicadores(
                            d,
                            ventana_rvol=ventana_rvol,
                            reiniciar_vwap_diario=reiniciar_vwap,
                        )
                    nuevos_marcos[tf] = d
                else:
                    nuevos_marcos[tf] = df
            limpio[ticker] = nuevos_marcos
        return limpio

    @staticmethod
    def _normalizar_tickers_req(
        watchlist: list[str],
        incluir_spy: bool = True,
    ) -> list[str]:
        base = [str(t).strip().upper() for t in (watchlist or []) if str(t).strip()]
        if incluir_spy:
            base.append("SPY")
        return list(dict.fromkeys(base))

    @classmethod
    def _descargar_lote_yf(
        cls,
        tickers_req: list[str],
        periodo: str,
        intervalo: str,
        usar_prepost: bool = False,
        usar_threads: bool = True,
    ) -> pd.DataFrame:
        if not tickers_req:
            return pd.DataFrame()
        kwargs = {
            "period": periodo,
            "interval": intervalo,
            "group_by": "ticker",
            "auto_adjust": True,
            "progress": False,
        }
        if intervalo in ("5m", "15m", "1h"):
            kwargs["prepost"] = bool(usar_prepost)

        if len(tickers_req) == 1:
            return cls._descargar_yf(tickers_req, kwargs)
        if usar_threads:
            for intento in range(2):
                if intento:
                    time.sleep(_PAUSA_REINTENTO_S)
                raw = cls._descargar_yf(tickers_req, kwargs)
                if not raw.empty:
                    return raw
        # Uno a uno y con un tope de tiempo: si Yahoo no responde, cada activo tarda unos 10 s en fallar.
        fin = time.monotonic() + _MAX_SEG_UNO_A_UNO
        partes = []
        for ticker in tickers_req:
            if time.monotonic() >= fin:
                break
            raw = cls._descargar_yf([ticker], kwargs)
            if not raw.empty:
                partes.append(raw if isinstance(raw.columns, pd.MultiIndex) else pd.concat({ticker: raw}, axis=1))
        return pd.concat(partes, axis=1, sort=True) if partes else pd.DataFrame()

    @staticmethod
    def _descargar_yf(tickers: list[str], kwargs: dict) -> pd.DataFrame:
        try:
            en_yahoo = {pares.yahoo(t): t for t in tickers}
            raw = yf.download(**{**kwargs, "tickers": list(en_yahoo)}, threads=len(tickers) > 1)
            if isinstance(raw, pd.DataFrame) and not raw.dropna(how="all").empty:
                return raw.rename(columns={y: t for y, t in en_yahoo.items() if y != t})
        except Exception:
            pass
        return pd.DataFrame()

    def descargar_intradia_mtf(
        self,
        watchlist: list[str],
        periodo: str = "5d",
        incluir_extendido: bool = False,
        solo_velas_cerradas: bool = False,
        ahora_ny: datetime | pd.Timestamp | None = None,
        usar_threads: bool = True,
        incluir_spy: bool = True,
        cache_raw: dict | None = None,
    ) -> dict[str, dict[str, pd.DataFrame]]:
        """Descarga solo velas 5m y construye 5m, 15m, 1h y 4h con indicadores.

        `cache_raw` (opcional): diccionario donde guardar/reutilizar la descarga en bruto, una por horario
        (regular y extendido). Así, volver a un horario ya descargado (o cambiar «solo velas cerradas») no
        descarga otra vez. Quien lo pasa decide cuánto vale (p. ej. un dict nuevo por cada bloque de
        sincronización). Cada horario usa su propia descarga: el resultado es idéntico al de sin caché.
        """
        tickers_req = self._normalizar_tickers_req(watchlist, incluir_spy=incluir_spy)
        if not tickers_req:
            return {}

        datos_intradia: dict[str, dict[str, pd.DataFrame]] = {}
        periodo_norm = str(periodo or "5d").strip().lower()
        recortar_10d = periodo_norm == "10d"
        if recortar_10d:
            periodo_yf = "1mo"
        elif periodo_norm in ("5d", "1mo", "60d"):
            periodo_yf = periodo_norm
        else:
            periodo_yf = "5d"
        usar_prepost = bool(incluir_extendido)

        previa = cache_raw.get(usar_prepost) if isinstance(cache_raw, dict) else None
        if (
            isinstance(previa, dict)
            and previa.get("periodo") == periodo_yf
            and tuple(previa.get("tickers") or ()) == tuple(tickers_req)
            and isinstance(previa.get("raw"), pd.DataFrame)
            and not previa["raw"].empty
        ):
            raw_5m = previa["raw"]
        else:
            raw_5m = self._descargar_lote_yf(
                tickers_req=tickers_req,
                periodo=periodo_yf,
                intervalo="5m",
                usar_prepost=usar_prepost,
                usar_threads=usar_threads,
            )
            if isinstance(cache_raw, dict) and isinstance(raw_5m, pd.DataFrame) and not raw_5m.empty:
                cache_raw[usar_prepost] = {"periodo": periodo_yf, "tickers": tuple(tickers_req), "raw": raw_5m}

        min_velas = 15 if usar_prepost else 25
        for ticker in tickers_req:
            # Las criptos y las divisas se mueven todo el día: sus velas no se recortan a la sesión de la bolsa.
            clase = pares.clase(ticker)
            # 🪙 Las criptos, de Coinbase (sin los huecos de Yahoo); si no está o no responde, de Yahoo.
            de_coinbase = coinbase.velas_5m(ticker, _DIAS_PERIODO.get(periodo_yf, 5)) if clase == pares.CRIPTO else None
            df_5m = self._preparar_intradia(
                de_coinbase
                if de_coinbase is not None and not de_coinbase.empty
                else self._obtener_df_con_respaldo(
                    raw_5m,
                    ticker,
                    len(tickers_req) == 1,
                    periodo_yf,
                    "5m",
                    usar_prepost,
                ),
                usar_prepost=usar_prepost,
                recortar=not clase,
            )
            df_5m = pares.con_volumen(df_5m, clase)
            hasta = pares.hora_de_datos(df_5m, asegurar_hora_ny(ahora_ny), clase) if clase else ahora_ny
            if recortar_10d and not df_5m.empty:
                fechas_unicas = sorted(pd.Index(df_5m.index.date).unique())
                ultimas_10 = set(fechas_unicas[-10:])
                df_5m = df_5m[pd.Index(df_5m.index.date).isin(ultimas_10)].copy()

            if solo_velas_cerradas and not df_5m.empty:
                df_5m, _ = filtrar_velas_cerradas_intradia(
                    df_5m,
                    marco="5m",
                    ahora_ny=hasta,
                    incluir_extendido=usar_prepost,
                )

            if df_5m.empty or len(df_5m) < min_velas:
                continue

            df_15m, df_1h, df_4h = self.velas_mayores(df_5m, clase)

            if solo_velas_cerradas:
                # La vela de 15m/1h/4h en curso se arma con las 5m ya cerradas y cambia hasta cerrar:
                # se evalúa solo la última vela cerrada del marco (como el Replay), así el veredicto y
                # los avisos no cambian a mitad de vela.
                df_15m, _ = filtrar_velas_cerradas_intradia(
                    df_15m, marco="15m", ahora_ny=hasta, incluir_extendido=usar_prepost, clase=clase
                )
                df_1h, _ = filtrar_velas_cerradas_intradia(
                    df_1h, marco="1h", ahora_ny=hasta, incluir_extendido=usar_prepost, clase=clase
                )
                df_4h, _ = filtrar_velas_cerradas_intradia(
                    df_4h, marco="4h", ahora_ny=hasta, incluir_extendido=usar_prepost, clase=clase
                )

            if not usar_prepost and not clase:
                df_5m = df_5m.between_time("09:30", "15:59").copy()
                df_15m = df_15m.between_time("09:30", "15:59").copy()
                df_1h = df_1h.between_time("09:30", "15:59").copy()
                df_4h = df_4h.between_time("09:30", "15:59").copy()

            marcos_ticker: dict[str, pd.DataFrame] = {}
            if not df_5m.empty:
                marcos_ticker["5m"] = self._calcular_indicadores(
                    df_5m, ventana_rvol=78, reiniciar_vwap_diario=True, clase=pares.clase(ticker)
                )
            if not df_15m.empty:
                marcos_ticker["15m"] = self._calcular_indicadores(
                    df_15m, ventana_rvol=20, reiniciar_vwap_diario=True, clase=pares.clase(ticker)
                )
            if not df_1h.empty:
                marcos_ticker["1h"] = self._calcular_indicadores(
                    df_1h, ventana_rvol=20, reiniciar_vwap_diario=True, clase=pares.clase(ticker)
                )
            if not df_4h.empty:
                marcos_ticker["4h"] = self._calcular_indicadores(
                    df_4h, ventana_rvol=20, reiniciar_vwap_diario=False, clase=pares.clase(ticker)
                )

            if marcos_ticker:
                datos_intradia[ticker] = marcos_ticker

        return datos_intradia

    @staticmethod
    def con_diarias(ticker: str, df: pd.DataFrame, periodo: str) -> pd.DataFrame:
        """Sus velas diarias o, si es un futuro del que Yahoo casi no da (el cacao), las armadas con las de 1h."""
        clase = pares.clase(ticker)
        if not pares.es_futuro(clase) or len(df) >= 10:
            return df
        try:
            h = contado.ajustar(ticker, yf.Ticker(pares.yahoo(ticker)).history(period=periodo, interval="1h", auto_adjust=True, actions=False, timeout=8))
            armadas = pares.diarias(h[["Open", "High", "Low", "Close", "Volume"]].astype(float).dropna(), clase)
        except Exception:
            return df
        return armadas if len(armadas) > len(df) else df

    def descargar_diario_semanal(
        self,
        watchlist: list[str],
        usar_threads: bool = True,
        incluir_spy: bool = True,
    ) -> dict[str, dict[str, pd.DataFrame]]:
        """Descarga solo velas 1D (2y) y 1W (5y) con indicadores para caché separado."""
        tickers_req = self._normalizar_tickers_req(watchlist, incluir_spy=incluir_spy)
        if not tickers_req:
            return {}

        raw_1d = self._descargar_lote_yf(
            tickers_req=tickers_req,
            periodo="2y",
            intervalo="1d",
            usar_prepost=False,
            usar_threads=usar_threads,
        )
        raw_1wk = self._descargar_lote_yf(
            tickers_req=tickers_req,
            periodo="5y",
            intervalo="1wk",
            usar_prepost=False,
            usar_threads=usar_threads,
        )

        datos_diario: dict[str, dict[str, pd.DataFrame]] = {}
        for ticker in tickers_req:
            df_1d_raw = self._preparar_diario_o_semanal(
                self._obtener_df_con_respaldo(
                    raw_1d,
                    ticker,
                    len(tickers_req) == 1,
                    "2y",
                    "1d",
                    False,
                ),
                es_semanal=False,
            )

            df_1wk_raw = self._preparar_diario_o_semanal(
                self._obtener_df_con_respaldo(
                    raw_1wk,
                    ticker,
                    len(tickers_req) == 1,
                    "5y",
                    "1wk",
                    False,
                ),
                es_semanal=True,
            )

            # 🪙 Las criptos, de Coinbase (las semanales, armadas con sus diarias); si no está o no responde, de Yahoo.
            dias_cb = coinbase.velas_dia(ticker, 5 * 366) if pares.clase(ticker) == pares.CRIPTO else None
            if dias_cb is not None and len(dias_cb) >= 30:
                df_1d_raw = self._preparar_diario_o_semanal(dias_cb[dias_cb.index >= dias_cb.index[-1] - pd.Timedelta(days=730)])
                df_1wk_raw = self._preparar_diario_o_semanal(coinbase.semanales(dias_cb), es_semanal=True)
            propias = len(df_1d_raw)
            df_1d_raw = self.con_diarias(ticker, df_1d_raw, "2y")
            if len(df_1d_raw) > propias:
                # Si no da las diarias, tampoco las semanales: se arman con estas, con la fecha del lunes como las suyas.
                df_1wk_raw = self._remuestrear_semanal_desde_diario(df_1d_raw)
                df_1wk_raw.index = df_1wk_raw.index - pd.DateOffset(days=4)
            df_1d_raw = pares.con_volumen(df_1d_raw, pares.clase(ticker))
            df_1wk_raw = pares.con_volumen(df_1wk_raw, pares.clase(ticker))
            if df_1wk_raw.empty and not df_1d_raw.empty:
                df_1wk_raw = self._remuestrear_semanal_desde_diario(df_1d_raw)

            marcos_ticker: dict[str, pd.DataFrame] = {}
            if not df_1d_raw.empty:
                marcos_ticker["1D"] = self._calcular_indicadores(
                    df_1d_raw, ventana_rvol=20, reiniciar_vwap_diario=False, clase=pares.clase(ticker)
                )
            if not df_1wk_raw.empty:
                marcos_ticker["1W"] = self._calcular_indicadores(
                    df_1wk_raw, ventana_rvol=12, reiniciar_vwap_diario=False, clase=pares.clase(ticker)
                )

            if marcos_ticker:
                datos_diario[ticker] = marcos_ticker

        return datos_diario

    def descargar_watchlist_mtf(
        self,
        watchlist: list[str],
        periodo: str = "5d",
        incluir_extendido: bool = False,
        solo_velas_cerradas: bool = False,
        ahora_ny: datetime | pd.Timestamp | None = None,
        usar_threads: bool = True,
    ) -> dict[str, dict[str, pd.DataFrame]]:
        tickers_req = self._normalizar_tickers_req(watchlist, incluir_spy=True)
        datos_intradia = self.descargar_intradia_mtf(
            tickers_req,
            periodo=periodo,
            incluir_extendido=incluir_extendido,
            solo_velas_cerradas=solo_velas_cerradas,
            ahora_ny=ahora_ny,
            usar_threads=usar_threads,
            incluir_spy=False,
        )
        datos_diario = self.descargar_diario_semanal(
            tickers_req,
            usar_threads=usar_threads,
            incluir_spy=False,
        )

        datos_mtf: dict[str, dict[str, pd.DataFrame]] = {}
        for ticker in tickers_req:
            combinado: dict[str, pd.DataFrame] = {}
            combinado.update(datos_intradia.get(ticker, {}))
            combinado.update(datos_diario.get(ticker, {}))
            if combinado:
                datos_mtf[ticker] = combinado
        return datos_mtf

    @classmethod
    def _obtener_df_con_respaldo(
        cls,
        raw: pd.DataFrame,
        ticker: str,
        unico: bool,
        periodo: str,
        intervalo: str,
        usar_prepost: bool,
    ) -> pd.DataFrame:
        df = cls._extraer_df_ticker(raw, ticker, unico)
        # Con varios activos, `_descargar_lote_yf` ya los pidió uno a uno.
        if df.empty and unico:
            try:
                kwargs = {
                    "period": periodo,
                    "interval": intervalo,
                    "auto_adjust": True,
                }
                if intervalo in ("5m", "15m", "1h"):
                    kwargs["prepost"] = bool(usar_prepost)
                df = yf.Ticker(pares.yahoo(ticker)).history(**kwargs)
            except Exception:
                df = pd.DataFrame()
        if df is None:
            return pd.DataFrame()
        # 📐 Los índices, al precio de contado y, en sesión, con las velas del índice sin retraso.
        df = contado.ajustar(ticker, df)
        return contado.mezclar(ticker, df, periodo) if intervalo == "5m" else df

    @staticmethod
    def _extraer_df_ticker(
        raw: pd.DataFrame, ticker: str, unico: bool
    ) -> pd.DataFrame:
        if raw is None or raw.empty:
            return pd.DataFrame()
        if not isinstance(raw.columns, pd.MultiIndex):
            return raw.copy() if unico else pd.DataFrame()

        lvl0 = raw.columns.get_level_values(0)
        lvl1 = raw.columns.get_level_values(1)

        if ticker in lvl0:
            return raw[ticker].copy()
        if ticker in lvl1:
            return raw.xs(ticker, axis=1, level=1).copy()
        return pd.DataFrame()

    @staticmethod
    def _preparar_intradia(
        df: pd.DataFrame, usar_prepost: bool = False, recortar: bool = True
    ) -> pd.DataFrame:
        cols_req = ["Open", "High", "Low", "Close", "Volume"]
        if df is None or df.empty or not all(c in df.columns for c in cols_req):
            return pd.DataFrame()
        out = df[cols_req].dropna().copy()
        if out.empty:
            return pd.DataFrame()
        idx = pd.to_datetime(out.index)
        if idx.tz is None:
            out.index = idx.tz_localize("UTC").tz_convert("America/New_York")
        else:
            out.index = idx.tz_convert("America/New_York")

        out = out[~out.index.duplicated(keep="last")].sort_index()

        if not recortar:
            return out
        if bool(usar_prepost):
            out = out.between_time("04:00", "20:00").copy()
        else:
            out = out.between_time("09:30", "15:59").copy()
        return out

    @staticmethod
    def _preparar_diario_o_semanal(
        df: pd.DataFrame, es_semanal: bool = False
    ) -> pd.DataFrame:
        cols_req = ["Open", "High", "Low", "Close", "Volume"]
        if df is None or df.empty or not all(c in df.columns for c in cols_req):
            return pd.DataFrame()
        out = df[cols_req].dropna(subset=["Open", "High", "Low", "Close"]).copy()
        if out.empty:
            return pd.DataFrame()
        out["Volume"] = out["Volume"].fillna(0.0)
        idx = pd.to_datetime(out.index)
        if idx.tz is None:
            out.index = idx.tz_localize("America/New_York")
        else:
            out.index = idx.tz_convert("America/New_York")
        out = out[~out.index.duplicated(keep="last")].sort_index()
        return out

    @classmethod
    def velas_mayores(cls, df_5m: pd.DataFrame, clase: str = "") -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """Las de 15m, 1h y 4h armadas con las de 5m; las de criptos y divisas, a las horas en punto (`pares.remuestrear`)."""
        if clase:
            return tuple(pares.remuestrear(df_5m, m, clase) for m in (15, 60, 240))
        df_1h = cls._remuestrear_intradia(df_5m, "60min")
        return cls._remuestrear_intradia(df_5m, "15min"), df_1h, cls._remuestrear_4h(df_1h)

    @staticmethod
    def _remuestrear_intradia(df: pd.DataFrame, regla: str) -> pd.DataFrame:
        if df.empty:
            return pd.DataFrame()
        agg = {
            "Open": "first",
            "High": "max",
            "Low": "min",
            "Close": "last",
            "Volume": "sum",
        }
        res = df.resample(regla, origin="start_day", offset="30min").agg(agg)
        return res.dropna(subset=["Open", "High", "Low", "Close"])

    @staticmethod
    def _remuestrear_4h(df_1h: pd.DataFrame) -> pd.DataFrame:
        if df_1h is None or df_1h.empty:
            return pd.DataFrame()
        agg = {
            "Open": "first",
            "High": "max",
            "Low": "min",
            "Close": "last",
            "Volume": "sum",
        }
        # Alinea bloques de 4h con la apertura regular de NY (09:30 y 13:30). Se agrupa con la hora de reloj de NY:
        # con la zona puesta, pandas cuenta bloques de 4h exactas desde el primer día y, tras un cambio de hora,
        # quedaban en 08:30 y 12:30 (la primera se perdía al recortar a la sesión regular).
        zona = df_1h.index.tz
        reloj = df_1h.tz_localize(None) if zona is not None else df_1h
        res = reloj.resample("4h", origin="start_day", offset="9h30min").agg(agg)
        res = res.dropna(subset=["Open", "High", "Low", "Close"])
        return res.tz_localize(zona) if zona is not None else res

    @staticmethod
    def _remuestrear_semanal_desde_diario(df_1d: pd.DataFrame) -> pd.DataFrame:
        if df_1d is None or df_1d.empty:
            return pd.DataFrame()
        agg = {
            "Open": "first",
            "High": "max",
            "Low": "min",
            "Close": "last",
            "Volume": "sum",
        }
        res = df_1d.resample("W-FRI").agg(agg)
        return res.dropna(subset=["Open", "High", "Low", "Close"])

    @staticmethod
    def aplicar_indicadores_sin_saltos(df: pd.DataFrame) -> pd.DataFrame:
        """Recalcula los indicadores diferenciales intradía (`5m`/`15m`/`1h`) descontando saltos entre sesiones.

        Afecta únicamente a `ATR_14`/`ATR`/`Ext_VWAP_ATR`, `RSI_14`/`RSI`, `Squeeze_On`, `Plus_DI`/`Minus_DI`/
        `ADX_14`/`ADX`, `CHOP_14`, `ER_10` y `SuperTrend`/`SuperTrend_Dir`/`ST_Dir`.
        No modifica `EMA_9`, `EMA_21`, `VWAP`, `BB_PctB`, `4h`/`1D`/`1W` ni criptos 24/7; si no hay saltos
        entre sesiones (`gap == 0`), el resultado es idéntico al estándar.
        """
        if (
            df is None
            or not isinstance(df, pd.DataFrame)
            or len(df) < 2
            or not isinstance(df.index, pd.DatetimeIndex)
            or df.attrs.get("_sin_saltos")
            or df.attrs.get("clase") == pares.CRIPTO
            or not {"Open", "High", "Low", "Close"}.issubset(df.columns)
        ):
            return df

        diffs = pd.Series(df.index[1:] - df.index[:-1])
        paso_med = diffs.median()
        if pd.isna(paso_med) or paso_med <= pd.Timedelta(0) or paso_med > pd.Timedelta(minutes=60):
            return df

        umbral_pausa = max(pd.Timedelta(minutes=55), 2 * paso_med)
        pausa = np.r_[False, (diffs >= umbral_pausa).to_numpy()]
        if not pausa.any():
            return df

        d = df.copy()
        o_arr = d["Open"].to_numpy(dtype=float)
        c_arr = d["Close"].to_numpy(dtype=float)
        prev_c_arr = np.r_[np.nan, c_arr[:-1]]
        gaps = np.where(pausa, o_arr - prev_c_arr, 0.0)
        gaps = np.nan_to_num(gaps, nan=0.0)
        if not np.any(np.abs(gaps) > 1e-12):
            d.attrs["_sin_saltos"] = True
            return d

        gap_acum = pd.Series(np.cumsum(gaps), index=d.index)
        h_c = d["High"].astype(float) - gap_acum
        l_c = d["Low"].astype(float) - gap_acum
        c_c = d["Close"].astype(float) - gap_acum

        prev_c_c = c_c.shift(1)
        tr = pd.concat(
            [h_c - l_c, (h_c - prev_c_c).abs(), (l_c - prev_c_c).abs()],
            axis=1,
        ).max(axis=1)
        atr_serie = (
            tr.ewm(alpha=1 / 14, min_periods=1, adjust=False)
            .mean()
            .bfill()
            .ffill()
        )
        d["ATR_14"] = atr_serie
        d["ATR"] = atr_serie
        atr_safe = atr_serie.replace(0, np.nan)
        if "VWAP" in d.columns:
            d["Ext_VWAP_ATR"] = (
                (d["Close"].astype(float) - d["VWAP"].astype(float)) / atr_safe
            ).fillna(0.0)

        delta = c_c.diff()
        gain = delta.clip(lower=0.0).ewm(alpha=1 / 14, adjust=False).mean()
        loss = (-delta.clip(upper=0.0)).ewm(alpha=1 / 14, adjust=False).mean()
        rs = gain / loss.replace(0.0, np.nan)
        rsi_vals = np.where(
            (loss == 0.0) & (gain > 0.0),
            100.0,
            np.where(
                (loss == 0.0) & (gain == 0.0),
                50.0,
                100.0 - (100.0 / (1.0 + rs)),
            ),
        )
        rsi_s = pd.Series(rsi_vals, index=d.index).fillna(50.0)
        d["RSI_14"] = rsi_s
        if "RSI" in d.columns:
            d["RSI"] = rsi_s

        close_real = d["Close"].astype(float)
        sma20 = close_real.rolling(20, min_periods=5).mean()
        std20 = close_real.rolling(20, min_periods=5).std().replace(0, np.nan)
        bb_upper = sma20 + 2 * std20
        bb_lower = sma20 - 2 * std20
        kc_mid = close_real.ewm(span=20, adjust=False).mean()
        d["Squeeze_On"] = (bb_lower > (kc_mid - 1.5 * atr_serie)) & (
            bb_upper < (kc_mid + 1.5 * atr_serie)
        )

        up_move = h_c.diff()
        down_move = -l_c.diff()
        plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
        minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
        d["Plus_DI"] = (
            100.0
            * pd.Series(plus_dm, index=d.index)
            .ewm(alpha=1 / 14, adjust=False)
            .mean()
            / atr_safe
        ).fillna(0.0)
        d["Minus_DI"] = (
            100.0
            * pd.Series(minus_dm, index=d.index)
            .ewm(alpha=1 / 14, adjust=False)
            .mean()
            / atr_safe
        ).fillna(0.0)
        dx = (
            100.0
            * (d["Plus_DI"] - d["Minus_DI"]).abs()
            / (d["Plus_DI"] + d["Minus_DI"]).replace(0, np.nan)
        ).fillna(0.0)
        adx_s = dx.ewm(alpha=1 / 14, adjust=False).mean().fillna(20.0)
        d["ADX_14"] = adx_s
        if "ADX" in d.columns:
            d["ADX"] = adx_s

        tr_sum14 = tr.rolling(14, min_periods=5).sum()
        rango_14 = (
            h_c.rolling(14, min_periods=5).max() - l_c.rolling(14, min_periods=5).min()
        ).replace(0, np.nan)
        ratio_chop = (tr_sum14 / rango_14).replace([np.inf, -np.inf], np.nan)
        ratio_chop = ratio_chop.where(ratio_chop > 0, np.nan)
        d["CHOP_14"] = (
            (100.0 * np.log10(ratio_chop) / np.log10(14.0))
            .clip(lower=0.0, upper=100.0)
            .fillna(50.0)
        )

        cambio_neto_10 = (c_c - c_c.shift(10)).abs()
        vol_10 = c_c.diff().abs().rolling(10, min_periods=5).sum().replace(0, np.nan)
        d["ER_10"] = (cambio_neto_10 / vol_10).clip(lower=0.0, upper=1.0).fillna(0.5)

        hl2 = (d["High"].astype(float) + d["Low"].astype(float)) / 2.0
        atr10 = tr.ewm(alpha=1 / 10, adjust=False).mean().bfill()
        ub_vals = (hl2 + 3.0 * atr10).to_numpy(copy=True)
        lb_vals = (hl2 - 3.0 * atr10).to_numpy(copy=True)
        st = np.zeros(len(d))
        st_dir = np.ones(len(d), dtype=int)
        st[0] = lb_vals[0]
        for i in range(1, len(d)):
            if lb_vals[i] < lb_vals[i - 1] and c_arr[i - 1] >= lb_vals[i - 1]:
                lb_vals[i] = lb_vals[i - 1]
            if ub_vals[i] > ub_vals[i - 1] and c_arr[i - 1] <= ub_vals[i - 1]:
                ub_vals[i] = ub_vals[i - 1]
            if st_dir[i - 1] == 1:
                st_dir[i] = -1 if c_arr[i] < lb_vals[i] else 1
            else:
                st_dir[i] = 1 if c_arr[i] > ub_vals[i] else -1
            st[i] = lb_vals[i] if st_dir[i] == 1 else ub_vals[i]

        d["SuperTrend"] = st
        d["SuperTrend_Dir"] = st_dir
        if "ST_Dir" in d.columns:
            d["ST_Dir"] = st_dir
        d.attrs["_sin_saltos"] = True
        return d

    @staticmethod
    def _calcular_indicadores(
        df: pd.DataFrame,
        ventana_rvol: int = 20,
        reiniciar_vwap_diario: bool = True,
        clase: str = "",
        ignorar_saltos: bool = False,
    ) -> pd.DataFrame:
        d = df.copy()
        d["Fecha"] = d.index.date
        # 🧮 Criptos y divisas: su VWAP y su volumen relativo, a su manera (`pares.confluencia`); las acciones, como siempre.
        cfg = pares.confluencia(clase)
        dias_propios = (
            pd.Series(pares.dias_de(d.index, clase), index=d.index) if clase and isinstance(d.index, pd.DatetimeIndex) else None
        )
        dia_vwap = dias_propios if cfg["vwap_dia_propio"] and dias_propios is not None else d["Fecha"]
        if cfg["sesion_dia_propio"] and dias_propios is not None:
            # Desde cuándo cuenta «lo que se movió en la sesión» (`_retorno_sesion_hoy`).
            d["Dia_Propio"] = dias_propios
        if clase:
            d.attrs["clase"] = clase  # Para recalcular igual al añadir velas (👻 vela fantasma).

        tp = (d["High"] + d["Low"] + d["Close"]) / 3.0
        pv = tp * d["Volume"]
        pv2 = (tp ** 2) * d["Volume"]
        if reiniciar_vwap_diario:
            cum_pv = pv.groupby(dia_vwap).cumsum()
            cum_pv2 = pv2.groupby(dia_vwap).cumsum()
            cum_vol = d["Volume"].groupby(dia_vwap).cumsum().replace(0, np.nan)
            d["VWAP"] = (cum_pv / cum_vol).fillna(d["Close"])
            var_vwap = ((cum_pv2 / cum_vol) - (d["VWAP"] ** 2)).clip(lower=0.0)
            d["VWAP_Std"] = np.sqrt(var_vwap).fillna(0.0)
        else:
            vol_roll = (
                d["Volume"].rolling(20, min_periods=1).sum().replace(0, np.nan)
            )
            pv_roll = pv.rolling(20, min_periods=1).sum()
            pv2_roll = pv2.rolling(20, min_periods=1).sum()
            d["VWAP"] = (pv_roll / vol_roll).fillna(d["Close"])
            var_vwap = ((pv2_roll / vol_roll) - (d["VWAP"] ** 2)).clip(lower=0.0)
            d["VWAP_Std"] = np.sqrt(var_vwap).fillna(0.0)

        d["VWAP_Upper_2"] = d["VWAP"] + 2.0 * d["VWAP_Std"]
        d["VWAP_Lower_2"] = d["VWAP"] - 2.0 * d["VWAP_Std"]

        d["EMA_9"] = d["Close"].ewm(span=9, adjust=False).mean()
        d["EMA_21"] = d["Close"].ewm(span=21, adjust=False).mean()

        prev_close = d["Close"].shift(1)
        tr = pd.concat(
            [
                d["High"] - d["Low"],
                (d["High"] - prev_close).abs(),
                (d["Low"] - prev_close).abs(),
            ],
            axis=1,
        ).max(axis=1)
        atr_serie = (
            tr.ewm(alpha=1 / 14, min_periods=1, adjust=False)
            .mean()
            .bfill()
            .ffill()
        )
        d["ATR_14"] = atr_serie
        d["ATR"] = atr_serie
        atr_ext_safe = atr_serie.replace(0, np.nan)
        d["Ext_VWAP_ATR"] = ((d["Close"] - d["VWAP"]) / atr_ext_safe).fillna(0.0)
        vwap_std_safe = d["VWAP_Std"].replace(0, np.nan)
        d["Ext_VWAP_Sigma"] = ((d["Close"] - d["VWAP"]) / vwap_std_safe).fillna(0.0)

        delta = d["Close"].diff()
        gain = delta.clip(lower=0.0).ewm(alpha=1 / 14, adjust=False).mean()
        loss = (-delta.clip(upper=0.0)).ewm(alpha=1 / 14, adjust=False).mean()
        rs = gain / loss.replace(0.0, np.nan)
        rsi_vals = np.where(
            (loss == 0.0) & (gain > 0.0),
            100.0,
            np.where(
                (loss == 0.0) & (gain == 0.0),
                50.0,
                100.0 - (100.0 / (1.0 + rs)),
            ),
        )
        d["RSI_14"] = pd.Series(rsi_vals, index=d.index).fillna(50.0)

        sma20 = d["Close"].rolling(20, min_periods=5).mean()
        std20 = d["Close"].rolling(20, min_periods=5).std().replace(0, np.nan)
        bb_upper = sma20 + 2 * std20
        bb_lower = sma20 - 2 * std20
        d["BB_PctB"] = ((d["Close"] - bb_lower) / (bb_upper - bb_lower)).fillna(0.5)

        kc_mid = d["Close"].ewm(span=20, adjust=False).mean()
        kc_upper = kc_mid + 1.5 * d["ATR_14"]
        kc_lower = kc_mid - 1.5 * d["ATR_14"]
        d["Squeeze_On"] = (bb_lower > kc_lower) & (bb_upper < kc_upper)

        highest_20 = d["High"].rolling(20, min_periods=5).max()
        lowest_20 = d["Low"].rolling(20, min_periods=5).min()
        donchian_mid = (highest_20 + lowest_20) / 2.0
        d["Squeeze_Mom"] = (d["Close"] - (donchian_mid + kc_mid) / 2.0).fillna(0.0)

        up_move = d["High"].diff()
        down_move = -d["Low"].diff()
        plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
        minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
        atr_safe = d["ATR_14"].replace(0, np.nan)
        d["Plus_DI"] = (
            100
            * pd.Series(plus_dm, index=d.index)
            .ewm(alpha=1 / 14, adjust=False)
            .mean()
            / atr_safe
        ).fillna(0.0)
        d["Minus_DI"] = (
            100
            * pd.Series(minus_dm, index=d.index)
            .ewm(alpha=1 / 14, adjust=False)
            .mean()
            / atr_safe
        ).fillna(0.0)
        dx = (
            100
            * (d["Plus_DI"] - d["Minus_DI"]).abs()
            / (d["Plus_DI"] + d["Minus_DI"]).replace(0, np.nan)
        ).fillna(0.0)
        d["ADX_14"] = dx.ewm(alpha=1 / 14, adjust=False).mean().fillna(20.0)

        # Régimen de mercado: Choppiness Index (14) y Kaufman Efficiency Ratio (10)
        tr_sum14 = tr.rolling(14, min_periods=5).sum()
        high_14 = d["High"].rolling(14, min_periods=5).max()
        low_14 = d["Low"].rolling(14, min_periods=5).min()
        rango_14 = (high_14 - low_14).replace(0, np.nan)
        ratio_chop = (tr_sum14 / rango_14).replace([np.inf, -np.inf], np.nan)
        ratio_chop = ratio_chop.where(ratio_chop > 0, np.nan)
        d["CHOP_14"] = (
            (100.0 * np.log10(ratio_chop) / np.log10(14.0))
            .clip(lower=0.0, upper=100.0)
            .fillna(50.0)
        )

        cambio_neto_10 = (d["Close"] - d["Close"].shift(10)).abs()
        volatilidad_10 = d["Close"].diff().abs().rolling(10, min_periods=5).sum().replace(0, np.nan)
        d["ER_10"] = (cambio_neto_10 / volatilidad_10).clip(lower=0.0, upper=1.0).fillna(0.5)

        hl_range = (d["High"] - d["Low"]).replace(0, np.nan)
        mfm = ((d["Close"] - d["Low"]) - (d["High"] - d["Close"])) / hl_range
        mfv = mfm.fillna(0.0) * d["Volume"]
        vol_sum20 = d["Volume"].rolling(20, min_periods=5).sum().replace(0, np.nan)
        d["CMF_20"] = (mfv.rolling(20, min_periods=5).sum() / vol_sum20).fillna(0.0)

        # Criptos: el fin de semana tiene menos volumen, así que cada vela se compara solo con las de su mismo tipo de día.
        tipo_dia = (
            np.asarray([dd.weekday() >= 5 for dd in dias_propios], dtype=int)
            if cfg["rvol_por_tipo_dia"] and dias_propios is not None
            else None
        )
        if tipo_dia is None:
            vol_prom_roll = (
                d["Volume"]
                .shift(1)
                .rolling(ventana_rvol, min_periods=3)
                .mean()
                .fillna(
                    d["Volume"].rolling(ventana_rvol, min_periods=1).mean()
                )
                .replace(0, np.nan)
            )
        else:
            vol_t = pd.Series(d["Volume"].to_numpy(dtype=float), index=pd.RangeIndex(len(d)))
            por_tipo = vol_t.groupby(tipo_dia)
            previas = por_tipo.shift(1).groupby(tipo_dia).rolling(ventana_rvol, min_periods=3).mean().reset_index(level=0, drop=True)
            todas = por_tipo.rolling(ventana_rvol, min_periods=1).mean().reset_index(level=0, drop=True)
            vol_prom_roll = pd.Series(previas.sort_index().fillna(todas.sort_index()).to_numpy(), index=d.index).replace(0, np.nan)
        if (
            reiniciar_vwap_diario
            and isinstance(d.index, pd.DatetimeIndex)
            and d["Fecha"].nunique() >= 2
        ):
            # Time-of-Day RVOL: compara cada vela con la misma franja HH:MM de sesiones previas
            # Clave numérica HH*60+MM (equivale a la franja "HH:MM") y cálculo vectorizado por grupo
            franja_min = np.asarray(d.index.hour * 60 + d.index.minute)
            if tipo_dia is not None:  # La misma franja, pero solo de días del mismo tipo.
                franja_min = franja_min + 10_000 * tipo_dia
            vol_pos = pd.Series(d["Volume"].to_numpy(dtype=float), index=pd.RangeIndex(len(d)))
            vol_prev_franja = vol_pos.groupby(franja_min).shift(1)
            prom_pos = (
                vol_prev_franja.groupby(franja_min)
                .rolling(20, min_periods=2)
                .mean()
                .reset_index(level=0, drop=True)
                .sort_index()
            )
            vol_prom_tod = pd.Series(prom_pos.to_numpy(), index=d.index).replace(0, np.nan)
            vol_prom = vol_prom_tod.fillna(vol_prom_roll)
        else:
            vol_prom = vol_prom_roll
        d["RVOL"] = (d["Volume"] / vol_prom).fillna(1.0)

        hl2 = (d["High"] + d["Low"]) / 2.0
        atr10 = tr.ewm(alpha=1 / 10, adjust=False).mean().bfill()
        upper_band = hl2 + 3.0 * atr10
        lower_band = hl2 - 3.0 * atr10

        st = np.zeros(len(d))
        st_dir = np.ones(len(d), dtype=int)
        close_vals = d["Close"].to_numpy(copy=True)
        ub_vals = upper_band.to_numpy(copy=True)
        lb_vals = lower_band.to_numpy(copy=True)

        if len(d) > 0:
            st[0] = lb_vals[0]
            for i in range(1, len(d)):
                if lb_vals[i] < lb_vals[i - 1] and close_vals[i - 1] >= lb_vals[i - 1]:
                    lb_vals[i] = lb_vals[i - 1]
                if ub_vals[i] > ub_vals[i - 1] and close_vals[i - 1] <= ub_vals[i - 1]:
                    ub_vals[i] = ub_vals[i - 1]

                if st_dir[i - 1] == 1:
                    st_dir[i] = -1 if close_vals[i] < lb_vals[i] else 1
                else:
                    st_dir[i] = 1 if close_vals[i] > ub_vals[i] else -1

                st[i] = lb_vals[i] if st_dir[i] == 1 else ub_vals[i]

        d["SuperTrend"] = st
        d["SuperTrend_Dir"] = st_dir

        if ignorar_saltos and reiniciar_vwap_diario:
            d = YFinanceMultiTimeframeHandler.aplicar_indicadores_sin_saltos(d)

        return d