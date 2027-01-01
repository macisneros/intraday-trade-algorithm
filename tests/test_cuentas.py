"""💼 Cuentas: cada una con su carpeta, sin tocar los datos de «Principal»."""
from __future__ import annotations

from datetime import timedelta
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.main import crear_app
from nucleo import calendario_macro, config_persistencia, cuentas, ia_historial, motor_estado
from positions_manager import PositionManager



class TestCuentas(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        env = patch.dict(os.environ, {
            "TRADING_CONFIG_CSV": str(self.base / "user_config.csv"),
            "TRADING_SIGNALS_CSV": str(self.base / "senales.csv"),
            "TRADING_MOTOR_DIR": str(self.base / "motor"),
            "TRADING_NTFY_DIR": str(self.base / "ntfy"),
            "TRADING_POSITIONS_JSON": str(self.base / "positions.json"),
            "TRADING_PRESETS_JSON": str(self.base / "presets.json"),
            "TRADING_TICKER_CACHE_JSON": str(self.base / "cache.json"),
            "TRADING_CUENTAS_DIR": str(self.base / "cuentas"),
        })
        env.start()
        self.addCleanup(env.stop)
        for k in ("WARREN_CUENTA", "WARREN_LANZADOR", "TRADING_COMUN_DIR", "TRADING_DB_PATH", "WARREN_POSICIONES_PRINCIPAL"):
            os.environ.pop(k, None)
        cuentas._NOMBRE_MOVIL.update(hasta=0.0, nombre="")
        self.api = TestClient(crear_app())

    def _posiciones(self, ruta: Path, *estados):
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps({"posiciones": [{"id": str(i), "estado": e} for i, e in enumerate(estados)]}), encoding="utf-8")

    def _en(self, ident: str):
        env = {**cuentas.entorno(ident), "WARREN_POSICIONES_PRINCIPAL": str(self.base / "positions.json")}
        return patch.dict(os.environ, env, clear=True)

    def test_principal_se_queda_donde_esta(self):
        antes = dict(os.environ)
        env = cuentas.entorno(cuentas.PRINCIPAL)
        self.assertEqual({k: env[k] for k in antes}, antes)
        self.assertEqual(cuentas.leer()["activa"], cuentas.PRINCIPAL)
        self.assertFalse((self.base / "cuentas").exists())

    def test_la_nueva_copia_ajustes_pero_no_operaciones_ni_alertas(self):
        config_persistencia.guardar_claves({
            "tickers": ["AAPL", "NVDA"], "favoritos_ejecucion": ["NVDA"], "capital": 22000.0, "ntfy_tema": "tema-prueba",
            "alertas_precio_activas": [{"id": "a", "ticker": "AAPL", "precio": 100.0, "condicion": ">="}],
        })
        self._posiciones(self.base / "positions.json", "ABIERTA")
        ident = cuentas.crear("  Swing ", 5000, True)
        original = Path(os.environ["TRADING_CONFIG_CSV"]).read_bytes()
        with self._en(ident):
            cfg = config_persistencia.cargar_configuracion()
            self.assertEqual((cfg["tickers"], cfg["favoritos_ejecucion"], cfg["capital"]), (["AAPL", "NVDA"], ["NVDA"], 5000.0))
            self.assertEqual((cfg["ntfy_tema"], cfg["alertas_precio_activas"]), ("tema-prueba", []))
            self.assertEqual(PositionManager.cargar_posiciones(), [])
            cuentas.asegurar_foto()
            foto = motor_estado.leer_foto_config()
            self.assertEqual((foto["params"]["capital"], foto["ntfy_tema"]), (5000.0, "tema-prueba"))
            config_persistencia.guardar_claves({"capital": 6000.0})
        self.assertEqual(Path(os.environ["TRADING_CONFIG_CSV"]).read_bytes(), original)
        self.assertEqual(cuentas.leer()["cuentas"][1]["nombre"], "Swing")

    def test_todas_las_rutas_de_datos_cambian_con_la_cuenta(self):
        ident = cuentas.crear("Swing", 5000, False)
        suya = self.base / "cuentas" / ident
        with self._en(ident):
            for k, v in os.environ.items():
                if k.startswith("TRADING_") and k not in ("TRADING_CUENTAS_DIR", "TRADING_COMUN_DIR"):
                    self.assertTrue(Path(v).is_relative_to(suya), k)

    def test_gasto_de_la_ia_comun_e_historial_propio(self):
        ident = cuentas.crear("Swing", 5000, False)
        with self._en(ident):
            ia_historial.apuntar_gasto(0.5, "x")
            ia_historial.guardar_ajustes(activada=True)
            self.assertNotEqual(ia_historial.ruta_db().parent, motor_estado.carpeta_comun())
        self.assertEqual(ia_historial.gastado_mes("x"), 0.5)
        self.assertTrue(ia_historial.ajustes()["activada"])

    def test_nombres_y_archivar(self):
        ident = cuentas.crear("Swing", 5000, False)
        for malo in ("", "   ", "swing", "x" * 31):
            with self.assertRaises(cuentas.ErrorCuenta):
                cuentas.crear(malo, 1000, False)
        with self.assertRaises(cuentas.ErrorCuenta):
            cuentas.archivar(cuentas.PRINCIPAL, True)
        suyas = self.base / "cuentas" / ident / "user_positions.json"
        self._posiciones(suyas, "ABIERTA", "CERRADA")
        with self.assertRaises(cuentas.ErrorCuenta):
            cuentas.archivar(ident, True)
        self._posiciones(suyas, "CERRADA")
        cuentas.archivar(ident, True)
        self.assertEqual(cuentas.en_marcha(), [cuentas.PRINCIPAL])
        with self.assertRaises(cuentas.ErrorCuenta):
            cuentas.activar(ident)

    def test_un_archivo_danado_no_se_sobrescribe(self):
        cuentas.crear("Swing", 5000, False)
        ruta = self.base / "cuentas" / "cuentas.json"
        for roto in ("{", "[]", '{"cuentas": [{"id": 3}]}'):
            ruta.write_text(roto, encoding="utf-8")
            with self.assertRaises(cuentas.ErrorCuenta):
                cuentas.crear("Otra", 1000, False)
            self.assertEqual(ruta.read_text(encoding="utf-8"), roto)

    def test_el_titulo_del_movil_dice_la_cuenta_solo_si_hay_varias(self):
        self.assertEqual(cuentas.titulo_movil("COMPRA"), "COMPRA")
        cuentas.crear("Swing", 5000, False)
        cuentas._NOMBRE_MOVIL["hasta"] = 0.0
        self.assertEqual(cuentas.titulo_movil("COMPRA"), "💼 Principal · COMPRA")

    def test_los_eventos_se_ponen_al_dia_sin_abrir_la_cuenta(self):
        hoy = calendario_macro._hoy_ny()
        manana = (hoy + timedelta(days=1)).isoformat()
        calendario = self.base / "motor" / "calendario_macro.json"
        calendario.parent.mkdir(parents=True, exist_ok=True)
        calendario.write_text(json.dumps({"festivos": {manana: "Festivo de prueba"}}), encoding="utf-8")
        ident = cuentas.crear("Swing", 5000, True)
        principal = Path(os.environ["TRADING_CONFIG_CSV"])

        def fechas():
            return [e["fecha"] for e in config_persistencia.cargar_configuracion()["eventos_macro"] if e.get("auto_id")]

        with self._en(ident), patch.object(calendario_macro, "_sincronizado", ()), patch.object(calendario_macro, "descargar") as bajar:
            cuentas.asegurar_foto()
            self.assertEqual(calendario_macro._revisar_sin_abrir(0), 1)  # la app puede estar soltándola todavía
            self.assertEqual(fechas(), [])
            calendario_macro._revisar_sin_abrir(1)
            self.assertEqual(fechas(), [manana])
            self.assertIn(manana, [e.get("fecha") for e in motor_estado.leer_foto_config()["params"]["eventos_macro"]])
            bajar.assert_not_called()
            # Con la cuenta abierta, sus ajustes son cosa de la app.
            cuentas.activar(ident)
            with patch.object(calendario_macro, "_ciclo") as ciclo:
                self.assertEqual(calendario_macro._revisar_sin_abrir(5), 0)
                ciclo.assert_not_called()
        self.assertFalse(principal.exists())

    def test_api(self):
        r = self.api.post("/api/cuentas", json={"nombre": "Swing", "capital": 5000, "copiar": True})
        self.assertEqual(r.status_code, 201, r.text)
        ident = r.json()["creada"]
        self.assertEqual(self.api.post("/api/cuentas", json={"nombre": "Swing", "capital": 5000}).status_code, 422)
        self.assertEqual(self.api.post(f"/api/cuentas/{ident}/activar", json={}).status_code, 409)
        with patch.dict(os.environ, {"WARREN_LANZADOR": "1"}):
            r = self.api.post(f"/api/cuentas/{ident}/activar", json={}).json()
        self.assertEqual((r["actual"], r["activa"]), (cuentas.PRINCIPAL, ident))

    def test_una_pestana_de_otra_cuenta_no_lee_ni_escribe(self):
        for metodo, url in (("get", "/api/config"), ("post", "/api/posiciones")):
            r = getattr(self.api, metodo)(url, headers={"X-Cuenta": "c12345678"})
            self.assertEqual((r.status_code, r.headers.get("X-Motivo")), (409, "cuenta"))
        self.assertEqual(self.api.get("/api/config?cuenta=c12345678").status_code, 409)
        self.assertEqual(self.api.get("/api/config", headers={"X-Cuenta": cuentas.PRINCIPAL}).status_code, 200)
        self.assertEqual(self.api.get("/api/cuentas", headers={"X-Cuenta": "c12345678"}).status_code, 200)


if __name__ == "__main__":
    unittest.main()
