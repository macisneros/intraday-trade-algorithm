"""Fallos de la auditoría del 28 de diciembre de 2026: señales de 15m–4h medidas desde el cierre de su vela y con el Stop de su
marco, y Chunckies y cambios de marco que no tocan lo que no les toca."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from market_data import YFinanceMultiTimeframeHandler as Mercado
from nucleo import ajustes_avanzados, ajustes_presets, ciclo_vivo, config_escritura, config_persistencia, motor_estado
from signal_history import SignalHistoryManager
from stop_loss_calculator import calcular_distancia_stop_loss

_NY = "America/New_York"


class TestSenalDesdeElCierre(unittest.TestCase):
    def _senal(self, marco, vela, precio, distancia, **extra):
        fila = {
            "id": "x", "ticker": "AAPL", "marco": marco, "veredicto": "COMPRA", "precio_senal": precio,
            "vela_ts": vela.isoformat(), "sl_senal": precio - distancia, "atr_senal": 1.0, **extra,
        }
        return pd.DataFrame([fila])

    def test_lo_que_paso_dentro_de_su_vela_no_cuenta(self):
        """La vela sube de 98 a 104 y da la señal a 104; después llega a +1R sin tocar el Stop."""
        idx = pd.date_range("2026-12-28 09:30", periods=78, freq="5min", tz=_NY)
        for marco, minutos in (("15m", 15), ("1h", 60), ("4h", 240)):
            n = minutos // 5
            c = np.r_[np.linspace(98, 104, n), np.linspace(104, 107, 78 - n)]
            df = pd.DataFrame({"Open": c, "High": c + 0.05, "Low": c - 0.05, "Close": c, "Volume": 1e5, "ATR": 0.5}, index=idx)
            propias = df.iloc[[n - 1]].set_axis(idx[:1])
            datos = {"AAPL": {"5m": df, marco: propias}}
            hist = self._senal(marco, idx[0], 104.0, 2.0)
            r = SignalHistoryManager.evaluar_historial_con_datos(hist, datos).iloc[0]
            self.assertEqual(r["exito_1r"], "1", marco)
            self.assertLess(r["max_contra_pct"], 0.1, marco)
            self.assertEqual(SignalHistoryManager.evaluar_historial_para_objetivo_r(hist, datos).iloc[0]["exito_1r"], "1", marco)
            # Recién cerrada su vela, aún no ha pasado nada.
            r = SignalHistoryManager.evaluar_historial_con_datos(hist, {"AAPL": {"5m": df.iloc[:n], marco: propias}}).iloc[0]
            self.assertEqual((r["estado"], r["exito_1r"]), ("Reciente", ""), marco)

    def test_el_stop_se_mide_con_las_velas_de_su_marco(self):
        dias = pd.date_range("2026-12-14 09:30", periods=6, freq="B", tz=_NY)
        idx = pd.DatetimeIndex([d + pd.Timedelta(minutes=5 * k) for d in dias for k in range(78)])
        c = np.linspace(90, 110, len(idx))
        df = pd.DataFrame({"Open": c, "High": c + 0.05, "Low": c - 0.05, "Close": c, "Volume": 1e5}, index=idx)
        h1 = Mercado._remuestrear_intradia(df, "60min")
        precio = float(h1["Close"].iloc[30])
        cfg = {"metodo_sl": "Estructura reciente", "lookback_estructura_sl": 20, "delta_sl_valor": 0.0, "delta_sl_pct": 0.0}
        real = calcular_distancia_stop_loss(precio=precio, atr=1.0, veredicto="COMPRA", df_marco=h1.iloc[:31], **cfg)
        hist = self._senal("1h", h1.index[30], precio, real, objetivo_r="+1R", metodo_r="Estructura reciente")
        medir = SignalHistoryManager.evaluar_resultado_1r_en_velas
        with patch.object(SignalHistoryManager, "evaluar_resultado_1r_en_velas", side_effect=medir) as m:
            SignalHistoryManager.evaluar_historial_para_objetivo_r(hist, {"AAPL": {"5m": df, "1h": h1}}, sl_cfg=cfg)
        self.assertAlmostEqual(m.call_args.kwargs["r_unit"], real, places=6)


class TestChunckiesYMarcos(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        env = patch.dict(os.environ, {
            "TRADING_CONFIG_CSV": str(base / "c.csv"), "TRADING_DB_PATH": str(base / "s.db"), "TRADING_SIGNALS_CSV": str(base / "s.csv"),
            "TRADING_MOTOR_DIR": str(base / "motor"), "TRADING_NTFY_DIR": str(base / "ntfy"), "TRADING_POSITIONS_JSON": str(base / "p.json"),
            "TRADING_PRESETS_JSON": str(base / "pr.json"), "TRADING_TICKER_CACHE_JSON": str(base / "t.json"),
        })
        env.start()
        self.addCleanup(env.stop)
        self._nueva()

    def _nueva(self, **cambios):
        """Como recién instalada, con 5m a la vista."""
        cfg = {**config_persistencia.cargar_configuracion(), "marco": "5m", "config_por_marco": {}, "eval_por_marco": {}, "ntfy_por_marco": {}, **cambios}
        config_persistencia.guardar_configuracion(cfg)
        motor_estado.guardar_foto_config(config_escritura.foto_desde_config(cfg, {"params": {}, "estado_ui": {}, "firma_eval": "x"}))

    def _cfg(self):
        return config_persistencia.cargar_configuracion()

    def _umbral(self, marco):
        return ajustes_avanzados.valores_de_marco(self._cfg(), marco)["umbral_veredicto"]

    def _poner_umbral(self, marco, valor):
        config_escritura.aplicar_cambios(avanzados={"usar_umbral_personalizado": True, "umbral_veredicto": valor}, marco_avanzados=marco)

    def test_abrir_un_marco_no_cambia_los_que_no_tienen_ajustes_propios(self):
        antes = self._umbral("1D")
        self._poner_umbral("1h", 9.0)
        config_escritura.cambiar_marco_vigente("1h")
        self.assertEqual((self._umbral("1h"), self._umbral("1D"), self._umbral("4h"), self._umbral("5m")), (9.0, antes, antes, antes))

    def test_un_chunckie_con_otro_marco_no_deja_de_vigilar_el_anterior(self):
        config_escritura.cambiar_marco_vigente("1h")
        ajustes_presets.guardar_preset_desde_config("P", ["config"], "1h")
        self._nueva(ntfy_marcos_vigilados=["5m", "1h"])
        self.assertEqual(ajustes_presets.aplicar_presets_a_config(["P"], "5m")["marco"], "1h")
        foto = motor_estado.leer_foto_config()
        for m in ("5m", "1h"):
            self.assertIsNotNone(ciclo_vivo.evaluacion_de_marco(foto["params"], foto, m), m)

    def test_deshacer_un_chunckie_respeta_lo_de_despues(self):
        self._poner_umbral("5m", 9.0)
        ajustes_presets.guardar_preset_desde_config("U", ["umbral"], "5m")
        self._poner_umbral("5m", 6.0)
        alertas = [{"id": i, "ticker": "KO", "condicion": ">=", "precio_objetivo": 70.0} for i in ("vieja", "nueva")]
        cfg = {**self._cfg(), "tickers": ["AAPL", "KO"], "alertas_precio_activas": alertas[:1], "alertas_precio_disparadas": []}
        config_persistencia.guardar_configuracion(cfg)
        antes = self._cfg()

        # Sin cambios entre medias vuelve exactamente a lo de antes.
        ajustes_presets.aplicar_presets_a_config(["U"], "5m")
        self.assertEqual(self._umbral("5m"), 9.0)
        ajustes_presets.deshacer_ultimo_preset()
        self.assertEqual(self._cfg(), antes)

        # Entre medias salta una alerta, se crea otra, entra un activo y cambian un Stop y el marco a la vista.
        ajustes_presets.aplicar_presets_a_config(["U"], "5m")
        cfg = {**self._cfg(), "tickers": ["AAPL", "KO", "MSFT"], "alertas_precio_activas": alertas[1:], "alertas_precio_disparadas": alertas[:1]}
        config_persistencia.guardar_configuracion(cfg)
        config_escritura.aplicar_cambios(stop={"ratio_rr": 3.0}, marco_stop="5m")
        config_escritura.cambiar_marco_vigente("1D")
        otros = self._umbral("1D")
        ajustes_presets.deshacer_ultimo_preset()
        cfg = self._cfg()
        self.assertEqual((self._umbral("5m"), self._umbral("1D"), cfg["marco"]), (6.0, otros, "1D"))
        self.assertEqual(cfg["config_por_marco"]["5m"]["ratio_rr"], 3.0)
        self.assertEqual(cfg["tickers"], ["AAPL", "KO", "MSFT"])
        self.assertEqual([a["id"] for a in cfg["alertas_precio_activas"]], ["nueva"])
        self.assertEqual([a["id"] for a in cfg["alertas_precio_disparadas"]], ["vieja"])

    def test_deshacer_en_el_otro_modo_quita_lo_del_chunckie(self):
        self._poner_umbral("5m", 9.0)
        ajustes_presets.guardar_preset_desde_config("U", ["umbral"], "5m")
        self._poner_umbral("5m", 6.0)
        ajustes_presets.aplicar_presets_a_config(["U"], "5m")
        config_escritura.aplicar_cambios(compartidos={"modo_interfaz": "Básico"})
        self._poner_umbral("5m", 8.0)
        ajustes_presets.deshacer_ultimo_preset()
        self.assertEqual((self._cfg()["modo_interfaz"], self._umbral("5m")), ("Básico", 8.0))
        config_escritura.aplicar_cambios(compartidos={"modo_interfaz": "Avanzado"})
        self.assertEqual(self._umbral("5m"), 6.0)

    def test_deshacer_quita_solo_los_activos_que_trajo(self):
        lista = ajustes_presets._revertir_lista(["AAPL", "KO"], ["TSLA", "KO"], ["TSLA", "KO", "MSFT"])
        self.assertEqual(lista, ["AAPL", "KO", "MSFT"])


if __name__ == "__main__":
    unittest.main()
