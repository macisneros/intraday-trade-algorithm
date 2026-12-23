"""Prob. Éxito: qué ajustes la recalculan, la pausa por noticia y el entrenamiento por activo y dirección."""
import os
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from advisor.calibracion_probabilidad import CalibradorProbabilidad, resolver_config_r_calibracion
from api.rutas import senales
from nucleo.firmas_eval import firma_muestra


def _velas(n=260, semilla=0):
    rng = np.random.default_rng(semilla)
    idx = pd.date_range("2026-12-14 09:30", periods=n, freq="5min", tz="America/New_York")
    cierre = 100.0 + np.cumsum(rng.normal(0, 0.35, n)) + 3 * np.sin(np.arange(n) / 14)
    return pd.DataFrame(
        {"Open": cierre - rng.normal(0, 0.15, n), "High": cierre + 0.4, "Low": cierre - 0.4, "Close": cierre, "Volume": 1000.0},
        index=idx,
    )


class TestProbExito(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        env = patch.dict(os.environ, {"TRADING_CONFIG_CSV": f"{self._tmp.name}/c.csv", "TRADING_REPLAY_PARALELO": "0"})
        env.start()
        self.addCleanup(env.stop)
        from nucleo.config_persistencia import cargar_configuracion

        self.params = {**cargar_configuracion(), "escena_macro": "Personalizado", "contexto_macro_activo": True, "umbral_veredicto": 4.0}
        self.datos = {t: {"5m": _velas(semilla=i)} for i, t in enumerate(("SPY", "NVDA", "AAPL"))}
        senales.limpiar_cache_senales()
        self.addCleanup(senales.limpiar_cache_senales)

    def _muestra(self, **cambios):
        p = {**self.params, **cambios}
        return senales.muestra_velas_calibracion(
            "5m", resolver_config_r_calibracion(p), "d1", self.datos, p, {}, None, None, invalidar_radar=False
        )

    def test_solo_se_recalcula_con_ajustes_que_la_cambian(self):
        base = self._muestra()
        self.assertGreater(len(base), 5)
        for cambio in (
            {"filtro_anti_chasing": not self.params["filtro_anti_chasing"]},
            {"deteccion_desaceleracion_activa": False},
            {"capital": 1.0, "busqueda_direccional_1d": True, "histeresis_activa": True},
            {"umbral_veredicto": 4.0, "umbral_slider_guardado": 9.0},
        ):
            self.assertIs(self._muestra(**cambio), base, cambio)
        for cambio in ({"umbral_veredicto": 6.0}, {"sesgo_macro": "BAJISTA"}, {"peso_flujo": 0.9}, {"un_ajuste_nuevo": 1}, {"horario_extendido": not self.params.get("horario_extendido")}):
            self.assertIsNot(self._muestra(**cambio), base, cambio)

    def test_la_pausa_por_noticia_no_vacia_la_muestra(self):
        en_pausa = self._muestra(pausa_inmediata_noticia=True)
        senales.limpiar_cache_senales()
        pd.testing.assert_frame_equal(en_pausa, self._muestra())
        self.assertFalse(en_pausa.empty)

    def test_en_replay_vale_la_de_otro_contexto_macro(self):
        base = self._muestra()
        firma_r = resolver_config_r_calibracion(self.params)["firma"]
        otra = firma_muestra({**self.params, "sesgo_macro": "BAJISTA"})
        self.assertIsNone(senales.velas_calibracion_en_cache("5m", firma_r, otra, "d1")[0])
        self.assertIs(senales.velas_calibracion_en_cache("5m", firma_r, otra, "d1", otro_macro=True)[0], base)

    def test_las_velas_preparadas_dan_la_misma_muestra(self):
        from intraday_advisor import MultiTimeframeIntradayAdvisor

        adv, guardadas = MultiTimeframeIntradayAdvisor(umbral_veredicto=4.0), {}
        gen = CalibradorProbabilidad.generar_muestra_historica_desde_mtf
        esperada = gen(adv, self.datos)
        for _ in range(2):
            pd.testing.assert_frame_equal(gen(adv, self.datos, preparadas=guardadas), esperada)
        self.assertEqual(len(guardadas), 3)

    def test_cada_sub_modelo_sale_solo_de_sus_senales(self):
        rng = np.random.default_rng(1)
        n = 400
        df = pd.DataFrame(
            {
                "ticker": rng.choice(["NVDA", " aapl ", "AMD"], n),
                "marco": rng.choice(["5m", "1h"], n, p=[0.9, 0.1]),
                "veredicto": rng.choice(["COMPRA", "VENTA", "NEUTRAL"], n),
                "confluencia": rng.uniform(-10, 10, n),
                "exito_1r": rng.choice([0, 1, np.nan], n),
                "ext_atr": rng.normal(0, 2, n),
                "rvol": rng.uniform(0.3, 3, n),
            }
        )
        entrenar = CalibradorProbabilidad.entrenar_desde_df
        m = entrenar(df, marco="5m", por_activo=True, ajuste_factores=False)
        self.assertEqual(sorted(m["por_ticker"]), ["AAPL", "AMD", "NVDA"])
        for d in ("COMPRA", "VENTA"):
            for tk in ("AAPL", "AMD", "NVDA"):
                suyas = df[(df["veredicto"] == d) & (df["ticker"].str.strip().str.upper() == tk)]
                self.assertEqual(m["por_direccion"][d]["por_ticker"][tk], {**entrenar(suyas, marco="5m"), "activo": tk})
        self.assertEqual(entrenar(None, por_activo=True)["n_total"], 0)


if __name__ == "__main__":
    unittest.main()
