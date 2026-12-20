"""Pruebas de la pestaña 5️⃣ (historial de señales) con una base SQLite temporal aislada."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
from fastapi.testclient import TestClient

from api.main import app
from api.rutas.senales import limpiar_cache_senales
from nucleo.senales_detalle import resumen_por_setup, texto_ajustes_avanzados


def _env_aislado(base: Path) -> dict[str, str]:
    return {
        "TRADING_CONFIG_CSV": str(base / "user_config.csv"),
        "TRADING_DB_PATH": str(base / "senales.db"),
        "TRADING_SIGNALS_CSV": str(base / "senales.csv"),
        "TRADING_MOTOR_DIR": str(base / ".motor"),
        "TRADING_NTFY_DIR": str(base / ".ntfy"),
        "TRADING_POSITIONS_JSON": str(base / "user_positions.json"),
        "TRADING_PRESETS_JSON": str(base / "user_presets.json"),
        "TRADING_TICKER_CACHE_JSON": str(base / ".ticker_cache.json"),
    }


SNAP = {"contexto_macro": {"activo": False}, "ajustes_avanzados": {"umbral_veredicto": 5.0, "usar_umbral_personalizado": True}}


def _fila(sid: str, fecha: str, ticker: str, **extra) -> dict:
    base = {
        "id": sid, "fecha_ny": fecha, "hora_ny": "10:00", "vela_ts": f"{fecha} 10:00", "ticker": ticker, "marco": "5m",
        "veredicto": "COMPRA", "origen": "En vivo", "precio_senal": 100.0, "confluencia": 7.0, "setup": "Ruptura",
        "regimen": "TENDENCIA", "espacio": "Libre", "objetivo_r": "+2R", "metodo_r": "ATR", "rvol": 1.5,
        "contexto_macro": "", "ajustes_avanzados": "", "config_snapshot": "", "operada": False, "nota": "",
    }
    base.update(extra)
    return base


class TestApiSenales(unittest.TestCase):
    def setUp(self):
        from signal_history import SignalHistoryManager

        self._tmp = tempfile.TemporaryDirectory()
        self._env = patch.dict(os.environ, _env_aislado(Path(self._tmp.name)), clear=False)
        self._env.start()
        limpiar_cache_senales()
        SignalHistoryManager.guardar_historial(
            pd.DataFrame([
                _fila("s1", "2026-12-17", "AAPL", config_snapshot=json.dumps(SNAP)),
                _fila("s2", "2026-12-18", "NVDA", veredicto="VENTA", nota="ojo"),
            ])
        )
        self._p = patch("api.rutas.senales.leer_paquete_datos_vivo_seguro", return_value=(None, None))
        self._p.start()
        self.client = TestClient(app)

    def tearDown(self):
        self._p.stop()
        self._env.stop()
        self._tmp.cleanup()

    def test_lista_mas_recientes_primero_sin_velas(self):
        d = self.client.get("/api/senales").json()
        self.assertTrue(d["disponible"])
        self.assertFalse(d["velas_disponibles"])
        self.assertEqual([f["id"] for f in d["filas"]], ["s2", "s1"])
        self.assertEqual(d["filas"][0]["nota"], "ojo")
        self.assertIn("estado", d["filas"][0])
        self.assertNotIn("config_snapshot", d["filas"][0])

    def test_detalle_con_y_sin_configuracion_grabada(self):
        d = self.client.get("/api/senales/s1/detalle").json()
        self.assertTrue(d["con_snapshot"])
        self.assertFalse(d["macro_activo"])
        self.assertEqual(d["texto_ajustes"], texto_ajustes_avanzados(SNAP["ajustes_avanzados"]))
        self.assertIn("**Umbral confluencia:** 5.0 (personalizado)", d["texto_ajustes"])
        self.assertFalse(self.client.get("/api/senales/s2/detalle").json()["con_snapshot"])
        self.assertEqual(self.client.get("/api/senales/zz/detalle").status_code, 404)

    def test_editar_operada_y_nota(self):
        from signal_history import SignalHistoryManager

        r = self.client.patch("/api/senales/s1", json={"operada": True, "nota": "entré"})
        self.assertEqual(r.json(), {"id": "s1", "guardado": True})
        df = SignalHistoryManager.cargar_historial().set_index("id")
        self.assertTrue(bool(df.loc["s1", "operada"]))
        self.assertEqual(df.loc["s1", "nota"], "entré")
        self.assertEqual(df.loc["s2", "nota"], "ojo")  # las demás señales no cambian
        self.assertEqual(len(df), 2)
        self.assertEqual(self.client.patch("/api/senales/s1", json={}).status_code, 422)
        self.assertEqual(self.client.patch("/api/senales/zz", json={"nota": "x"}).status_code, 404)
        self.assertEqual(
            self.client.patch("/api/senales/s1", json={"nota": "x"}, headers={"origin": "https://otra.web"}).status_code, 403
        )

    def test_csv_con_las_columnas_de_streamlit_y_el_orden_pedido(self):
        r = self.client.post("/api/senales/csv", json={"ids": ["s1", "s2", "zz"]})
        self.assertEqual(r.status_code, 200)
        lineas = r.text.strip().splitlines()
        self.assertTrue(lineas[0].startswith("fecha_ny,hora_ny,ticker,marco,veredicto,origen,precio_senal"))
        self.assertTrue(lineas[0].endswith("config_snapshot,operada,nota"))
        self.assertEqual([ln.split(",")[2] for ln in lineas[1:]], ["AAPL", "NVDA"])

    def test_resumen_por_setup(self):
        df = pd.DataFrame(
            [
                {"setup": "Ruptura", "estado": "A favor", "var_pct": 1.0, "max_favor_pct": 2.0, "max_contra_pct": 0.5},
                {"setup": "Ruptura", "estado": "Reciente", "var_pct": None, "max_favor_pct": None, "max_contra_pct": None},
                {"setup": "Squeeze", "estado": "En contra", "var_pct": -2.0, "max_favor_pct": 0.4, "max_contra_pct": 3.0},
            ]
        )
        r = resumen_por_setup(df).to_dict(orient="records")
        self.assertEqual(r[0], {"Setup": "Ruptura", "Señales": 2, "A favor (%)": "100.0%", "Var % prom.": "+1.00%", "Máx. a favor prom.": "+2.00%", "Máx. en contra prom.": "-0.50%"})


if __name__ == "__main__":
    unittest.main()
