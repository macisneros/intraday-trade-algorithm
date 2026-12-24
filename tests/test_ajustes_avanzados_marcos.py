"""🔧 Ajustes Avanzados: cada marco es independiente también cuando aún no tiene ajustes propios (app recién
instalada o restablecida), su evaluación lleva su propio Stop y un valor guardado estropeado no lo rompe."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.main import app
from nucleo import ajustes_avanzados, ciclo_vivo, config_escritura, config_persistencia, motor_estado
from nucleo.config_por_marco import _igual

_JSON = {"Content-Type": "application/json", "Origin": "http://127.0.0.1:8600"}


class TestAvanzadosMarcosSinEntrada(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self._env = patch.dict(
            os.environ,
            {
                "TRADING_CONFIG_CSV": str(base / "user_config.csv"),
                "TRADING_DB_PATH": str(base / "senales.db"),
                "TRADING_SIGNALS_CSV": str(base / "senales.csv"),
                "TRADING_MOTOR_DIR": str(base / ".motor"),
                "TRADING_NTFY_DIR": str(base / ".ntfy"),
                "TRADING_POSITIONS_JSON": str(base / "user_positions.json"),
                "TRADING_PRESETS_JSON": str(base / "user_presets.json"),
                "TRADING_TICKER_CACHE_JSON": str(base / ".ticker_cache.json"),
            },
            clear=False,
        )
        self._env.start()
        self.client = TestClient(app)
        cfg = config_persistencia.cargar_configuracion()
        cfg["marco"] = "5m"
        cfg["config_por_marco"], cfg["eval_por_marco"] = {}, {}
        config_persistencia.guardar_configuracion(cfg)
        cfg = config_persistencia.cargar_configuracion()
        motor_estado.guardar_foto_config(
            config_escritura.foto_desde_config(cfg, {"params": {}, "estado_ui": {}, "firma_eval": "x"})
        )

    def tearDown(self):
        self._env.stop()
        self._tmp.cleanup()

    def _put(self, **cuerpo):
        r = self.client.put("/api/ajustes", json=cuerpo, headers=_JSON)
        self.assertEqual(r.status_code, 200, r.text)

    def _ver(self, marco):
        return self.client.get(f"/api/ajustes/avanzados/{marco}").json()["valores"]

    def _motor(self, marco):
        foto = motor_estado.leer_foto_config()
        ev = ciclo_vivo.evaluacion_de_marco(foto["params"], foto, marco)
        self.assertIsNotNone(ev, marco)
        return ev

    def test_cambiar_el_marco_a_la_vista_no_cambia_los_demas(self):
        antes = {m: self._ver(m) for m in config_escritura.MARCOS}
        cambios = {
            "usar_umbral_personalizado": True, "umbral_veredicto": 4.0,
            "ponderacion_personalizada_activa": True, "peso_flujo": 1.0,
        }
        self._put(avanzados=cambios, marco_avanzados="5m")
        self.assertEqual(self._ver("5m"), {**antes["5m"], **cambios})
        for m in config_escritura.MARCOS[1:]:
            self.assertTrue(_igual(self._ver(m), antes[m]), m)
            params, estado, _ = self._motor(m)
            self.assertEqual(params["umbral_veredicto"], 7.0)
            self.assertFalse(estado["chk_ponderacion_score"])
        # Y al pasar a otro marco siguen siendo los suyos.
        self.client.put("/api/ajustes/marco", json={"marco": "1h"}, headers=_JSON)
        self.assertTrue(_igual(self._ver("1h"), antes["1h"]))
        self.assertEqual(self._motor("1h")[0]["umbral_veredicto"], 7.0)
        self.assertEqual(self._motor("5m")[0]["umbral_veredicto"], 4.0)

    def test_restablecer_y_ajustar_un_marco_deja_los_demas_por_defecto(self):
        self._put(avanzados={"umbral_veredicto": 3.0}, marco_avanzados="1D")
        self.client.post("/api/ajustes/restablecer", json={"confirmar": True}, headers=_JSON)
        marco = config_persistencia.cargar_configuracion()["marco"]
        self._put(avanzados={"consenso_mtf_estricto": False}, marco_avanzados=marco)
        for m in config_escritura.MARCOS:
            self.assertEqual(self._ver(m)["consenso_mtf_estricto"], m != marco, m)
            self.assertEqual(self._ver(m)["umbral_veredicto"], 7.0, m)

    def test_el_motor_evalua_cada_marco_con_su_propio_stop(self):
        # 1D recibe sus Ajustes Avanzados antes de haberse abierto nunca, y después cambia el Stop de 5m.
        self._put(avanzados={"umbral_veredicto": 5.0}, marco_avanzados="1D")
        self._put(stop={"ratio_rr": 4.0, "mult_atr_sl": 3.0}, marco_stop="5m")
        self.assertEqual(self._motor("5m")[0]["ratio_rr"], 4.0)
        por_marco = config_persistencia.cargar_configuracion()["config_por_marco"]
        for m in config_escritura.MARCOS[1:]:
            self.assertEqual(por_marco[m]["ratio_rr"], 2.0, m)
            self.assertEqual(self._motor(m)[0]["ratio_rr"], 2.0, m)
            self.assertEqual(self._motor(m)[0]["mult_atr_sl"], 1.5, m)

    def test_los_valores_por_defecto_y_un_paso_mas_o_menos_se_pueden_guardar(self):
        for k, defecto in ajustes_avanzados.DEFECTOS.items():
            spec = ajustes_avanzados.CAMPOS.get(k)
            if spec is None:
                continue
            valores = [defecto]
            if spec[0] in ("float", "int"):
                valores += [x for x in (defecto + spec[3], defecto - spec[3]) if spec[1] <= x <= spec[2]]
            for v in valores:
                self.assertTrue(_igual(ajustes_avanzados.validar({k: v})[k], v), (k, v))

    def test_un_valor_guardado_que_no_sirve_no_rompe_la_seccion(self):
        self._put(avanzados={"umbral_veredicto": 5.0}, marco_avanzados="5m")
        bueno = config_persistencia.cargar_configuracion()
        for k, spec in ajustes_avanzados.CAMPOS.items():
            for malo in (None, "", "abc", float("nan"), 999, -5, {}):
                cfg = copy.deepcopy(bueno)
                cfg["config_por_marco"]["1h"][k] = malo
                cfg["eval_por_marco"]["1h"]["estado_ui"] = {}
                v = ajustes_avanzados.valores_de_marco(cfg, "1h")
                json.dumps(v, allow_nan=False)
                ajustes_avanzados._validar(spec, v[k])
        # Exigir MTF en Manual sin ningún marco bloquearía todas las señales.
        cfg = copy.deepcopy(bueno)
        cfg["config_por_marco"]["1h"].update(mtf_modo_seleccion="Manual", marcos_consenso_mtf=[])
        self.assertTrue(ajustes_avanzados.valores_de_marco(cfg, "1h")["marcos_consenso_mtf"])


if __name__ == "__main__":
    unittest.main()
