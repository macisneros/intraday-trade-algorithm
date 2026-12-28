"""🏷️ Alcance «Por sector» en avisos y grabaciones."""
from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import pandas as pd

from api.lectura_segura import limpiar_cache_paquete
from api.main import app
from nucleo import alcance_sector as asec
from nucleo import alcances_avisos, ciclo_vivo, config_persistencia, motor_estado
from nucleo import portafolio_sectores as ps, riesgo_correlacionado as rc
from nucleo.notificador_ntfy import NtfyNotifierBase
from signal_history import SignalHistoryManager

_H = {"Origin": "http://127.0.0.1:8600", "Content-Type": "application/json"}


class TestAlcanceSector(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        env = patch.dict(os.environ, {
            "TRADING_CONFIG_CSV": str(self.base / "user_config.csv"),
            "TRADING_DB_PATH": str(self.base / "senales.db"),
            "TRADING_SIGNALS_CSV": str(self.base / "senales.csv"),
            "TRADING_MOTOR_DIR": str(self.base / ".motor"),
            "TRADING_NTFY_DIR": str(self.base / ".ntfy"),
            "TRADING_POSITIONS_JSON": str(self.base / "user_positions.json"),
            "TRADING_PRESETS_JSON": str(self.base / "user_presets.json"),
            "TRADING_TICKER_CACHE_JSON": str(self.base / ".ticker_cache.json"),
        })
        env.start()
        self.addCleanup(env.stop)
        # Ninguna prueba de este archivo puede salir a la red: los envíos se quedan aquí.
        self.envios: list[str] = []
        red = patch("nucleo.ntfy_transporte.requests.post", side_effect=self._post_falso)
        red.start()
        self.addCleanup(red.stop)
        limpiar_cache_paquete()
        self.addCleanup(limpiar_cache_paquete)
        self._sectores(NVDA="Tecnología", MSFT="Tecnología", XOM="Energía", FALLO="")

    def _post_falso(self, url, data=b"", headers=None, timeout=None):
        self.envios.append(data.decode("utf-8") if isinstance(data, bytes) else str(data))
        return SimpleNamespace(status_code=200, text="", headers={}, ok=True, raise_for_status=lambda: None)

    def _sectores(self, **mapa: str) -> None:
        (self.base / ".ticker_cache.json").write_text(
            json.dumps({"tickers": [], "sectores": {t: {"sector": s, "t": 1} for t, s in mapa.items()}}), encoding="utf-8"
        )

    def _notificador(self, **kw) -> NtfyNotifierBase:
        return NtfyNotifierBase(tema="t", ruta_historial=str(self.base / "h.json"), **kw)

    def test_quien_entra(self) -> None:
        radar = ["NVDA", "XOM", "XLE", "SPY", "FALLO", "NUEVO"]
        # Los que no tienen sector conocido entran siempre; los ETF conocidos no necesitan caché.
        self.assertEqual(asec.filtrar(radar, ["Energía"]), ["XOM", "XLE", "FALLO", "NUEVO"])
        self.assertEqual(asec.filtrar(radar, ["Índices"]), ["SPY", "FALLO", "NUEVO"])
        self.assertEqual(asec.filtrar(radar, []), [])
        # Al conocerse el sector deja de entrar, sin reiniciar nada.
        self._sectores(NVDA="Tecnología", XOM="Energía", FALLO="Salud", NUEVO="Finanzas")
        self.assertEqual(asec.filtrar(radar, ["Energía"]), ["XOM", "XLE"])

    def test_los_etf_van_al_grupo_de_su_categoria(self) -> None:
        esperado = {
            "Commodities Broad Basket": "Materias primas", "Commodities Focused": "Materias primas",
            "Trading--Leveraged Commodities": "Materias primas", "Digital Assets": "Cripto",
            "Long Government": "Bonos", "High Yield Bond": "Bonos", "Muni National Interm": "Bonos",
            "Inflation-Protected Bond": "Bonos", "Trading--Inverse Debt": "Bonos",
            "Technology": "Tecnología", "Communications": "Comunicaciones", "Equity Energy": "Energía",
            "Equity Precious Metals": "Materiales", "Large Blend": "Índices", "Greater China Region": "Índices",
            "Trading--Leveraged Equity": "Índices", "": "Índices", None: "Índices",
        }
        self.assertEqual({c: ps.sector_de_etf(c) for c in esperado}, esperado)

    def test_las_criptos_van_a_su_grupo_aunque_se_guardaran_sin_sector(self) -> None:
        self._sectores(**{"BTC-USD": "Sin sector", "BRK-B": "Finanzas"})
        esperado = {"BTC-USD": "Cripto", "ETH-EUR": "Cripto", "IBIT": "Cripto", "BRK-B": "Finanzas"}
        # Sin preguntar a Yahoo, y lo mismo en Portafolio, en los avisos y en el riesgo por sector.
        with patch.object(ps, "hay_que_pedir", return_value=False):
            self.assertEqual(ps.obtener_sectores(esperado, consultar=self.fail), esperado)
        self.assertEqual({t: asec.sector_de(t) for t in esperado}, esperado)
        self.assertEqual(rc.sectores_conocidos(esperado), esperado)
        self.assertEqual(asec.filtrar(["BTC-USD", "IBIT", "BRK-B"], ["Cripto"]), ["BTC-USD", "IBIT"])
        self.assertEqual(asec.filtrar(["BTC-USD", "BRK-B"], ["Finanzas"]), ["BRK-B"])

    def test_los_etf_guardados_como_indice_se_corrigen_una_vez(self) -> None:
        ahora = 1_800_000_000.0
        datos = {t: {"sector": s, "t": ahora - 86400} for t, s in (("PDBC", "Índices"), ("EEM", "Índices"), ("NVDA", "Tecnología"))}
        (self.base / ".ticker_cache.json").write_text(json.dumps({"tickers": ["NVDA"], "sectores": datos}), encoding="utf-8")
        pedidos: list[str] = []

        def yahoo(tk):
            pedidos.append(tk)
            return {"PDBC": "Materias primas", "EEM": "Índices"}.get(tk)

        def leer(cuando, consultar=yahoo):
            return ps.obtener_sectores(["PDBC", "EEM", "NVDA", "SPY"], consultar=consultar, ahora=cuando)

        # Si Yahoo falla se queda el que había, y no se insiste hasta unas horas después.
        self.assertEqual(leer(ahora, lambda _: None)["PDBC"], "Índices")
        self.assertEqual((leer(ahora + 60)["PDBC"], pedidos), ("Índices", []))
        bien = {"PDBC": "Materias primas", "EEM": "Índices", "NVDA": "Tecnología", "SPY": "Índices"}
        self.assertEqual((leer(ahora + 7 * 3600), sorted(pedidos)), (bien, ["EEM", "PDBC"]))
        self.assertEqual((leer(ahora + 8 * 3600), len(pedidos)), (bien, 2))
        # Los avisos y el riesgo por sector leen lo mismo, y el resto de la caché sigue ahí.
        self.assertEqual((asec.sector_de("PDBC"), rc.sectores_conocidos(["PDBC"])), ("Materias primas", {"PDBC": "Materias primas"}))
        self.assertEqual(json.loads((self.base / ".ticker_cache.json").read_text(encoding="utf-8"))["tickers"], ["NVDA"])

    def test_cada_aviso_usa_sus_sectores(self) -> None:
        n = self._notificador(alcance="Por sector", sectores=["Tecnología"], tipo_senal="Solo COMPRA",
                              alcances_avisos={"ntfy_pos_alcance": "Por sector", "ntfy_pos_sectores": ["Energía"],
                                               "ntfy_diverg_alcance": "General"})
        self.assertTrue(n._permitido_por_alcance("NVDA"))
        self.assertFalse(n._permitido_por_alcance("XOM"))
        # Sin alcance propio, la desaceleración hereda el de las señales, sectores incluidos.
        self.assertTrue(n._permitido_para_aviso("desac", "NVDA"))
        self.assertFalse(n._permitido_para_aviso("desac", "XOM"))
        self.assertTrue(n._permitido_para_aviso("pos", "XOM"))
        self.assertFalse(n._permitido_para_aviso("pos", "NVDA"))
        self.assertTrue(n._permitido_para_aviso("diverg", "XOM"))
        # El alcance guardado permite saber qué se deja de avisar al cambiar de sector.
        alc = n._alcance_senales()
        self.assertEqual(alc, {"alcance": "Por sector", "tipo": "Solo COMPRA", "sectores": ["Tecnología"]})
        self.assertTrue(n._alcance_permite(alc, "NVDA", "COMPRA"))
        self.assertFalse(n._alcance_permite(alc, "NVDA", "VENTA"))
        self.assertFalse(n._alcance_permite(alc, "XOM", "COMPRA"))
        # Los demás alcances guardan lo mismo que antes: nadie recibe un resumen de más al actualizar.
        self.assertEqual(self._notificador()._alcance_senales(), {"alcance": "General", "tipo": "Ambas"})

    def test_movimientos_fuertes_por_sector(self) -> None:
        idx = pd.date_range("2026-12-18 10:00", periods=4, freq="5min", tz="America/New_York")
        velas = pd.DataFrame({c: [100.0, 100.0, 100.0, 103.0] for c in ("Open", "High", "Low", "Close")} | {"Volume": 1.0}, index=idx)
        datos = {t: {"5m": velas} for t in ("NVDA", "XOM")}
        p = {"tickers": ["NVDA", "XOM"], "ntfy_mov_activo": True, "ntfy_mov_marcos": ["5m"], "ntfy_mov_pct": {"5m": 2.0},
             "ntfy_mov_alcance": "Por sector", "ntfy_mov_sectores": ["Energía"]}
        n = self._notificador()
        self.assertEqual(n.procesar_movimientos_fuertes(datos, p, ahora=pd.Timestamp("2026-12-18 10:20", tz="America/New_York")), 1)
        self.assertEqual(len(self.envios), 1)
        avisados = [k for k in n._sesion()["ntfy_movimientos_fuertes"] if "XOM" in k or "NVDA" in k]
        self.assertTrue(avisados and all("XOM" in k for k in avisados), avisados)

    def test_el_motor_evalua_y_graba_solo_esos_sectores(self) -> None:
        p = {"marco": "5m", "tickers": ["NVDA", "XOM"], "ntfy_alertar_senales": True, "ntfy_alcance": "Por sector",
             "ntfy_sectores": ["Energía"], "ntfy_alertar_desaceleracion": False,
             "grabar_vivo_alcance": "Por sector", "grabar_vivo_sectores": ["Tecnología"]}
        self.assertEqual(ciclo_vivo.tickers_notificables(p, {}), {"XOM"})
        self.assertNotEqual(ciclo_vivo.firma_notificaciones({"params": {**p, "ntfy_marcos_vigilados": ["5m"]}}),
                            ciclo_vivo.firma_notificaciones({"params": {**p, "ntfy_marcos_vigilados": ["5m"], "ntfy_sectores": ["Salud"]}}))
        foto = {"tickers_permitidos_vivo": ["NVDA"]}
        # Un activo agregado al Radar después de guardar la foto entra solo.
        self.assertEqual(ciclo_vivo._permitidos_para_grabar(foto, {**p, "tickers": ["NVDA", "XOM", "MSFT"]}), {"NVDA", "MSFT"})
        self.assertEqual(ciclo_vivo._permitidos_para_grabar(foto, {**p, "grabar_vivo_alcance": "Favoritos"}), ["NVDA"])
        resolver = SignalHistoryManager.resolver_tickers_permitidos_grabacion
        self.assertEqual(resolver("Por sector", sectores=["Energía"], radar=["NVDA", "XOM"]), {"XOM"})
        self.assertEqual(resolver("Por sector", sectores=[], radar=["NVDA"]), set())

    def test_configuracion_anterior_queda_igual(self) -> None:
        cfg = alcances_avisos.normalizar_config({"ntfy_alcance": "Solo favoritos", "ntfy_desac_alcance": "General"})
        self.assertEqual((cfg["ntfy_desac_alcance"], cfg["ntfy_diverg_alcance"], cfg["ntfy_pos_alcance"]),
                         ("General", "Solo favoritos", "General"))
        self.assertEqual(cfg["ntfy_pos_sectores"], [])

    def test_api_guarda_y_devuelve_los_sectores(self) -> None:
        cfg = config_persistencia.cargar_configuracion()
        cfg.update(marco="5m", tickers=["NVDA", "XOM", "MSFT"])
        config_persistencia.guardar_configuracion(cfg)
        motor_estado.guardar_foto_config({"params": dict(cfg), "estado_ui": {}, "firma_eval": "f"})
        cliente = TestClient(app)
        r = cliente.get("/api/sectores").json()
        ejemplos = r.pop("ejemplos")
        self.assertEqual(r, {"sectores": {"NVDA": "Tecnología", "XOM": "Energía", "MSFT": "Tecnología"}, "descargando": False})
        # Los sectores que existen, con ejemplos para cubrir los que falten en el Radar.
        self.assertEqual(list(ejemplos), [*ps.SECTORES, "Materias primas", "Bonos", "Cripto"])
        self.assertEqual((ejemplos["Energía"], ejemplos["Bonos"]), (["XLE", "XOM", "CVX"], ["TLT", "LQD", "HYG"]))
        # Al añadir uno de los grupos de ETF, su sector se sabe al momento.
        self.assertEqual({asec.sector_de(tk) for g in ps.GRUPOS_ETF for tk in ejemplos[g]}, set(ps.GRUPOS_ETF))
        # Activos de una tabla que ya no están en el Radar; lo que no parece un ticker se ignora.
        self._sectores(NVDA="Tecnología", MSFT="Tecnología", XOM="Energía", PFE="Salud")
        with patch("nucleo.riesgo_correlacionado.pedir_sectores_en_fondo") as pedir:
            r = cliente.get("/api/sectores", params={"tickers": "pfe,<malo>,,BRK-B,NVDA"}).json()["sectores"]
            self.assertEqual({t: r.get(t) for t in ("PFE", "BRK-B")}, {"PFE": "Salud", "BRK-B": "Sin sector"})
            self.assertEqual(set(r), {"NVDA", "XOM", "MSFT", "PFE", "BRK-B"})
            self.assertIn("BRK-B", pedir.call_args.args[0])
            # Otra página web no puede hacer que se descarguen activos ajenos.
            cliente.get("/api/sectores", params={"tickers": "ZZZ"}, headers={"Sec-Fetch-Site": "cross-site"})
            self.assertNotIn("ZZZ", pedir.call_args.args[0])
        comp = {"ntfy_pos_alcance": "Por sector", "ntfy_pos_sectores": ["Energía"], "grabar_vivo_alcance": "Por sector",
                "grabar_vivo_sectores": ["Energía", "Tecnología"], "filtro_filas_modo": "Por sector", "filtro_filas_sectores": ["Salud"]}
        propias = {f"ntfy_{a}{k}": v for a in ("", "desac_", "diverg_", "mov_") for k, v in (("alcance", "Por sector"), ("sectores", ["Servicios públicos"]))}
        for marco in ("5m", "1h"):
            r = cliente.put("/api/ajustes", json={"compartidos": comp, "notificaciones": propias, "marco_notificaciones": marco}, headers=_H)
            self.assertEqual(r.status_code, 200, r.text)
        leida = config_persistencia.cargar_configuracion()
        self.assertEqual({k: leida[k] for k in comp}, comp)
        self.assertEqual({k: leida[k] for k in propias}, propias)
        for marco in ("5m", "1h"):
            d = cliente.get(f"/api/ajustes/notificaciones/{marco}").json()
            self.assertEqual({k: d["marco_valores"][k] for k in propias}, propias)
            self.assertEqual(d["generales"]["ntfy_pos_sectores"], ["Energía"])
        foto = motor_estado.leer_foto_config()
        self.assertEqual(foto["tickers_permitidos_vivo"], ["MSFT", "NVDA", "XOM"])
        self.assertEqual(foto["params"]["ntfy_mov_sectores"], ["Servicios públicos"])
        # Retrospectiva: se recuerda con el Replay.
        r = cliente.put("/api/replay/estado", json={"grabar_retro_alcance": "Por sector", "grabar_retro_sectores": ["Energía"]}, headers=_H)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["grabar_retro_alcance"], r.json()["grabar_retro_sectores"]), ("Por sector", ["Energía"]))
        # La dirección de cada grabación va por su lado; la del pasado empieza con la que había para las dos.
        self.assertEqual(config_persistencia.configuracion_desde_mapa({"grabar_direccion": "Compras"})["grabar_retro_direccion"], "Compras")
        r = cliente.put("/api/replay/estado", json={"grabar_retro_direccion": "Ventas"}, headers=_H)
        self.assertEqual(r.json()["grabar_retro_direccion"], "Ventas")
        leida = config_persistencia.cargar_configuracion()
        self.assertEqual((leida["grabar_direccion"], leida["grabar_retro_direccion"]), ("Ambos", "Ventas"))
        self.assertEqual(motor_estado.leer_foto_config()["params"].get("grabar_direccion", "Ambos"), "Ambos")
        for malo in ("Energía", ["a,b"], [3]):
            self.assertEqual(cliente.put("/api/ajustes", json={"compartidos": {"grabar_vivo_sectores": malo}}, headers=_H).status_code, 422, malo)


if __name__ == "__main__":
    unittest.main()
