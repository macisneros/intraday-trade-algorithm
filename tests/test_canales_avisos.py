"""📱 🌐 Los canales de la cabecera valen a la vez para las notificaciones y las alertas de precio."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from nucleo import ajustes_presets, ciclo_vivo, config_escritura, config_persistencia, motor_estado
from nucleo.presets_manager import PresetManager

MOVIL = ("ntfy_movil_senales", "ntfy_movil_alertas")
NAVEGADOR = ("browser_notif_senales", "browser_notif_alertas")


class TestCanalesAvisos(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        env = patch.dict(os.environ, {
            "TRADING_CONFIG_CSV": str(base / "user_config.csv"),
            "TRADING_MOTOR_DIR": str(base / "motor"),
            "TRADING_NTFY_DIR": str(base / "ntfy"),
            "TRADING_POSITIONS_JSON": str(base / "positions.json"),
            "TRADING_PRESETS_JSON": str(base / "presets.json"),
            "TRADING_TICKER_CACHE_JSON": str(base / "cache.json"),
        })
        env.start()
        self.addCleanup(env.stop)

    def _csv(self, **claves):
        filas = "".join(f"{k},{v}\n" for k, v in claves.items())
        Path(os.environ["TRADING_CONFIG_CSV"]).write_text("parametro,valor\n" + filas, encoding="utf-8")

    def _canal(self, claves, cfg=None):
        cfg = cfg or config_persistencia.cargar_configuracion()
        self.assertEqual(cfg[claves[0]], cfg[claves[1]])
        return cfg[claves[0]]

    def test_al_leer_uno_encendido_solo_a_medias_cuenta_como_encendido(self):
        self._csv(ntfy_movil_senales=False, ntfy_movil_alertas=False, browser_notif_senales=False, browser_notif_alertas=True)
        self.assertFalse(self._canal(MOVIL))
        self.assertTrue(self._canal(NAVEGADOR))
        # Con solo una clave escrita manda esa, no el valor por defecto de la otra.
        self._csv(ntfy_movil_senales=False)
        self.assertFalse(self._canal(MOVIL))
        self.assertFalse(self._canal(NAVEGADOR))

    def test_cambiar_uno_cambia_los_dos_tambien_en_el_motor(self):
        self._csv(ntfy_movil_senales=True, ntfy_movil_alertas=True)
        motor_estado.guardar_foto_config({"params": config_persistencia.cargar_configuracion()})
        config_escritura.aplicar_cambios({"ntfy_movil_senales": False})
        self.assertFalse(self._canal(MOVIL))
        params = motor_estado.leer_foto_config()["params"]
        self.assertFalse(self._canal(MOVIL, params))
        self.assertFalse(ciclo_vivo.motor_envia_alertas_precio({**params, "ntfy_alertas_precio": True}, "tema"))
        config_escritura.aplicar_cambios({"browser_notif_alertas": True})
        self.assertTrue(self._canal(NAVEGADOR))
        params = {**motor_estado.leer_foto_config()["params"], "ntfy_activo": True, "ntfy_alertas_precio": True}
        self.assertEqual(ciclo_vivo.navegador_sin_movil(params, "tema"), (True, True))

    def test_la_foto_guardada_antes_avisa_de_lo_mismo_que_ensena_el_boton(self):
        motor_estado.guardar_foto_config({"params": {"ntfy_movil_senales": True, "ntfy_movil_alertas": False}})
        self.assertTrue(self._canal(MOVIL, motor_estado.leer_foto_config()["params"]))

    def test_un_chunckie_con_un_solo_tipo_de_aviso_cambia_el_canal_entero(self):
        self._csv(ntfy_movil_senales=True, ntfy_movil_alertas=True)
        catalogo = {"Sin móvil": {"secciones": ["alertas"], "valores": {"ntfy_movil_alertas": False}}}
        with patch.object(PresetManager, "cargar_presets", return_value=catalogo), patch.object(
            PresetManager, "componer_presets", return_value=({"ntfy_movil_alertas": False}, ["alertas"], [])
        ):
            ajustes_presets.aplicar_presets_a_config(["Sin móvil"])
        self.assertFalse(self._canal(MOVIL))


if __name__ == "__main__":
    unittest.main()
