"""Exportar e importar toda la información entre dos instancias temporales (`/api/datos`)."""
from __future__ import annotations

import copy
import csv
from datetime import datetime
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
from api.rutas import replay as rutas_replay
from nucleo import capital_cuenta, capturas_portafolio, config_persistencia, exportar_importar, historial_notificaciones, ia_historial, motor_estado, ticker_cache_disco
from nucleo.presets_manager import PresetManager
from positions_manager import PositionManager
from signal_history import COLUMNAS_HISTORIAL, SignalHistoryManager

_ANALISIS = {
    "creado": 1798650000.5, "tipo": "entrada", "ticker": "NVDA", "marco": "5m", "direccion": "LONG", "motivo": "", "a_fondo": 0, "firma": "f",
    "respuesta": {"conclusion": "a_favor", "resumen": "r", "razones": ["a"]}, "datos": {"x": 1}, "seguimiento": {"precio": 100.0}, "modelo": "m", "coste": 0.03,
}  # fmt: skip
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


_CAPTURA = {
    "marco": "4h", "direccion": "Solo compras", "max_por_sector": 1, "incluir_indices": False,
    "filas": [{"Ticker": "NVDA", "Sector": "Tecnología", "Veredicto": "COMPRA", "Confluencia": 6.0, "Precio": 100.0, "Riesgo $": 10.0}],
    "gestion": {"capital": 1000.0, "riesgo_pct": 1.0, "ratio_rr": 2.0, "riesgo_total": 10.0, "riesgo_pct_cuenta": 1.0, "inversion_total": 200.0},
}  # fmt: skip


class TestApiDatos(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.client = TestClient(app)
        # Nada de red: ni avisos, ni precios, ni descargas de velas.
        self.precios = {"NVDA": 150.0, "AAPL": 150.0}
        y = patch("api.rutas.datos._precio_hoy", side_effect=lambda t: self.precios.get(t))
        y.start()
        self.addCleanup(y.stop)
        for ruta in (
            "nucleo.ntfy_transporte.requests.post",
            "nucleo.ciclo_vivo.publicar_velas_silencioso",
            "nucleo.market_service._descargar_diario_ref_yf_puro",
        ):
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
            ia_historial.guardar(**_ANALISIS)
            capturas_portafolio.guardar(_CAPTURA)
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
        self.propuesto = r.json()["capital"]
        return {s["id"]: s for s in r.json()["secciones"]}

    def _importar(self, texto: str, secciones=tuple(exportar_importar.SECCIONES), modo: str = "reemplazar", sumar: bool = False, modo_fav: str = "") -> dict:
        cuerpo = {"contenido": texto, "secciones": list(secciones), "modo_activos": modo, "modo_favoritos": modo_fav or modo, "sumar_capital": sumar}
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
                "ia": ia_historial.exportar(),
                "cap": capturas_portafolio.listar(),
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
            self.assertEqual(resumen["activos"]["detalle"], "Entran 3 y sale 1")
            self.assertEqual(resumen["favoritos"]["detalle"], "Entra 1")

            r = self._importar(texto)
            self.assertTrue(r["deshacer"]["partes"].startswith("Posiciones abiertas, Diario de operaciones cerradas, Capital"))
            # Se guarda en disco: sigue ahí al reiniciar la app.
            self.assertEqual(self.client.get("/api/datos/deshacer").json()["deshacer"], r["deshacer"])
            self.assertTrue((Path(os.environ["TRADING_MOTOR_DIR"]) / "importacion_deshacer.json").is_file())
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

    def test_historial_de_la_ia(self):
        with self.en("a"):
            ia_historial.guardar(**_ANALISIS)
            texto = exportar_importar.exportar(["ia"])
        danado = texto + 'analisis_ia,x,"{""tipo"": ""entrada"", ""creado"": 1}"\n'
        with self.en("b"):
            mio = ia_historial.guardar(**{**_ANALISIS, "ticker": "AAPL", "creado": _ANALISIS["creado"] + 60})
            self.assertIn("1 dato", exportar_importar.analizar(danado)["aviso"])
            self._importar(danado, ["ia"])
            filas, total = ia_historial.listar()
            # El importado es más viejo: va detrás aunque llegó después, y no cuenta como gasto.
            self.assertEqual(([f["ticker"] for f in filas], total), (["AAPL", "NVDA"], 2))
            self.assertEqual([f["ticker"] for f in ia_historial.listar(antes_de=mio)[0]], ["NVDA"])
            self.assertEqual(ia_historial.gastado_mes(""), 0.0)
            self.assertFalse(self._analizar(texto)["ia"]["cambia"])
            exportar_importar.deshacer()
            self.assertEqual([f["ticker"] for f in ia_historial.exportar()], ["AAPL"])
            # Si preguntaste después en el importado, deshacer lo deja.
            self._importar(texto, ["ia"])
            ia_historial.anadir_dialogo(ia_historial.listar("NVDA")[0][0]["id"], "¿?", "r", 0.01)
            self.assertIn("es distinto aquí (NVDA)", self._analizar(texto)["ia"]["detalle"])
            exportar_importar.deshacer()
            self.assertEqual(ia_historial.listar()[1], 2)

    def test_exporta_solo_las_partes_elegidas(self):
        entero = self._llenar_a()
        with self.en("a"):
            partes = {p["id"]: p for p in self.client.get("/api/datos/partes").json()["secciones"]}
            self.assertEqual(set(partes), set(exportar_importar.SECCIONES))
            self.assertEqual((partes["operaciones"]["detalle"], partes["senales"]["detalle"]), ("1 operación", "2 señales"))
            self.assertEqual((partes["activos"]["detalle"], partes["ajustes"]["detalle"]), ("3 activos", ""))
            self.assertEqual(partes["favoritos"]["detalle"], "1 favorito")
            # Entre todas suman el archivo entero, salvo la cabecera y las 2 filas de identificación.
            self.assertLess(abs(len(entero.encode()) - sum(p["bytes"] for p in partes.values())), 120)
            r = self.client.get("/api/datos/exportar", params={"secciones": ["operaciones", "capital"]})
            self.assertEqual(self.client.get("/api/datos/exportar", params={"secciones": "x"}).status_code, 422)
            formato = r"warren_\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d"
            self.assertRegex(self.client.get("/api/datos/partes").json()["nombre"], f"^{formato}$")
            for escrito, sale in (
                ("mi cuenta 25k", r"mi cuenta 25k\.csv"),
                ("año.CSV", r"año\.csv"),
                ('../a/b:"c"\r\nX: 1', r"abcX 1\.csv"),
                ("  ", rf"{formato}\.csv"),
            ):
                cab = self.client.get("/api/datos/exportar", params={"secciones": "capital", "nombre": escrito}).headers
                self.assertRegex(unquote(cab["content-disposition"].split("UTF-8''")[1]), f"^{sale}$")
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
            partes = self._analizar(texto)
            detalles = lambda modos: [modos[m]["detalle"] for m in ("anadir", "reemplazar")]  # noqa: E731
            self.assertEqual(detalles(partes["activos"]["modos"]), ["Entran 2", "Entran 2 y sale 1"])
            self.assertEqual(detalles(partes["favoritos"]["con_activos"]["anadir"]), ["Entra 1", "Entra 1 y sale 1"])
            self._importar(texto, ["activos", "favoritos"], modo="anadir")
            tras = self._estado()
            self.assertEqual(tras["cfg"]["tickers"], ["SPY", "AAPL", "NVDA", "ORCL"])
            self.assertEqual(tras["cfg"]["favoritos_ejecucion"], ["SPY", "ORCL"])
            self.assertEqual(tras["lis"]["grafico"], {"tickers": ["SPY", "ORCL"], "activo": "SPY"})
            modos = self._analizar(texto)["activos"]["modos"]
            self.assertEqual((modos["anadir"]["cambia"], modos["reemplazar"]["cambia"]), (False, True))
            self.client.post("/api/datos/deshacer", headers=_ORIGEN)
            self.assertEqual(self._estado(), antes)

    def test_activos_y_favoritos_van_cada_uno_por_su_lado(self):
        self._llenar_a()
        with self.en("a"):
            self._cfg(favoritos_ejecucion=["ORCL", "AAPL"])
            texto = self._exportar("activos", "favoritos")
            solo_act, solo_fav = self._exportar("activos"), self._exportar("favoritos")
        listas = lambda: tuple(config_persistencia.cargar_configuracion()[k] for k in ("tickers", "favoritos_ejecucion"))  # noqa: E731
        with self.en("b"):
            self._preparar_b()
            self._cfg(tickers=["SPY", "AAPL", "QQQ"], favoritos_ejecucion=["SPY", "QQQ"])
            antes = self._estado()
            self.assertEqual((list(self._analizar(solo_act)), list(self._analizar(solo_fav))), (["activos"], ["favoritos"]))
            partes = self._analizar(texto)
            self.assertEqual(partes["favoritos"]["modos"]["anadir"]["detalle"], "Entra 1 · 1 no está en tu Radar")
            self.assertEqual(partes["favoritos"]["modos"]["reemplazar"]["detalle"], "Entra 1 y salen 2 · 1 no está en tu Radar")
            self.assertEqual(partes["activos"]["modos"]["anadir"]["sin_favoritos"], "")
            self.assertEqual(partes["activos"]["modos"]["reemplazar"]["sin_favoritos"], "2 dejan de ser favoritos")
            spy, mios, suyos = ["SPY", "QQQ"], ["SPY", "AAPL", "QQQ"], ["NVDA", "AAPL", "ORCL"]
            for elegidas, modo, modo_fav, sale in (
                # Solo una de las dos: la otra no se toca, salvo el favorito que se queda sin su activo.
                (["activos"], "anadir", "", ([*mios, "NVDA", "ORCL"], spy)),
                (["activos"], "reemplazar", "", (suyos, [])),
                (["favoritos"], "", "anadir", (mios, [*spy, "AAPL"])),
                (["favoritos"], "", "reemplazar", (mios, ["AAPL"])),
                # Las dos, cada una a su manera.
                (["activos", "favoritos"], "anadir", "reemplazar", ([*mios, "NVDA", "ORCL"], ["ORCL", "AAPL"])),
                (["activos", "favoritos"], "reemplazar", "anadir", (suyos, ["ORCL", "AAPL"])),
            ):
                with self.subTest(elegidas=elegidas, modo=modo, modo_fav=modo_fav):
                    self._importar(texto, elegidas, modo=modo or "anadir", modo_fav=modo_fav)
                    self.assertEqual(listas(), sale)
                    self._deshacer()
                    self.assertEqual(self._estado(), antes)
            # Marcar como favorito uno que llegó y deshacer: se va del todo.
            self._importar(solo_act, ["activos"], modo="anadir")
            self._cfg(favoritos_ejecucion=["SPY", "NVDA"])
            self._deshacer()
            self.assertEqual(listas(), (mios, ["SPY"]))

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

    def test_alerta_sin_precio_o_ya_alcanzada_no_avisa_al_importar(self):
        texto = self._llenar_a()
        with self.en("b"):
            self._preparar_b()
            self.precios = {"NVDA": 210.0}  # AAPL: sin velas aquí y Yahoo no contesta
            r = self._importar(texto, ["alertas"])
            self.assertIn("1 alerta quedó sin activar", r["mensaje"])
            cfg = config_persistencia.cargar_configuracion()
            self.assertEqual(cfg["alertas_precio_activas"], [])
            self.assertEqual({a["id"]: bool(a["disparada_en"]) for a in cfg["alertas_precio_disparadas"]}, {"al1": True, "al2": False})
        with self.en("c"):
            self._preparar_b()
            self.precios = {"NVDA": 150.0, "AAPL": 150.0}
            self._importar(texto, ["alertas"])
            # Se vigilan desde ahora: no cuenta un toque de antes de importar.
            hoy = str(pd.Timestamp.now(tz="America/New_York").date())
            activas = config_persistencia.cargar_configuracion()["alertas_precio_activas"]
            self.assertEqual([a["creada_en"][:10] for a in activas], [hoy, hoy])

    def _exportar(self, *secciones: str) -> str:
        return self.client.get("/api/datos/exportar", params={"secciones": secciones}).content.decode("utf-8")

    @staticmethod
    def _cfg(**cambios) -> None:
        cfg = config_persistencia.cargar_configuracion()
        cfg.update(cambios)
        config_persistencia.guardar_configuracion(cfg)

    def _put(self, ruta: str, cuerpo: dict, metodo: str = "put") -> dict:
        r = getattr(self.client, metodo)(ruta, json=cuerpo, headers=_ORIGEN)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def _deshacer(self) -> str:
        r = self.client.post("/api/datos/deshacer", headers=_ORIGEN)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["mensaje"]

    def test_los_filtros_de_los_mapas_de_calor_de_antes_pasan_a_su_menu(self):
        viejos = {
            "filtro_filas_modo": "Por sector", "filtro_filas_sectores": ["Energía"], "filtro_filas_especificos": ["NVDA"],
            "hm_subconjuntos_estados": [["LONG_ALCISTA"], ["NEUTRAL", "LONG_ALCISTA"]], "hm_orden_metricas": "Menor cantidad de métricas en gris",
        }  # fmt: skip
        menu = {
            "ord": [{"col": "Gris", "asc": True}],
            "flt": [{"col": "Sector", "op": "es", "val": ["Energía"]}, {"col": "Combinacion", "op": "es", "val": ["Solo verde", "Verde + gris"]}],
        }  # fmt: skip
        vacio = {"ord": [], "flt": []}
        with self.en("a"):
            self._cfg(**viejos)
            with open(config_persistencia.ruta_csv(), encoding="utf-8", newline="") as fh:
                filas = [f for f in csv.reader(fh) if f[0] != "tc_mapas_calor"]
            with open(config_persistencia.ruta_csv(), "w", encoding="utf-8", newline="") as fh:
                csv.writer(fh).writerows(filas)  # Como lo dejó la versión anterior.
            self.assertEqual(config_persistencia.cargar_configuracion()["tc_mapas_calor"], menu)
            PresetManager._escribir_presets({"Mapas": {"secciones": ["filtros_hm"], "datos": viejos, "actualizado_en": ""}})
            self.assertEqual(PresetManager.cargar_presets()["Mapas"]["datos"], {"tc_mapas_calor": menu})
            self.assertEqual(PresetManager.componer_presets(["Mapas"])[0], {"tc_mapas_calor": menu})
            # Un archivo exportado con la versión anterior.
            texto = "\n".join(x for x in self._exportar("ajustes").splitlines() if "tc_mapas_calor" not in x)
            texto += "\n" + self._fila_csv("chunckie", "Mapas", {"secciones": ["filtros_hm"], "datos": viejos})
        with self.en("b"):
            self._cfg(tc_mapas_calor={"ord": [], "flt": [{"col": "Favorito", "op": "es", "val": ["Sí"]}]})
            self._importar(texto, ("ajustes", "chunckies"))
            self.assertEqual(config_persistencia.cargar_configuracion()["tc_mapas_calor"], menu)
            self.assertEqual(PresetManager.cargar_presets()["Mapas"]["datos"], {"tc_mapas_calor": menu})
            # Con el menú ya guardado mandan sus reglas, aunque queden los de antes.
            self._cfg(tc_mapas_calor=vacio)
            self.assertEqual(config_persistencia.cargar_configuracion()["tc_mapas_calor"], vacio)

    def test_las_vistas_de_antes_pasan_a_columnas(self):
        vistas = {"ticker": True, "contexto": True, "mtf": False, "estructura": True, "gestion_riesgo": True, "volumen": True,
                  "veredicto": True, "metricas": True, "ocultar_cuadro_ejecucion": True, "ocultar_favoritos": False}  # fmt: skip
        sale = {"ocultas": ["MTF_Corto", "MTF_Largo"], "plegadas": ["cuadro"]}
        ruta = config_persistencia.ruta_csv
        with self.en("a"):
            self._cfg(ratio_rr=3.0)
            with open(ruta(), encoding="utf-8", newline="") as fh:
                filas = [f for f in csv.reader(fh) if f[0] != "radar_vista"]
            with open(ruta(), "w", encoding="utf-8", newline="") as fh:
                csv.writer(fh).writerows([*filas, ["vistas", json.dumps(vistas)], ["ocultar_favoritos", "False"]])
            self.assertEqual(config_persistencia.cargar_configuracion()["radar_vista"], sale)
            PresetManager._escribir_presets({"V": {"secciones": ["vistas"], "datos": {"vistas": vistas}, "actualizado_en": ""}})
            self.assertEqual(PresetManager.componer_presets(["V"])[0], {"radar_vista": sale})
            # Un archivo exportado con la versión anterior.
            texto = "\n".join(x for x in self._exportar("ajustes").splitlines() if "radar_vista" not in x)
            cortado = texto + "\n" + self._fila_csv("ajuste", "vistas", json.dumps(vistas)[:-4])
            texto += "\n" + self._fila_csv("ajuste", "vistas", vistas) + self._fila_csv("ajuste", "ocultar_favoritos", "False")
            texto += self._fila_csv("chunckie", "V", {"secciones": ["vistas"], "datos": {"vistas": vistas}})
        with self.en("b"):
            self._preparar_b()
            self.assertFalse(self._analizar(cortado)["ajustes"]["cambia"])
            self._importar(texto, ("ajustes", "chunckies"))
            self.assertEqual(config_persistencia.cargar_configuracion()["radar_vista"], sale)
            self.assertEqual(PresetManager.cargar_presets()["V"]["datos"], {"radar_vista": sale})

    @staticmethod
    def _fila_csv(*campos) -> str:
        f = io.StringIO()
        csv.writer(f).writerow([c if isinstance(c, str) else json.dumps(c, ensure_ascii=False) for c in campos])
        return f.getvalue()

    def test_ajustes_cortados_se_rechazan_y_lo_demas_se_puede_traer(self):
        with self.en("a"):
            self._cfg(ratio_rr=4.0, capital=20000.0, config_por_marco={"5m": {"ratio_rr": 4.0}})
            filas = list(csv.reader(io.StringIO(self._exportar("ajustes", "capital").lstrip("\ufeff"))))
        f = io.StringIO()
        csv.writer(f).writerows([[s, k, v[:-3] if k == "config_por_marco" else v] for s, k, v in filas])
        f.write('chunckie,Roto,"{""secciones"": [""umb"\n')
        with self.en("b"):
            self._preparar_b()
            self._cfg(config_por_marco={"1h": {"ratio_rr": 5.0}})
            antes = self._estado()
            r = self.client.post("/api/datos/analizar", json={"contenido": f.getvalue()}, headers=_ORIGEN).json()
            partes = {s["id"]: s for s in r["secciones"]}
            self.assertFalse(partes["ajustes"]["cambia"])
            self.assertIn("dañados", partes["ajustes"]["detalle"])
            self.assertIn("1 dato del archivo está dañado", r["aviso"])
            cuerpo = {"contenido": f.getvalue(), "secciones": ["ajustes", "capital"]}
            self.assertEqual(self.client.post("/api/datos/importar", json=cuerpo, headers=_ORIGEN).status_code, 422)
            self.assertEqual(self._estado(), antes)
            self._importar(f.getvalue(), ["capital"])
            cfg = config_persistencia.cargar_configuracion()
            self.assertEqual((cfg["capital"], cfg["config_por_marco"]), (20000.0, antes["cfg"]["config_por_marco"]))

    def test_deshacer_respeta_lo_hecho_despues(self):
        with self.en("a"):
            self._cfg(capital=30000.0, tickers=["NVDA", "ORCL"], marco="1h", ratio_rr=4.0, premarket_top_n=7)
            self._cfg(config_por_marco={"1h": {"ratio_rr": 4.0}, "5m": {"ratio_rr": 4.5}})
            texto = self._exportar("capital", "activos", "ajustes")
        with self.en("b"):
            self._preparar_b()
            self._cfg(tickers=["SPY", "AAPL"], marco="5m", ratio_rr=2.0, config_por_marco={"5m": {"ratio_rr": 2.0}, "1h": {"ratio_rr": 2.5}})
            PositionManager.guardar_posiciones([_pos("mia")])
            self._importar(texto)
            self.assertEqual(config_persistencia.cargar_configuracion()["capital"], 30000.0)
            # Después: cierra una operación con +$100, añade TSLA, quita ORCL y cambia el objetivo de 1h.
            self._put("/api/posiciones/mia/cerrar", {"precio_salida": 110.0, "motivo_cierre": "TP"}, "post")
            self.assertEqual(config_persistencia.cargar_configuracion()["capital"], 30100.0)
            self._put("/api/ajustes", {"compartidos": {"tickers": ["NVDA", "TSLA"]}})
            self._put("/api/ajustes", {"stop": {"ratio_rr": 6.0}, "marco_stop": "1h"})
            self.assertEqual(self._deshacer(), "↩️ Importación deshecha.")
            cfg = config_persistencia.cargar_configuracion()
            self.assertEqual((cfg["capital"], cfg["tickers"], cfg["marco"]), (10100.0, ["SPY", "AAPL", "TSLA"], "5m"))
            # El marco a la vista vuelve a sus ajustes, 1h conserva lo que se tocó después y los que no tenían ajustes
            # propios (los recibieron al tocar 1h) vuelven a lo que enseñaban antes de importar.
            self.assertEqual(cfg["ratio_rr"], 2.0)
            otros = {"15m": 2.0, "1h": 6.0, "4h": 2.0, "1D": 2.0, "1W": 2.0}
            self.assertEqual({m: v["ratio_rr"] for m, v in cfg["config_por_marco"].items()}, {"5m": 2.0, **otros})
            # Y con lo mismo los evalúa el motor.
            motor = {m: v["params"]["ratio_rr"] for m, v in cfg["eval_por_marco"].items()}
            self.assertEqual({"5m": 2.0, **motor}, {"5m": 2.0, **otros})
            # Y el Diario no ve un ingreso que no existió.
            cerrada = PositionManager.cargar_posiciones()[0]
            self.assertEqual(cerrada["capital_cierre"]["antes"], 10000.0)
            # Si el capital se cambió a mano, se queda y se dice.
            self._importar(texto, ["capital"])
            self._cfg(capital=12345.0)
            self.assertIn("Tu capital se queda", self._deshacer())
            self.assertEqual(config_persistencia.cargar_configuracion()["capital"], 12345.0)

    def test_dice_lo_que_es_distinto_y_no_lo_pisa(self):
        with self.en("a"):
            PositionManager.guardar_posiciones(
                [
                    _pos("p", cantidad=6), _cerrada("v1", cantidad=4, es_parcial=True, posicion_origen_id="p"),
                    _cerrada("c", ticker="AAPL"), _cerrada("i", ticker="SPY"),
                ]
            )  # fmt: skip
            SignalHistoryManager.guardar_historial(pd.DataFrame([_senal("s1", exito_1r="1", evaluada_definitiva=True), _senal("s2", "SPY")]))
            texto = self._exportar("operaciones", "diario", "senales")
        with self.en("b"):
            self._preparar_b()
            PositionManager.guardar_posiciones(
                [
                    _pos("p", cantidad=7), _cerrada("v2", cantidad=3, es_parcial=True, posicion_origen_id="p"),
                    {**_cerrada("c", ticker="AAPL"), "precio_salida": 90.0, "pnl_usd_realizado": -100.0}, _cerrada("i", ticker="SPY"),
                ]
            )  # fmt: skip
            # s2 tiene aquí más que en el archivo: no hay nada que avisar.
            SignalHistoryManager.guardar_historial(pd.DataFrame([_senal("s1"), _senal("s2", "SPY", operada=True)]))
            antes, partes = self._estado(), self._analizar(texto)
            self.assertEqual(partes["operaciones"]["detalle"], "Nada nuevo · 1 es distinta aquí (NVDA): se queda la tuya")
            self.assertEqual(partes["diario"]["detalle"], "Nada nuevo · 1 es distinta aquí (AAPL): se queda la tuya")
            self.assertEqual(partes["senales"]["detalle"], "Nada nuevo · 1 es distinta aquí (AAPL): se queda la tuya")
            self.assertFalse(any(p["cambia"] for p in partes.values()))
            self._importar(texto)
            self.assertEqual(self._estado(), antes)

    def test_cerrada_en_la_otra_suma_al_capital_y_se_deshace(self):
        with self.en("a"):
            self._cfg(capital=30050.0)
            PositionManager.guardar_posiciones([_cerrada("p"), _cerrada("f", ficticia=True), _cerrada("otra", ticker="SPY")])
            texto = self._exportar("diario", "capital")
        with self.en("b"):
            self._preparar_b()
            PositionManager.guardar_posiciones([_pos("p"), _pos("f", ficticia=True)])
            antes = self._estado()
            partes = self._analizar(texto)
            # Aquí no hay cierres que el archivo no cuente: se propone el suyo.
            self.assertEqual((partes["diario"]["suma"], self.propuesto), (100.0, {"actual": 10000.0, "sumar": False}))
            self.assertEqual((partes["capital"]["propuesta"], partes["capital"]["detalle"]), (True, "Pasa de $10,000.00 a $30,050.00"))
            r = self._importar(texto, ["diario"], sumar=True)
            # La que aquí estaba abierta y la nueva; la ficticia no cuenta.
            self.assertIn("💰 Tu capital: $10,100.00", r["mensaje"])
            self.assertEqual(config_persistencia.cargar_configuracion()["capital"], 10100.0)
            por_id = {p["id"]: p for p in PositionManager.cargar_posiciones()}
            self.assertEqual(sorted(por_id[i]["capital_cierre"]["antes"] for i in ("p", "otra")), [10000.0, 10050.0])
            self.assertFalse(self._analizar(texto)["diario"]["cambia"])
            self._deshacer()
            self.assertEqual(self._estado(), antes)
            # Si también se trae el capital, manda el del archivo (ya la cuenta).
            self._importar(texto, ["diario", "capital"])
            self.assertEqual(config_persistencia.cargar_configuracion()["capital"], 30050.0)
            self._deshacer()
            self.assertEqual(self._estado(), antes)

    def test_la_misma_operacion_apuntada_en_las_dos_no_se_duplica(self):
        with self.en("a"):
            PositionManager.guardar_posiciones([_cerrada("a1"), _cerrada("a2"), _cerrada("a3", precio_entrada=101.0), _pos("a4")])
            texto = self._exportar("diario", "operaciones")
        with self.en("b"):
            self._preparar_b()
            PositionManager.guardar_posiciones([_cerrada("b1", entrada_ts="2026-12-01T10:07:00-05:00", nota="a mano"), _pos("b4", sl=90.0)])
            partes = self._analizar(texto)
            self.assertEqual(partes["operaciones"]["detalle"], "Nada nuevo · 1 ya está apuntada aquí (NVDA)")
            self.assertEqual(partes["diario"]["detalle"], "2 nuevas (de 3 en el archivo) · 1 ya está apuntada aquí (NVDA)")
            self._importar(texto)
            # Las dos iguales del archivo son dos compras: solo una estaba ya aquí.
            self.assertEqual([p["id"] for p in PositionManager.cargar_posiciones()], ["b1", "b4", "a2", "a3"])

    def test_el_portafolio_de_una_operacion_no_se_pierde_ni_se_queda_sin_llegar(self):
        with self.en("a"):
            suyo = capturas_portafolio.guardar(_CAPTURA)["id"]
            PositionManager.guardar_posiciones([
                _pos("p1", cantidad=6, portafolio_id=suyo, marco="4h"), _cerrada("p1v", cantidad=4, es_parcial=True, posicion_origen_id="p1", portafolio_id=suyo),
                _pos("p2", ticker="AAPL"), _pos("de_a", ticker="ORCL", portafolio_id=suyo, marco="1D"),
            ])  # fmt: skip
            texto = exportar_importar.exportar(["operaciones", "portafolios"])
        de = lambda: {p["id"]: (p.get("portafolio_id"), p["marco"], p["cantidad"]) for p in PositionManager.cargar_posiciones()}  # noqa: E731
        with self.en("b"):
            mio = capturas_portafolio.guardar(_CAPTURA)["id"]
            # p1, más atrasada y ya de un portafolio de aquí; p2, igual y sin ninguno en los dos; la de ORCL, apuntada a mano aquí.
            PositionManager.guardar_posiciones([
                _pos("p1", portafolio_id=mio, marco="1W"), _pos("p2", ticker="AAPL"), _pos("a_mano", ticker="ORCL", marco="5m", nota="mía"),
            ])  # fmt: skip
            antes = PositionManager.cargar_posiciones()
            self.assertIn("2 se ponen al día", self._analizar(texto)["operaciones"]["detalle"])
            self._importar(texto, ["operaciones", "portafolios"])
            self.assertEqual(de(), {"p1": (mio, "4h", 6.0), "p1v": (mio, "5m", 4.0), "p2": (None, "5m", 10.0), "a_mano": (suyo, "1D", 10.0)})
            self.assertEqual(next(p for p in PositionManager.cargar_posiciones() if p["id"] == "a_mano")["nota"], "mía")
            # Otra vez ya no cambia nada, y al deshacer vuelve como estaba.
            self.assertFalse(self._analizar(texto)["operaciones"]["cambia"])
            self.client.post("/api/datos/deshacer", headers=_ORIGEN)
            self.assertCountEqual(PositionManager.cargar_posiciones(), antes)
        # Si el portafolio ni está aquí ni viene en el archivo, no hay nada que enlazar.
        with self.en("a"):
            solo = exportar_importar.exportar(["operaciones"])
        with self.en("c"):
            PositionManager.guardar_posiciones([_pos("de_a", ticker="ORCL")])
            self.assertNotIn("al día", self._analizar(solo)["operaciones"]["detalle"])

    def test_un_portafolio_llega_con_sus_operaciones_o_como_recien_abierto(self):
        with self.en("a"):
            suyo = capturas_portafolio.guardar({**_CAPTURA, "nombre": "Mío"})["id"]
            capturas_portafolio.cambiar_capital(suyo, 77777.0)
            PositionManager.guardar_posiciones([_pos("p1", portafolio_id=suyo, marco="4h"), _cerrada("c1", portafolio_id=suyo)])
            solo = exportar_importar.exportar(["portafolios"])
            junto = exportar_importar.exportar(["operaciones", "diario", "portafolios"])
            primera = min(pd.Timestamp(p["entrada_ts"]).timestamp() for p in PositionManager.cargar_posiciones())
        # Sin sus operaciones no sale nada del dinero de quien lo tenía.
        self.assertNotIn("77777", solo)
        self.assertNotIn("capital_antes", solo)
        # Sin elegirlas al importar es lo mismo que si no vinieran.
        for nombre, texto in (("b", solo), ("c", junto)):
            with self.en(nombre):
                cfg = config_persistencia.cargar_configuracion()
                cfg["capital"] = 5000.0
                config_persistencia.guardar_configuracion(cfg)
                capturas_portafolio.guardar({**_CAPTURA, "nombre": "mío"})
                antes = datetime.now().timestamp()
                self._importar(texto, ["portafolios"])
                c = next(c for c in capturas_portafolio.listar() if c["id"] == suyo)
                self.assertEqual((c["nombre"], c["capital"], c["filas"][0]["Precio"]), ("Mío 2", 5000.0, 150.0))
                self.assertGreaterEqual(c["creada"], antes)
                self.assertNotIn("capital_antes", c)
                self.assertFalse(exportar_importar.analizar(texto)["secciones"][-1]["cambia"])
        with self.en("d"):
            self._importar(junto, ["operaciones", "diario", "portafolios"])
            c = capturas_portafolio.listar()[0]
            self.assertEqual((c["id"], c["capital"], c["creada"]), (suyo, 77777.0, primera))
            self.assertEqual({p["portafolio_id"] for p in PositionManager.cargar_posiciones()}, {suyo})

    def test_dice_cuantas_operaciones_son_de_los_portafolios(self):
        """Para avisar si se dejan fuera al llevar o traer los portafolios."""
        with self.en("a"):
            suyo = capturas_portafolio.guardar(_CAPTURA)["id"]
            PositionManager.guardar_posiciones([
                _pos("p1", cantidad=6, portafolio_id=suyo), _cerrada("p1v", cantidad=4, es_parcial=True, posicion_origen_id="p1", portafolio_id=suyo),
                _pos("p2", ticker="AAPL"), _pos("p3", ticker="AMD", portafolio_id="borrado"), _pos("p4", ticker="GE", portafolio_id=suyo, ficticia=True),
                _cerrada("c1", ticker="ORCL", portafolio_id=suyo), _cerrada("c2", ticker="MU", portafolio_id=suyo),
            ])  # fmt: skip
            # Con sus ventas parciales es una sola; las de prueba y las de un portafolio borrado no cuentan.
            partes = {p["id"]: p.get("enlazadas") for p in self.client.get("/api/datos/partes").json()["secciones"]}
            self.assertEqual((partes["operaciones"], partes["diario"], partes["portafolios"]), (1, 2, None))
            texto = exportar_importar.exportar(["operaciones", "diario", "portafolios"])
        cuantas = lambda: [self._analizar(texto)[s].get("enlazadas") for s in ("operaciones", "diario")]  # noqa: E731
        with self.en("b"):
            self.assertEqual(cuantas(), [1, 2])
            self._importar(texto, ["diario"])
            self.assertEqual(cuantas(), [1, None])
            # Con los portafolios ya aquí no se vuelven a traer: nada de qué avisar.
            self._importar(texto, ["portafolios"])
            self.assertEqual(cuantas(), [None, None])

    def test_capturas_de_portafolios_se_suman_sin_repetir(self):
        with self.en("a"):
            capturas_portafolio.guardar(_CAPTURA)
            texto = exportar_importar.exportar(["portafolios"])
        danada = texto + 'portafolio,x1,"{""id"": ""x1"", ""creada"": 1, ""filas"": []}"\n'
        with self.en("b"):
            capturas_portafolio.guardar({**_CAPTURA, "marco": "1D"})
            r = exportar_importar.analizar(danada)
            self.assertIn("1 dato del archivo está dañado", r["aviso"])
            self.assertEqual(r["secciones"][0]["detalle"], "1 nueva (de 2 en el archivo)")
            self._importar(danada)
            self.assertEqual(sorted(c["marco"] for c in capturas_portafolio.listar()), ["1D", "4h"])
            self.assertFalse(exportar_importar.analizar(texto)["secciones"][0]["cambia"])
            exportar_importar.deshacer()
            self.assertEqual([c["marco"] for c in capturas_portafolio.listar()], ["1D"])

    def test_exportar_desde_cuando_solo_recorta_senales_y_notificaciones(self):
        hoy = pd.Timestamp(datetime.now(exportar_importar.TZ_NY).date())
        dias = {"hoy": hoy, "mes5": hoy - pd.DateOffset(months=5), "ano2": hoy - pd.DateOffset(years=2)}
        with self.en("a"):
            senales = [_senal(k, fecha_ny=d.strftime("%Y-%m-%d")) for k, d in dias.items()]
            SignalHistoryManager.guardar_historial(pd.DataFrame(senales))
            historial_notificaciones.importar(
                [{"creada": (d + pd.Timedelta(hours=12)).timestamp(), "titulo": k, "mensaje": "m", "canales": "web"} for k, d in dias.items()]
            )
            PositionManager.guardar_posiciones([{**_cerrada("vieja"), "entrada_ts": "2020-01-02T10:00:00-05:00", "salida_ts": "2020-01-02T11:00:00-05:00"}])
            partes = {p["id"]: p for p in self.client.get("/api/datos/partes").json()["secciones"]}
            for periodo, van in (("todo", 3), ("1a", 2), ("3m", 1)):
                r = self.client.get("/api/datos/exportar", params={"periodo": periodo})
                datos = exportar_importar._leer(r.content.decode("utf-8"))
                self.assertEqual([k for k, _ in datos["senal"]], list(dias)[:van])
                self.assertEqual({json.loads(v)["titulo"] for _, v in datos["notificacion"]}, set(list(dias)[:van]))
                # El Diario va siempre entero.
                self.assertEqual([k for k, _ in datos["posicion"]], ["vieja"])
                self.assertTrue(partes["senales"]["periodos"][periodo]["detalle"].startswith(f"{van} señal"))
            pesos = [partes["notificaciones"]["periodos"][p]["bytes"] for p in ("todo", "1a", "3m")]
            self.assertEqual(pesos, sorted(pesos, reverse=True))
            self.assertEqual(partes["notificaciones"]["bytes"], pesos[0])
            self.assertNotIn("periodos", partes["diario"])
            self.assertEqual(self.client.get("/api/datos/exportar", params={"periodo": "x"}).status_code, 422)
            # Sin nada en el periodo, el archivo sale igual.
            SignalHistoryManager.guardar_historial(pd.DataFrame(senales[2:]), permitir_borrar=True)
            r = self.client.get("/api/datos/exportar", params={"secciones": "senales", "periodo": "3m"})
            self.assertNotIn("senal", exportar_importar._leer(r.content.decode("utf-8")))

    def test_guardado_con_excel_sin_emojis_no_duplica_notificaciones(self):
        texto = self._llenar_a()
        with self.en("a"):
            historial_notificaciones.registrar("🎯 Señal: ¿reacción?", "🟢 NVDA ▲", "movil")
            texto = self._exportar("notificaciones").lstrip("\ufeff")
            sin_emojis = texto.encode("cp1252", "replace").decode("cp1252")
            self.assertNotEqual(texto, sin_emojis)
            self.assertFalse(self._analizar(sin_emojis)["notificaciones"]["cambia"])

    def test_importar_en_replay_no_lo_mueve(self):
        texto = self._llenar_a()
        with self.en("b"):
            self._preparar_b()
            self.addCleanup(rutas_replay.reiniciar_estado_replay_memoria)
            self._put("/api/replay/estado", {"modo_replay": True, "replay_ts_iso": "2026-11-03T11:00:00-05:00"})
            antes = rutas_replay.leer_estado_replay_memoria()
            self.assertEqual(antes[:2], (True, "2026-11-03T11:00:00-05:00"))
            self._importar(texto)
            self.assertEqual(rutas_replay.leer_estado_replay_memoria(), antes)
            self.assertFalse(motor_estado.leer_foto_config()["params"]["modo_replay"])
            self.assertEqual({p["id"] for p in PositionManager.cargar_posiciones()}, {"p1", "p1v", "p2"})
            self._deshacer()
            self.assertEqual(rutas_replay.leer_estado_replay_memoria(), antes)

    def test_senales_grabadas_mientras_se_importa_no_se_pierden(self):
        texto = self._llenar_a()
        with self.en("b"):
            self._preparar_b()
            original = exportar_importar._importar_operaciones

            def con_grabacion(*a, **kw):
                # La grabación retrospectiva guarda una señal después de comparar y antes de escribir.
                SignalHistoryManager.guardar_historial(pd.DataFrame([_senal("retro", "SPY")]))
                return original(*a, **kw)

            with patch.object(exportar_importar, "_importar_operaciones", side_effect=con_grabacion):
                self._importar(texto, ["operaciones", "senales"])
            self.assertEqual(SignalHistoryManager.cargar_historial()["id"].tolist(), ["retro", "s1", "s2"])

    def test_cierre_del_motor_mientras_se_importa_manda(self):
        with self.en("a"):
            PositionManager.guardar_posiciones([_pos("p", cantidad=6), _cerrada("v", cantidad=4, es_parcial=True, posicion_origen_id="p")])
            texto = self._exportar("operaciones")
        with self.en("b"):
            self._preparar_b()
            PositionManager.guardar_posiciones([_pos("p")])
            original = exportar_importar._importar_operaciones

            def con_cierre(*a, **kw):
                self._put("/api/posiciones/p/cerrar", {"precio_salida": 95.0, "motivo_cierre": "SL"}, "post")
                return original(*a, **kw)

            with patch.object(exportar_importar, "_importar_operaciones", side_effect=con_cierre):
                self._importar(texto, ["operaciones"])
            self.assertEqual([(p["id"], p["estado"]) for p in PositionManager.cargar_posiciones()], [("p", "CERRADA")])
            self.assertEqual(config_persistencia.cargar_configuracion()["capital"], 9950.0)

    def test_posicion_importada_con_el_stop_tocado_sigue_abierta(self):
        with self.en("a"):
            cond = {"activa": True, "cierre_eod": True}
            PositionManager.guardar_posiciones([_pos("p", condiciones_cierre=cond)])
            origen, texto = PositionManager.cargar_posiciones(), self._exportar("operaciones")
        with self.en("b"):
            self._preparar_b()
            self._importar(texto)
            # Importar no cierra nada: llega igual, vigilando desde cuando se vigilaba, y la app avisa como siempre.
            self.assertEqual(PositionManager.cargar_posiciones(), origen)
            self.assertEqual(config_persistencia.cargar_configuracion()["capital"], 10000.0)

    def test_entre_basico_y_avanzado_viajan_los_dos_perfiles(self):
        with self.en("a"):
            self._cfg(modo_ui="basico", perfil_avanzado={"avanzados": {"5m": {"umbral_veredicto": 6.5}}})
            origen, texto = config_persistencia.cargar_configuracion(), self._exportar("ajustes")
        with self.en("b"):
            self._preparar_b()
            self._importar(texto)
            cfg = config_persistencia.cargar_configuracion()
            claves = [k for k in origen if "perfil" in k or "basico" in k or "modo_" in k]
            self.assertTrue(claves)
            self.assertEqual({k: cfg.get(k) for k in claves}, {k: origen[k] for k in claves})

    @staticmethod
    def _cierre(pid: str, dia: int, antes: float, pnl: float = 50.0) -> dict:
        ts = f"2026-12-{dia:02d}T11:00:00-05:00"
        return {
            **_cerrada(pid, precio_entrada=100.0 + dia), "salida_ts": ts, "pnl_usd_realizado": pnl,
            "capital_cierre": {"antes": antes, "ts": ts},
        }  # fmt: skip

    @staticmethod
    def _curva() -> tuple[list, float, float]:
        ops, capital = PositionManager.cargar_posiciones(), config_persistencia.cargar_configuracion()["capital"]
        crec = capital_cuenta.crecimiento(ops, ops, capital)
        return [(p["id"], p["capital_cierre"]["antes"]) for p, _ in crec["puntos"]], crec["movimientos"], capital

    def test_cierres_de_otra_instancia_se_calculan_con_el_capital_de_aqui(self):
        with self.en("a"):
            self._cfg(capital=33020.0)
            PositionManager.guardar_posiciones([self._cierre("a1", 2, 33000.0, 50.33), self._cierre("a2", 4, 33050.0, -30.0)])
            texto = self._exportar("diario", "capital")
        with self.en("b"):
            self._preparar_b()
            # Entre b1 y b2 metió $500: eso sí es un movimiento.
            self._cfg(capital=10600.0)
            PositionManager.guardar_posiciones([self._cierre("b1", 1, 10000.0), self._cierre("b2", 3, 10550.0), _pos("mia")])
            antes = self._estado()
            partes = self._analizar(texto)
            self.assertEqual((partes["diario"]["suma"], self.propuesto["sumar"]), (20.33, True))
            self.assertFalse(partes["capital"]["propuesta"])
            self.assertEqual(partes["capital"]["detalle"], "Pasa de $10,600.00 a $33,020.00 · no cuenta 2 cierres de aquí")

            self._importar(texto, ["diario"], sumar=True)
            self.assertEqual(
                self._curva(), ([("b1", 10000.0), ("a1", 10050.0), ("b2", 10600.33), ("a2", 10650.33)], 500.0, 10620.33)
            )
            # Un cierre de después sigue contando al deshacer.
            self._put("/api/posiciones/mia/cerrar", {"precio_salida": 110.0, "motivo_cierre": "TP"}, "post")
            self._deshacer()
            self.assertEqual(self._curva(), ([("b1", 10000.0), ("b2", 10550.0), ("mia", 10600.0)], 500.0, 10700.0))

            # «No cambiar mi capital»: el de hoy ya las contaba y lo que cambia es el del principio.
            PositionManager.guardar_posiciones(antes["pos"])
            self._cfg(capital=10600.0)
            self._importar(texto, ["diario"])
            self.assertEqual(
                self._curva(), ([("b1", 9979.67), ("a1", 10029.67), ("b2", 10580.0), ("a2", 10630.0)], 500.0, 10600.0)
            )
            self._deshacer()
            self.assertEqual(self._estado(), antes)

    def test_capital_en_una_instancia_sin_cierres(self):
        with self.en("a"):
            self._cfg(capital=10600.0)
            PositionManager.guardar_posiciones([self._cierre("a1", 1, 10000.0), self._cierre("a2", 3, 10550.0)])
            texto, sin_capital = self._exportar("diario", "capital"), self._exportar("diario")
            original = self._curva()
        with self.en("b"):
            self._preparar_b()
            # El capital de hoy ya está escrito a mano: la curva llega igual, con los $500 que metió allí.
            self._cfg(capital=10600.0)
            self._importar(texto, ["diario"])
            self.assertEqual(self._curva(), original)
        with self.en("c"):
            self._preparar_b()
            self.assertEqual(list(self._analizar(sin_capital)), ["diario"])
            self.assertTrue(self.propuesto["sumar"])
            self._importar(sin_capital, ["diario"], sumar=True)
            self.assertEqual(self._curva(), ([("a1", 10000.0), ("a2", 10050.0)], 0.0, 10100.0))
            self._deshacer()
            self.assertEqual(config_persistencia.cargar_configuracion()["capital"], 10000.0)
        with self.en("d"):
            self._preparar_b()
            # Un capital con el que las cuentas no salen: entran sin capital anotado, y no se inventa ninguno.
            self._cfg(capital=60.0)
            antes = self._estado()
            self._importar(sin_capital, ["diario"])
            self.assertEqual([p.get("capital_cierre") for p in PositionManager.cargar_posiciones()], [None, None])
            self._deshacer()
            self.assertEqual(self._estado(), antes)

    def test_un_archivo_mas_antiguo_no_propone_rebajar_el_capital(self):
        with self.en("a"):
            self._cfg(capital=25000.0)
            PositionManager.guardar_posiciones([_pos("p"), _pos("q", ticker="SPY")])
            abierta = self._exportar("operaciones", "diario", "capital")
            self._put("/api/posiciones/q/cerrar", {"precio_salida": 105.0, "motivo_cierre": "TP"}, "post")
            otra_salida = self._exportar("operaciones", "diario", "capital")
        with self.en("b"):
            self._preparar_b()
            self._cfg(capital=25000.0)
            PositionManager.guardar_posiciones([_pos("p"), _pos("q", ticker="SPY")])
            self._put("/api/posiciones/q/cerrar", {"precio_salida": 110.0, "motivo_cierre": "TP"}, "post")
            for texto in (abierta, otra_salida):
                parte = self._analizar(texto)["capital"]
                self.assertEqual((parte["cambia"], parte["propuesta"]), (True, False))
                self.assertIn("no cuenta 1 cierre de aquí", parte["detalle"])
            # Repetir un archivo que ya se trajo tampoco.
            propio = self._exportar("operaciones", "diario", "capital")
            self._cfg(capital=25600.0)
            self.assertFalse(self._analizar(propio)["capital"]["propuesta"])

    def test_cierres_antiguos_sin_capital_se_rellenan_junto_a_los_importados(self):
        def viejo(pid: str, dia: int) -> dict:
            return {k: v for k, v in self._cierre(pid, dia, 1.0).items() if k != "capital_cierre"}

        with self.en("a"):
            PositionManager.guardar_posiciones([self._cierre("a1", 2, 33000.0), self._cierre("a2", 5, 33050.0)])
            texto = self._exportar("diario")
        for sumar, inicio, capital in ((True, 10000.0, 10200.0), (False, 9900.0, 10100.0)):
            with self.en(f"b{sumar}"):
                self._preparar_b()
                self._cfg(capital=10100.0)
                PositionManager.guardar_posiciones([viejo("b1", 1), viejo("b2", 3)])
                antes = self._estado()
                self._importar(texto, sumar=sumar)
                self._put("/api/posiciones/cerradas/rellenar-capital", {"incluye_ultimo": True}, "post")
                curva = [(i, inicio + 50.0 * n) for n, i in enumerate(("b1", "a1", "b2", "a2"))]
                self.assertEqual(self._curva(), (curva, 0.0, capital))
                self._deshacer()
                self.assertEqual(self._curva(), ([("b1", 10000.0), ("b2", 10050.0)], 0.0, 10100.0))
                self.assertEqual(len(antes["pos"]), 2)

    def test_deshacer_tras_corregir_o_borrar_una_importada(self):
        with self.en("a"):
            PositionManager.guardar_posiciones([self._cierre("a1", 2, 33000.0), self._cierre("a2", 4, 33050.0, -30.0)])
            texto = self._exportar("diario")
        with self.en("b"):
            self._preparar_b()
            self._cfg(capital=10050.0)
            PositionManager.guardar_posiciones([self._cierre("b1", 3, 10000.0)])
            antes = self._estado()
            self._importar(texto, sumar=True)
            r = self._put("/api/posiciones/cerradas/a1", {"precio_salida": 105.0}, "patch")
            ganancia = next(p for p in PositionManager.cargar_posiciones() if p["id"] == "a1")["pnl_usd_realizado"]
            self.assertNotEqual(ganancia, 50.0, r)
            # Se queda la corregida, con su resultado nuevo, y la otra se va.
            self.assertEqual(self._deshacer(), "↩️ Importación deshecha.")
            self.assertEqual(self._curva(), ([("a1", 10000.0), ("b1", 10000.0 + ganancia)], 0.0, 10050.0 + ganancia))

            PositionManager.guardar_posiciones(antes["pos"])
            self._cfg(capital=10050.0)
            self._importar(texto, sumar=True)
            PositionManager.guardar_posiciones([p for p in PositionManager.cargar_posiciones() if p["id"] != "a1"])
            self._deshacer()
            self.assertEqual(self._estado(), antes)

    def test_promediada_alli_y_vendida_en_parte_aqui_es_distinta(self):
        compra = [{"ts": "2026-12-02T10:00:00-05:00", "cantidad": 10, "precio": 96.0, "precio_promedio": 98.0}]
        with self.en("a"):
            PositionManager.guardar_posiciones([_pos("p", cantidad=20, precio_entrada=98.0, historial_scale_in=compra)])
            comprada = self._exportar("operaciones")
        with self.en("b"):
            self._preparar_b()
            PositionManager.guardar_posiciones([_pos("p", cantidad=6), _cerrada("v", cantidad=4, es_parcial=True, posicion_origen_id="p")])
            vendida = self._exportar("operaciones")
            self.assertEqual(self._analizar(comprada)["operaciones"]["detalle"], "Nada nuevo · 1 es distinta aquí (NVDA): se queda la tuya")
        with self.en("a"):
            # Y al revés: la del archivo tiene más ventas, pero le falta una compra de aquí.
            self.assertFalse(self._analizar(vendida)["operaciones"]["cambia"])

    def test_perdidas_mayores_que_el_capital_no_se_suman(self):
        with self.en("a"):
            PositionManager.guardar_posiciones([self._cierre("a1", 2, 25000.0, -900.0)])
            texto = self._exportar("diario")
        with self.en("b"):
            self._preparar_b()
            self._cfg(capital=500.0)
            antes = self._estado()
            self._analizar(texto)
            self.assertFalse(self.propuesto["sumar"])
            cuerpo = {"contenido": texto, "secciones": ["diario"], "sumar_capital": True}
            r = self.client.post("/api/datos/importar", json=cuerpo, headers=_ORIGEN)
            self.assertEqual(r.status_code, 422)
            self.assertIn("perdieron $900.00, más que tu capital", r.json()["detail"])
            self.assertEqual(self._estado(), antes)
            self._importar(texto)
            self.assertEqual(config_persistencia.cargar_configuracion()["capital"], 500.0)

    def test_las_importadas_de_hoy_cuentan_en_el_limite_diario(self):
        ahora = pd.Timestamp.now(tz="America/New_York").floor("s").isoformat()
        perdida = {**self._cierre("a1", 2, 33000.0, -600.0), "entrada_ts": ahora, "salida_ts": ahora}
        perdida["capital_cierre"]["ts"] = ahora
        with self.en("a"):
            PositionManager.guardar_posiciones([perdida, {**perdida, "id": "f", "ficticia": True}])
            texto = self._exportar("diario")
        for sumar, capital in ((True, 9400.0), (False, 10000.0)):
            with self.en(f"l{sumar}"):
                self._preparar_b()
                self._importar(texto, sumar=sumar)
                cfg = config_persistencia.cargar_configuracion()
                self.assertEqual(cfg["capital"], capital)
                r = PositionManager.evaluar_limite_perdida_diaria(
                    [], PositionManager.cargar_posiciones(), capital_cuenta=cfg["capital"], activo=True, valor_limite=2.0
                )
                self.assertEqual((r["pnl_realizado_hoy"], r["alcanzado"]), (-600.0, True))

    def test_restaurar_una_borrada_no_mueve_la_curva_ni_se_suma_otra_vez(self):
        """Borrar del Diario no baja el capital: al recuperarla del archivo todo queda como estaba."""
        ops = [self._cierre("a", 1, 10000.0), self._cierre("b", 2, 10550.0, -30.0), self._cierre("c", 3, 10520.0, 20.0), self._cierre("d", 4, 10540.0)]
        with self.en("b"):
            self._preparar_b()
            self._cfg(capital=10590.0)
            PositionManager.guardar_posiciones(ops)
            antes, curva = self._estado(), self._curva()
            textos = [(self._exportar("diario", *mas), sumar) for mas in ((), ("capital",)) for sumar in (True, False)]
            for borradas in ("a", "b", "c", "d", "cd", "bc", "ab", "bcd", "abcd"):
                for texto, sumar in textos:
                    with self.subTest(borradas=borradas, sumar=sumar):
                        quedan = [p for p in antes["pos"] if p["id"] not in borradas]
                        PositionManager.guardar_posiciones(quedan)
                        parte = self._analizar(texto)["diario"]
                        self.assertNotIn("suma", parte)
                        self.assertIn("tu capital ya cuenta " + ("esta" if len(borradas) == 1 else "estas"), parte["detalle"])
                        self._importar(texto, ["diario"], sumar=sumar)
                        self.assertEqual(self._curva(), curva)
                        self._deshacer()
                        self.assertEqual(PositionManager.cargar_posiciones(), quedan)
                        self.assertEqual(config_persistencia.cargar_configuracion()["capital"], 10590.0)

            # Si después metiste dinero, se reconoce porque el archivo trae el capital de aquí.
            PositionManager.guardar_posiciones(ops)
            self._cfg(capital=10690.0)
            texto, curva_mas = self._exportar("diario", "capital"), self._curva()
            PositionManager.guardar_posiciones(ops[:3])
            self._importar(texto, ["diario"], sumar=True)
            self.assertEqual(self._curva(), curva_mas)
            self._cfg(capital=10590.0)

        # Restaurada junto con una que aquí nunca estuvo: solo suma la nueva.
        with self.en("a"):
            PositionManager.guardar_posiciones([ops[3], self._cierre("x", 5, 33000.0, 7.0)])
            otro = self._exportar("diario")
        with self.en("b"):
            PositionManager.guardar_posiciones(ops[:3])
            parte = self._analizar(otro)["diario"]
            self.assertEqual((parte["suma"], "tu capital ya cuenta 1" in parte["detalle"]), (7.0, True))
            self._importar(otro, ["diario"], sumar=True)
            self.assertEqual(self._curva(), ([*curva[0], ("x", 10590.0)], 500.0, 10597.0))

    def test_restaurar_una_borrada_con_la_curva_corrida_no_propone_sumarla(self):
        ops = [self._cierre("a", 1, 10000.0), self._cierre("b", 2, 10050.0), self._cierre("c", 3, 10100.0)]
        with self.en("b"):
            self._preparar_b()
            PositionManager.guardar_posiciones(ops)
            texto = self._exportar("diario")
            # Los capitales de aquí ya no son los del archivo, y el de hoy se cambió a mano.
            PositionManager.guardar_posiciones([self._cierre("b", 2, 9850.0), self._cierre("c", 3, 9900.0)])
            self._cfg(capital=9700.0)
            parte = self._analizar(texto)["diario"]
            self.assertEqual((parte["suma"], self.propuesto["sumar"]), (50.0, False))
            self.assertIn("puede que tu capital ya la cuente", parte["detalle"])
            self._importar(texto, ["diario"])
            self.assertEqual(self._curva(), ([("a", 9800.0), ("b", 9850.0), ("c", 9900.0)], -250.0, 9700.0))

    def test_importar_recuerda_si_al_borrar_se_resto_del_capital(self):
        """Lo que se restó se propone sumar y lo que no, no; con ingresos por medio todo vuelve a su sitio."""
        ops = [self._cierre("a", 1, 10000.0), self._cierre("b", 2, 10550.0, -30.0), self._cierre("c", 3, 10520.0, 20.0), self._cierre("d", 4, 10640.0)]
        with self.en("b"):
            self._preparar_b()
            self._cfg(capital=10900.0)
            PositionManager.guardar_posiciones(ops)
            curva, texto = self._curva(), self._exportar("diario")
            for restadas, quedan in (("d", ""), ("", "d"), ("a", "d"), ("ab", "cd"), ("d", "abc"), ("abcd", ""), ("", "abcd")):
                with self.subTest(restadas=restadas, quedan=quedan):
                    PositionManager.guardar_posiciones(ops)
                    self._cfg(capital=10900.0)
                    capital_cuenta.eliminar_cerradas(list(restadas), restar=True)
                    capital_cuenta.eliminar_cerradas(list(quedan), restar=False)
                    antes = self._estado()
                    suma = sum(p["pnl_usd_realizado"] for p in ops if p["id"] in restadas)
                    self.assertAlmostEqual(antes["cfg"]["capital"], 10900.0 - suma)
                    parte = self._analizar(texto)["diario"]
                    self.assertEqual(parte.get("suma"), suma or None)
                    self.assertTrue(self.propuesto["sumar"])
                    self.assertEqual("tu capital ya cuenta" in parte["detalle"], bool(quedan))
                    self._importar(texto, ["diario"], sumar=True)
                    self.assertEqual(self._curva(), curva)
                    self._deshacer()
                    self.assertEqual(self._estado(), antes)

    def test_traer_el_capital_del_archivo_y_deshacer_recuerda_lo_borrado(self):
        ops = [self._cierre("a", 1, 10000.0), self._cierre("b", 2, 10050.0), self._cierre("c", 3, 10100.0)]
        with self.en("a"):
            self._cfg(capital=30000.0)
            PositionManager.guardar_posiciones(ops)
            texto = self._exportar("diario", "capital")
        with self.en("b"):
            self._preparar_b()
            for restar in (False, True):
                with self.subTest(restar=restar):
                    PositionManager.guardar_posiciones(ops)
                    self._cfg(capital=10150.0)
                    capital_cuenta.eliminar_cerradas(["b"], restar=restar)
                    antes, apuntadas = self._estado(), capital_cuenta.borradas()
                    self._importar(texto, ["diario", "capital"])
                    # Con el capital de la otra instancia ya no se sabe si las cuenta.
                    self.assertEqual((self._curva()[2], capital_cuenta.borradas()), (30000.0, []))
                    self.assertEqual(self._curva()[0], [("a", 10000.0), ("b", 10050.0), ("c", 10100.0)])
                    self._deshacer()
                    self.assertEqual((self._estado(), capital_cuenta.borradas()), (antes, apuntadas))

    def test_deshacer_una_importada_que_se_borro_despues(self):
        with self.en("a"):
            PositionManager.guardar_posiciones([self._cierre("a1", 2, 33000.0, 70.0)])
            texto = self._exportar("diario")
        with self.en("b"):
            self._preparar_b()
            self._cfg(capital=10100.0)
            PositionManager.guardar_posiciones([self._cierre("b1", 1, 10000.0), self._cierre("b2", 3, 10050.0)])
            antes = self._estado()
            for sumar in (True, False):
                for restar in (True, False):
                    with self.subTest(sumar=sumar, restar=restar):
                        self._importar(texto, ["diario"], sumar=sumar)
                        capital_cuenta.eliminar_cerradas(["a1"], restar=restar)
                        self._deshacer()
                        self.assertEqual((self._estado(), capital_cuenta.borradas()), (antes, []))

    def test_importar_algo_sin_novedades_no_deja_nada_que_deshacer(self):
        with self.en("b"):
            self._preparar_b()
            PositionManager.guardar_posiciones([self._cierre("a", 1, 10000.0), self._cierre("b", 2, 10050.0)])
            capital_cuenta.eliminar_cerradas(["b"], restar=False)
            texto = self._exportar("diario")
            self._importar(texto, ["diario"])
            self.assertIsNone(exportar_importar.pendiente_de_deshacer())

    def test_una_importacion_a_medias_tambien_se_deshace_y_un_archivo_danado_no_rompe_nada(self):
        texto = self._llenar_a()
        with self.en("b"):
            self._preparar_b()
            antes = self._estado()
            with patch.object(exportar_importar, "_importar_config", side_effect=OSError("disco")), self.assertRaises(OSError):
                self._importar(texto)
            self.assertNotEqual(self._estado(), antes)
            self._deshacer()
            self.assertEqual(self._estado(), antes)
            for roto in ("", "[]", "{}", '{"desde": "x"}', "{cortado"):
                (Path(os.environ["TRADING_MOTOR_DIR"]) / "importacion_deshacer.json").write_text(roto, encoding="utf-8")
                self.assertEqual(self.client.get("/api/datos/deshacer").json(), {"deshacer": None})
                self.assertEqual(self.client.post("/api/datos/deshacer", headers=_ORIGEN).status_code, 422)
            self.assertEqual(self._estado(), antes)

    def test_se_recupera_una_venta_parcial_borrada(self):
        with self.en("b"):
            self._preparar_b()
            PositionManager.guardar_posiciones([_pos("p")])
            self._put("/api/posiciones/p/cerrar", {"precio_salida": 110.0, "cantidad_cerrar": 4, "motivo_cierre": "Manual"}, "post")
            self._put("/api/posiciones/p/cerrar", {"precio_salida": 120.0, "motivo_cierre": "Manual"}, "post")
            texto, curva = self._exportar("diario"), self._curva()
            self.assertEqual(len(curva[0]), 2)
            for pid in (curva[0][0][0], "p"):
                for restar in (True, False):
                    with self.subTest(pid=pid, restar=restar):
                        capital_cuenta.eliminar_cerradas([pid], restar=restar)
                        # Lo que cambiaste aquí en la que queda no se pierde.
                        queda = PositionManager.cargar_posiciones()[0]["id"]
                        self.assertIn("1 se pone al día", self._analizar(texto)["diario"]["detalle"])
                        self._importar(texto, ["diario"], sumar=True)
                        self.assertEqual(self._curva(), curva)
                        self.assertIn(queda, {p["id"] for p in PositionManager.cargar_posiciones()})

    def test_borrada_aqui_y_corregida_en_el_archivo_solo_suma_la_diferencia(self):
        ops = [self._cierre("a", 1, 10000.0), self._cierre("b", 2, 10050.0), self._cierre("c", 3, 10100.0)]
        with self.en("a"):
            PositionManager.guardar_posiciones([ops[0], {**ops[1], "pnl_usd_realizado": 170.0, "precio_salida": 120.0}, ops[2]])
            texto = self._exportar("diario")
        with self.en("b"):
            self._preparar_b()
            for restar, suma in ((False, 120.0), (True, 170.0)):
                with self.subTest(restar=restar):
                    PositionManager.guardar_posiciones(ops)
                    self._cfg(capital=10150.0)
                    capital_cuenta.eliminar_cerradas(["b"], restar=restar)
                    antes = self._estado()
                    parte = self._analizar(texto)["diario"]
                    self.assertEqual((parte["suma"], self.propuesto["sumar"]), (suma, True))
                    self.assertEqual("ya cuenta el resultado de antes" in parte["detalle"], not restar)
                    self._importar(texto, ["diario"], sumar=True)
                    self.assertEqual(self._curva(), ([("a", 10000.0), ("b", 10050.0), ("c", 10220.0)], 0.0, 10270.0))
                    self._deshacer()
                    self.assertEqual(self._estado(), antes)

    def test_dos_importaciones_y_deshacer_la_ultima(self):
        textos = []
        for pid, dia, pnl in (("a1", 2, 50.0), ("a2", 4, -30.0)):
            with self.en(pid):
                PositionManager.guardar_posiciones([self._cierre(pid, dia, 33000.0, pnl)])
                textos.append(self._exportar("diario"))
        with self.en("b"):
            self._preparar_b()
            self._cfg(capital=10050.0)
            PositionManager.guardar_posiciones([self._cierre("b1", 3, 10000.0)])
            self._importar(textos[0], sumar=True)
            primera = self._estado()
            self._importar(textos[1], sumar=True)
            self.assertEqual(self._curva(), ([("a1", 10000.0), ("b1", 10050.0), ("a2", 10100.0)], 0.0, 10070.0))
            self._deshacer()
            self.assertEqual(self._estado(), primera)

    def test_posicion_con_partes_de_entrada_pendientes_llega_igual(self):
        plan = {"tramos": [{"parte": 1, "acciones": 5}, {"parte": 2, "acciones": 5}], "entradas": [1], "acciones_compradas": 5}
        with self.en("a"):
            PositionManager.guardar_posiciones([_pos("p", cantidad=5, plan_entrada=plan)])
            origen, texto = PositionManager.cargar_posiciones(), self._exportar("operaciones")
        with self.en("b"):
            self._preparar_b()
            self._importar(texto, sumar=True)
            self.assertEqual(PositionManager.cargar_posiciones(), origen)
            self.assertEqual(origen[0]["plan_entrada"], plan)
            self.assertEqual(config_persistencia.cargar_configuracion()["capital"], 10000.0)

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
