"""💱 Operar con criptos y divisas: precios, lotes, margen, ganancia en dólares y avisos con la bolsa cerrada."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import pandas as pd
from fastapi import HTTPException

from api.main import app
from api.rutas import posiciones as rutas_posiciones
from nucleo import ciclo_vivo as cv, motor_estado, pares, portafolio_sectores as ps
from nucleo.posiciones_logica import calcular_cantidad_desde_monto
from positions_manager import PositionManager

EUR, JPY, CRUCE = "EURUSD=X", "USDJPY=X", "EURGBP=X"
_H = {"Origin": "http://127.0.0.1:8600"}


class _Aislado(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        nombres = {
            "CONFIG_CSV": "c.csv", "DB_PATH": "s.db", "SIGNALS_CSV": "s.csv", "MOTOR_DIR": "motor", "NTFY_DIR": "ntfy",
            "POSITIONS_JSON": "p.json", "PRESETS_JSON": "r.json", "TICKER_CACHE_JSON": "t.json",
        }  # fmt: skip
        env = patch.dict(os.environ, {f"TRADING_{k}": str(d / v) for k, v in nombres.items()})
        env.start()
        self.addCleanup(env.stop)
        # Nunca sale nada hacia ntfy.
        self.post = patch("nucleo.ntfy_transporte.requests.post").start()
        self.addCleanup(patch.stopall)
        pares._CAMBIOS.update(firma=None, valores={})
        self.addCleanup(pares._CAMBIOS.update, firma=None, valores={})


class TestPreciosYCantidades(unittest.TestCase):
    def test_decimales_de_cada_uno(self) -> None:
        for precio, tk, texto in (
            (49329.671, "BTC-USD", "$49,329.67"), (0.04975, "DOGE-USD", "$0.049750"), (1.071581, EUR, "1.07158"),
            (161.8, JPY, "161.800"), (345.739, "AAPL", "$345.74"),
        ):  # fmt: skip
            self.assertEqual(pares.texto(precio, tk), texto)

    def test_cantidades(self) -> None:
        self.assertEqual(pares.cantidad_texto(10_000, EUR), "0.10 lotes")
        self.assertEqual(pares.cantidad_texto(0.0571, "BTC-USD"), "0.0571 BTC")
        self.assertEqual(pares.caben(12_900, EUR, True), 12_000)  # de micro lote en micro lote
        self.assertEqual(pares.caben(3.9, "AAPL", False), 3)
        self.assertEqual(pares.caben(0.01234567, "BTC-USD", False), 0.012345)  # las criptos, siempre con fracciones


class TestDinero(_Aislado):
    def test_ganancia_en_dolares(self) -> None:
        # 1 lote y 10 pips: $10 en el EURUSD; en yenes hay que pasarlo a dólares.
        self.assertAlmostEqual(pares.ganado(EUR, 0.0010, 100_000, 1.07), 100.0)
        self.assertAlmostEqual(pares.ganado(JPY, 0.10, 100_000, 160.0), 62.5)
        with self.assertRaises(ValueError):  # aún no se sabe a cuánto está la libra: no se inventa
            pares.ganado(CRUCE, 0.001, 100_000, 0.83)
        idx = pd.date_range("2026-12-24 10:00", periods=1, tz="America/New_York")
        pares.guardar_cambios({"GBPUSD=X": {"5m": pd.DataFrame({"Close": [1.25]}, index=idx)}})
        self.assertAlmostEqual(pares.ganado(CRUCE, 0.001, 100_000, 0.83), 125.0)
        self.assertEqual(pares.para_el_cambio([EUR, JPY, CRUCE, "AAPL"]), ["GBPUSD=X"])

    def test_el_margen_y_no_el_valor_entero(self) -> None:
        self.assertAlmostEqual(pares.ocupa(EUR, 1.08, 100_000, 30), 3600.0)
        self.assertAlmostEqual(pares.ocupa(JPY, 160.0, 100_000, 50), 2000.0)
        self.assertEqual(pares.ocupa("AAPL", 100.0, 5, 30), 500.0)
        c = calcular_cantidad_desde_monto(360.0, 1.08, permitir_fraccionadas=False, gestion_riesgo_activa=True, ticker=EUR, apalancamiento=30)
        self.assertEqual((c["cantidad"], c["inversion_real"]), (10_000.0, 360.0))

    def test_abrir_y_cerrar(self) -> None:
        for tk, entra, sale, sl, n, gana in ((EUR, 1.07, 1.075, 1.06, 10_000, 50.0), ("BTC-USD", 50_000.0, 51_000.0, 49_000.0, 0.01, 10.0)):
            p = PositionManager.abrir_posicion(
                ticker=tk, direccion="LONG", precio_entrada=entra, cantidad=n, sl=sl, tp=None, marco="1h",
                ignorar_limites_riesgo=True, permitir_fuera_mercado=True,
            )  # fmt: skip
            self.assertEqual((p["precio_entrada"], p["sl"], p["cantidad"]), (entra, sl, n))
            PositionManager.cerrar_posicion(p["id"], precio_salida=sale, motivo_cierre="Manual")
            c = next(x for x in PositionManager.cargar_posiciones() if x["id"] == p["id"])
            self.assertAlmostEqual(c["pnl_usd_realizado"], gana, places=2)


class TestPortafolio(unittest.TestCase):
    def test_lo_minimo_de_una_divisa_es_un_micro_lote(self) -> None:
        with self.assertRaises(HTTPException) as e:
            rutas_posiciones._exigir_valores_razonables(10, ticker=EUR)
        self.assertEqual(e.exception.status_code, 422)
        rutas_posiciones._exigir_valores_razonables(1_000, ticker=EUR)
        rutas_posiciones._exigir_valores_razonables(10, ticker="AAPL")
        rutas_posiciones._exigir_valores_razonables(5_000_000_000, ticker="SHIB-USD")

    def test_las_criptos_entran_y_las_divisas_no(self) -> None:
        self.assertEqual([t for t in ("AAPL", "BTC-USD", EUR, "ETH-BTC") if pares.en_portafolio(t)], ["AAPL", "BTC-USD"])
        self.assertEqual((ps.sector_fijo("BTC-USD"), ps.sector_fijo(EUR), ps.sector_fijo("AAPL")), ("Cripto", "Divisas", None))


class TestAjuste(_Aislado):
    def test_apalancamiento_en_divisas(self) -> None:
        cliente = TestClient(app, base_url="http://127.0.0.1:8600", client=("127.0.0.1", 5000))
        self.assertEqual(cliente.get("/api/config").json()["config"]["apalancamiento_divisas"], 30.0)
        r = cliente.put("/api/ajustes", json={"compartidos": {"apalancamiento_divisas": 100}}, headers=_H)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(cliente.get("/api/config").json()["config"]["apalancamiento_divisas"], 100.0)
        for malo in (0, 5000, "x"):
            self.assertEqual(cliente.put("/api/ajustes", json={"compartidos": {"apalancamiento_divisas": malo}}, headers=_H).status_code, 422, malo)


class TestMotorConLaBolsaCerrada(_Aislado):
    def _velas(self, hasta: pd.Timestamp, base: float) -> dict:
        idx = pd.date_range(end=hasta, periods=600, freq="5min")
        c = [base * (1 + 0.0004 * ((i * 7) % 11 - 5)) for i in range(600)]
        return {"5m": pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1000.0}, index=idx)}

    def test_quien_se_mueve(self) -> None:
        params = {"tickers": ["AAPL", "BTC-USD", EUR]}
        t = lambda s: pd.Timestamp(s, tz="America/New_York").to_pydatetime()  # noqa: E731
        with patch.object(cv, "_tickers_con_posicion", return_value=[]):
            self.assertEqual(cv.pares_en_marcha(params, {}, t("2026-12-26 11:00")), ["BTC-USD"])
            self.assertEqual(cv.pares_en_marcha(params, {}, t("2026-12-22 23:00")), ["BTC-USD", EUR])
            self.assertEqual(cv.pares_en_marcha({"tickers": ["AAPL"]}, {}, t("2026-12-22 23:00")), [])

    def test_de_noche_no_se_toca_nada_de_las_acciones(self) -> None:
        params = {"tickers": ["AAPL", "BTC-USD"], "marco": "5m", "grabar_senales": False, "ntfy_activo": True}
        motor_estado.guardar_foto_config({"params": params, "favoritos": [], "ntfy_tema": "", "estado_ui": {}})
        ahora = pd.Timestamp.now(tz="America/New_York").floor("5min")
        accion = {"5m": pd.DataFrame({"Open": [1.0], "High": [1.0], "Low": [1.0], "Close": [1.0], "Volume": [1]}, index=[ahora])}
        motor_estado.publicar_datos_vivo({
            "id": "antes", "config": cv._config_descarga(params), "tickers": ["AAPL", "BTC-USD"], "intra": {"AAPL": accion},
            "diario": {}, "bloque_diario": None, "descargado_en": 123.0, "cuadros": None,
        })  # fmt: skip
        pedidos = []

        def descargar(_params, memoria, tickers, slot=None):
            pedidos.append(list(tickers))
            memoria["ultima_descarga"] = {"intra": {"BTC-USD": self._velas(ahora, 50_000.0)}, "diario": {}}
            return memoria["ultima_descarga"]["intra"]

        vacio = pd.DataFrame(columns=["Ticker", "Veredicto"])
        with patch.object(cv, "descargar_datos", side_effect=descargar), patch.object(cv, "_tickers_con_posicion", return_value=[]), patch(
            "nucleo.market_service.MarketDataService.construir_advisor_y_tableros", return_value=(None, vacio, vacio)
        ):
            r = cv.ejecutar_ciclo({}, solo_pares=True)
        self.assertEqual((r["estado"], pedidos), ("ok", [["BTC-USD"]]))
        meta = motor_estado.leer_meta_datos_vivo()
        paquete = motor_estado.leer_datos_vivo(str(meta["id"]))
        self.assertEqual((paquete["descargado_en"], float(paquete["intra"]["AAPL"]["5m"]["Close"].iloc[-1])), (123.0, 1.0))
        self.assertIn("BTC-USD", paquete["intra"])
        self.post.assert_not_called()

    def test_lo_ya_avisado_no_se_repite_al_estrenar_su_cuenta(self) -> None:
        comun = motor_estado.ruta_historial_ntfy_motor()
        comun.parent.mkdir(parents=True, exist_ok=True)
        comun.write_text('{"5m:BTC-USD": 1}', encoding="utf-8")
        propia = motor_estado.ruta_historial_ntfy_pares()
        self.assertNotEqual(propia, comun)
        self.assertEqual(propia.read_text(encoding="utf-8"), comun.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
