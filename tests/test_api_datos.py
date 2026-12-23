"""Exportar e importar toda la información entre dos instancias temporales (`/api/datos`)."""
from __future__ import annotations

import copy
import csv
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote

import pandas as pd
from fastapi.testclient import TestClient

from api.main import app
from nucleo import config_persistencia, exportar_importar, historial_notificaciones, motor_estado, ticker_cache_disco
from nucleo.presets_manager import PresetManager
from positions_manager import PositionManager
from signal_history import COLUMNAS_HISTORIAL, SignalHistoryManager

_ORIGEN = {"Origin": "http://127.0.0.1:8600"}
TEMA_A, TEMA_B = "tema-secreto-de-a", "tema-secreto-de-b"


def _entorno(base: Path) -> dict[str, str]:
    base.mkdir(parents=True, exist_ok=True)
    return {
        "TRADING_CONFIG_CSV": str(base / "user_config.csv"),
        "TRADING_SIGNALS_CSV": str(base / "senales.csv"),
        "TRADING_DB_PATH": str(base / "senales.db"),
        "TRADING_MOTOR_DIR": str(base / "motor"),
        "TRADING_NTFY_DIR": str(base / "ntfy"),
        "TRADING_POSITIONS_JSON": str(base / "posiciones.json"),
        "TRADING_PRESETS_JSON": str(base / "presets.json"),
        "TRADING_TICKER_CACHE_JSON": str(base / "cache.json"),
    }


def _pos(pid: str, **extra) -> dict:
    return {
        "id": pid, "ticker": "NVDA", "direccion": "LONG", "estado": "ABIERTA", "cantidad": 10, "precio_entrada": 100.0,
        "sl": 95.0, "tp": 110.0, "entrada_ts": "2026-12-01T10:00:00-05:00", "nota": "mi nota, con «comillas»\ny salto", **extra,
    }  # fmt: skip


def _cerrada(pid: str, **extra) -> dict:
    return _pos(
        pid, estado="CERRADA", salida_ts="2026-12-02T11:00:00-05:00", precio_salida=105.0, motivo_cierre="TP",
        pnl_usd_realizado=50.0, pnl_pct_realizado=5.0, capital_cierre={"antes": 30000.0, "ts": "2026-12-02T11:00:00-05:00"}, **extra,
    )  # fmt: skip


def _senal(sid: str, ticker: str = "AAPL", **extra) -> dict:
    return {
        **dict.fromkeys(COLUMNAS_HISTORIAL, ""), "id": sid, "fecha_ny": "2026-12-01", "hora_ny": "10:05", "ticker": ticker,
        "marco": "5m", "veredicto": "COMPRA", "origen": "En vivo", "precio_senal": 100.5, "nota": "=nota", **extra,
    }  # fmt: skip


class TestApiDatos(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.client = TestClient(app)
        p = patch.object(exportar_importar, "_DESHACER", None)
        p.start()
        self.addCleanup(p.stop)
        # Nada de red: ni avisos ni descargas de velas.
        for ruta in ("nucleo.ntfy_transporte.requests.post", "nucleo.ciclo_vivo.publicar_velas_silencioso"):
            q = patch(ruta)
            q.start()
            self.addCleanup(q.stop)

    def en(self, nombre: str):
        return patch.dict(os.environ, _entorno(self.base / nombre))

    def _llenar_a(self) -> str:
        with self.en("a"):
            cfg = config_persistencia.cargar_configuracion()
            cfg.update(
                ntfy_tema=TEMA_A, capital=31234.5, ratio_rr=3.5, tickers=["NVDA", "AAPL", "ORCL"], favoritos_ejecucion=["ORCL"],
                modo_replay=True, replay_ts_iso="2026-11-01T10:00:00-05:00", marco="1h",
                perfil_avanzado={"avanzados": {"5m": {"umbral_veredicto": 6.5}}, "ntfy_tema": TEMA_A},
                alertas_precio_activas=[
                    {"id": "al1", "ticker": "NVDA", "condicion": ">=", "precio_objetivo": 200.0},
                    {"id": "al2", "ticker": "AAPL", "condicion": "<=", "precio_objetivo": 90.0},
                ],
                eventos_macro=[
                    {"activo": True, "fecha": "2026-12-30", "hora_ny": "14:00", "evento": "Mi evento", "impacto": "ALTO", "activos": "TODOS"},
                    {"activo": True, "fecha": "2026-12-31", "hora_ny": "08:30", "evento": "De la app", "auto_id": "x1"},
                ],
            )  # fmt: skip
            config_persistencia.guardar_configuracion(cfg)
            PositionManager.guardar_posiciones(
                [
                    _pos("p1", cantidad=6),
                    _cerrada("p1v", cantidad=4, es_parcial=True, posicion_origen_id="p1"),
                    _cerrada("p2", ticker="AAPL"),
                ]
            )
            PresetManager._escribir_presets(
                {"Scalp": {"secciones": ["umbral", "ntfy"], "datos": {"umbral_veredicto": 6.0, "ntfy_tema": TEMA_A}, "actualizado_en": "x"}}
            )
            SignalHistoryManager.guardar_historial(pd.DataFrame([_senal("s1"), _senal("s2", "NVDA", operada=True)]))
            historial_notificaciones.registrar("Señales nuevas en 5m", "NVDA COMPRA", "movil")
            ticker_cache_disco.guardar_lista_ui_en_disco("grafico", ["ORCL"], activo="ORCL")
            r = self.client.get("/api/datos/exportar")
        self.assertEqual(r.status_code, 200)
        self.assertIn("warren_", r.headers["content-disposition"])
        return r.content.decode("utf-8")

    def _preparar_b(self) -> None:
        cfg = config_persistencia.cargar_configuracion()
        cfg.update(ntfy_tema=TEMA_B, capital=10000.0, tickers=["SPY"])
        config_persistencia.guardar_configuracion(cfg)
        motor_estado.guardar_foto_config({"params": config_persistencia.cargar_configuracion(), "estado_ui": {}})

    def _analizar(self, texto: str) -> dict:
        r = self.client.post("/api/datos/analizar", json={"contenido": texto}, headers=_ORIGEN)
        self.assertEqual(r.status_code, 200, r.text)
        return {s["id"]: s for s in r.json()["secciones"]}

    def _importar(self, texto: str, secciones=tuple(exportar_importar.SECCIONES), modo: str = "reemplazar") -> dict:
        cuerpo = {"contenido": texto, "secciones": list(secciones), "modo_activos": modo}
        r = self.client.post("/api/datos/importar", json=cuerpo, headers=_ORIGEN)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    @staticmethod
    def _estado() -> dict:
        return copy.deepcopy(
            {
                "cfg": config_persistencia.cargar_configuracion(),
                "pos": PositionManager.cargar_posiciones(),
                "chu": PresetManager.cargar_presets(),
                "sen": SignalHistoryManager.cargar_historial()["id"].tolist(),
                "avi": historial_notificaciones.exportar(),
                "lis": ticker_cache_disco._leer_payload_cache_disco().get("listas_ui") or {},
            }
        )

    def test_ida_y_vuelta_completa_y_deshacer(self):
        texto = self._llenar_a()
        self.assertNotIn(TEMA_A, texto)
        self.assertNotIn("replay_ts_iso", texto)
        self.assertNotIn("De la app", texto)
        with self.en("a"):
            # En la misma instancia no hay nada que traer.
            self.assertEqual([s["id"] for s in self._analizar(texto).values() if s["cambia"]], [])
            origen = self._estado()
        with self.en("b"):
            self._preparar_b()
            antes = self._estado()
            resumen = self._analizar(texto)
            self.assertEqual(self._estado(), antes)  # analizar no escribe
            self.assertEqual(set(resumen), set(exportar_importar.SECCIONES))
            self.assertTrue(all(s["cambia"] for s in resumen.values()))
            self.assertEqual(resumen["capital"]["detalle"], "Pasa de $10,000.00 a $31,234.50")
            self.assertEqual(resumen["activos"]["detalle"], "Activos: entran 3 y salen 1 · Favoritos: entran 1")

            r = self._importar(texto)
            self.assertTrue(r["puede_deshacer"])
            tras = self._estado()
            self.assertEqual(tras["pos"], origen["pos"])
            self.assertEqual(tras["sen"], ["s1", "s2"])
            self.assertEqual(tras["avi"], origen["avi"])
            self.assertEqual(tras["lis"], origen["lis"])
            self.assertEqual(tras["chu"]["Scalp"]["datos"], {"umbral_veredicto": 6.0})
            cfg = tras["cfg"]
            self.assertEqual((cfg["capital"], cfg["ratio_rr"], cfg["marco"]), (31234.5, 3.5, "1h"))
            self.assertEqual((cfg["tickers"], cfg["favoritos_ejecucion"]), (["NVDA", "AAPL", "ORCL"], ["ORCL"]))
            self.assertEqual(cfg["ntfy_tema"], TEMA_B)
            self.assertFalse(cfg["modo_replay"])
            self.assertEqual({a["id"] for a in cfg["alertas_precio_activas"]}, {"al1", "al2"})
            self.assertIn("Mi evento", [e["evento"] for e in cfg["eventos_macro"]])
            foto = motor_estado.leer_foto_config()["params"]
            self.assertEqual((foto["ratio_rr"], foto["tickers"], foto["ntfy_tema"]), (3.5, cfg["tickers"], TEMA_B))
            # Los avisos importados no salen como nuevos ni cuentan para el límite diario del móvil.
            self.assertEqual(historial_notificaciones.resumen()["nuevas"], 0)
            self.assertEqual(historial_notificaciones.listar_desde(0), [])
            self.assertEqual(historial_notificaciones.enviadas_movil_hoy(), 0)

            # Repetirlo no duplica nada.
            self.assertEqual([s["id"] for s in self._analizar(texto).values() if s["cambia"]], [])

            self.assertEqual(self.client.post("/api/datos/deshacer", headers=_ORIGEN).status_code, 200)
            self.assertEqual(self._estado(), antes)
            self.assertEqual(self.client.post("/api/datos/deshacer", headers=_ORIGEN).status_code, 422)

    def test_exporta_solo_las_partes_elegidas(self):
        entero = self._llenar_a()
        with self.en("a"):
            partes = {p["id"]: p for p in self.client.get("/api/datos/partes").json()["secciones"]}
            self.assertEqual(set(partes), set(exportar_importar.SECCIONES))
            self.assertEqual((partes["operaciones"]["detalle"], partes["senales"]["detalle"]), ("1 operación", "2 señales"))
            self.assertEqual((partes["activos"]["detalle"], partes["ajustes"]["detalle"]), ("3 activos", ""))
            # Entre todas suman el archivo entero, salvo la cabecera y las 2 filas de identificación.
            self.assertLess(abs(len(entero.encode()) - sum(p["bytes"] for p in partes.values())), 120)
            r = self.client.get("/api/datos/exportar", params={"secciones": ["operaciones", "capital"]})
            self.assertEqual(self.client.get("/api/datos/exportar", params={"secciones": "x"}).status_code, 422)
            propuesto = self.client.get("/api/datos/partes").json()["nombre"]
            for escrito, sale in (
                ("mi cuenta 25k", "mi cuenta 25k.csv"),
                ("año.CSV", "año.csv"),
                ('../a/b:"c"\r\nX: 1', "abcX 1.csv"),
                ("  ", f"{propuesto}.csv"),
            ):
                cab = self.client.get("/api/datos/exportar", params={"secciones": "capital", "nombre": escrito}).headers
                self.assertEqual(unquote(cab["content-disposition"].split("UTF-8''")[1]), sale)
        with self.en("b"):
            self._preparar_b()
            self.assertEqual(list(self._analizar(r.content.decode("utf-8"))), ["operaciones", "capital"])
            # La abierta viaja con sus ventas parciales.
            self._importar(r.content.decode("utf-8"))
            self.assertEqual([p["id"] for p in PositionManager.cargar_posiciones()], ["p1", "p1v"])

    def test_solo_trae_lo_elegido_y_conserva_lo_de_aqui(self):
        texto = self._llenar_a()
        with self.en("b"):
            self._preparar_b()
            PositionManager.guardar_posiciones([_cerrada("mia", ticker="SPY")])
            SignalHistoryManager.guardar_historial(pd.DataFrame([_senal("otro_id"), _senal("s9", "SPY")]))
            PresetManager._escribir_presets({"Scalp": {"secciones": ["umbral"], "datos": {"umbral_veredicto": 9.0}, "actualizado_en": ""}})
            cfg = config_persistencia.cargar_configuracion()
            self._importar(texto, ["diario", "senales", "chunckies"])
            self.assertEqual([p["id"] for p in PositionManager.cargar_posiciones()], ["mia", "p2"])
            # s1 ya estaba grabada aquí con otro id.
            self.assertEqual(SignalHistoryManager.cargar_historial()["id"].tolist(), ["otro_id", "s9", "s2"])
            chu = PresetManager.cargar_presets()
            self.assertEqual(chu["Scalp"]["datos"], {"umbral_veredicto": 9.0})
            self.assertEqual(chu["Scalp (importado)"]["datos"], {"umbral_veredicto": 6.0})
            # Ni el capital ni ningún otro ajuste se mueven.
            self.assertEqual(config_persistencia.cargar_configuracion(), cfg)
            self.assertFalse(self._analizar(texto)["chunckies"]["cambia"])

    def test_activos_se_anaden_sin_quitar_los_de_aqui(self):
        texto = self._llenar_a()
        with self.en("b"):
            self._preparar_b()
            cfg = config_persistencia.cargar_configuracion()
            cfg.update(tickers=["SPY", "AAPL"], favoritos_ejecucion=["SPY"])
            config_persistencia.guardar_configuracion(cfg)
            ticker_cache_disco.guardar_lista_ui_en_disco("grafico", ["SPY"], activo="SPY")
            antes = self._estado()
            modos = self._analizar(texto)["activos"]["modos"]
            self.assertEqual(modos["anadir"]["detalle"], "Activos: entran 2 · Favoritos: entran 1")
            self.assertEqual(modos["reemplazar"]["detalle"], "Activos: entran 2 y salen 1 · Favoritos: entran 1 y salen 1")
            self._importar(texto, ["activos"], modo="anadir")
            tras = self._estado()
            self.assertEqual(tras["cfg"]["tickers"], ["SPY", "AAPL", "NVDA", "ORCL"])
            self.assertEqual(tras["cfg"]["favoritos_ejecucion"], ["SPY", "ORCL"])
            self.assertEqual(tras["lis"]["grafico"], {"tickers": ["SPY", "ORCL"], "activo": "SPY"})
            modos = self._analizar(texto)["activos"]["modos"]
            self.assertEqual((modos["anadir"]["cambia"], modos["reemplazar"]["cambia"]), (False, True))
            self.client.post("/api/datos/deshacer", headers=_ORIGEN)
            self.assertEqual(self._estado(), antes)

    def test_operacion_posterior_se_pone_al_dia_y_la_anterior_no(self):
        texto = self._llenar_a()
        with self.en("b"):
            self._preparar_b()
            # Aquí sigue la operación p1 como estaba antes de vender 4.
            PositionManager.guardar_posiciones([_pos("p1")])
            self.assertIn("1 se pone al día", self._analizar(texto)["operaciones"]["detalle"])
            self._importar(texto, ["operaciones"])
            self.assertEqual({p["id"]: p["cantidad"] for p in PositionManager.cargar_posiciones()}, {"p1": 6.0, "p1v": 4.0})
            # Si aquí ya se cerró, el archivo (más viejo) no la reabre.
            PositionManager.guardar_posiciones([_cerrada("p1", cantidad=6), *PositionManager.cargar_posiciones()[1:]])
            self.assertFalse(self._analizar(texto)["operaciones"]["cambia"])
            # Y deshacer respeta lo que cambió después de importar.
            self.client.post("/api/datos/deshacer", headers=_ORIGEN)
            self.assertEqual(PositionManager.cargar_posiciones()[0]["estado"], "CERRADA")

    def test_alerta_ya_alcanzada_no_se_activa(self):
        texto = self._llenar_a()
        with self.en("b"):
            self._preparar_b()
            with patch("nucleo.ajustes_alertas.obtener_ultimo_precio", side_effect=lambda _p, t: {"NVDA": 210.0}.get(t)):
                self._importar(texto, ["alertas"])
            cfg = config_persistencia.cargar_configuracion()
            self.assertEqual([a["id"] for a in cfg["alertas_precio_activas"]], ["al2"])
            self.assertEqual([a["id"] for a in cfg["alertas_precio_disparadas"]], ["al1"])

    def test_archivos_malos_no_cambian_nada(self):
        texto = self._llenar_a()
        with self.en("b"):
            self._preparar_b()
            antes = self._estado()

            def falla(contenido: str, **kw) -> int:
                cuerpo = {"contenido": contenido, "secciones": list(exportar_importar.SECCIONES)}
                return self.client.post("/api/datos/importar", json=cuerpo, headers=kw.get("headers", _ORIGEN)).status_code

            filas = list(csv.reader(io.StringIO(texto.lstrip("\ufeff"))))

            def con(seccion: str, clave: str, valor: str) -> str:
                f = io.StringIO()
                csv.writer(f).writerows([[s, k, valor if (s, k) == (seccion, clave) else v] for s, k, v in filas])
                return f.getvalue()

            self.assertEqual(falla("hola"), 422)
            self.assertEqual(falla("parametro,valor\ncapital,1\n"), 422)
            self.assertEqual(falla(con("warren", "version", "99")), 422)
            self.assertEqual(falla(con("ajuste", "mult_atr_sl", "abc")), 422)
            self.assertEqual(falla(con("ajuste", "mult_atr_sl", "nan")), 422)
            self.assertEqual(falla(texto, headers={"Origin": "https://otra-web.com"}), 403)
            self.assertEqual(self._estado(), antes)
            # Filas sueltas dañadas se saltan; el capital imposible no se ofrece.
            roto = con("posicion", "p2", json.dumps({**_cerrada("p2"), "salida_ts": "ayer"}))
            self.assertNotIn("diario", self._analizar(roto))
            self.assertNotIn("capital", self._analizar(con("capital", "capital", "-5")))
            # Guardado desde Excel con punto y coma.
            f = io.StringIO()
            csv.writer(f, delimiter=";").writerows(filas)
            self.assertTrue(self._analizar(f.getvalue())["diario"]["cambia"])


if __name__ == "__main__":
    unittest.main()
