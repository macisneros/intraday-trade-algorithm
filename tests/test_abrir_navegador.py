"""Al iniciar en macOS se reutiliza la pestaña abierta (abrir_navegador.py). Nunca se controla un navegador de verdad."""
from __future__ import annotations

from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import abrir_navegador as nav

URL = "http://127.0.0.1:8600"


class TestAbrirNavegador(unittest.TestCase):
    def _abrir(self, respuesta, app="com.google.chrome", plataforma="darwin", recargar=True):
        """Las órdenes que se habrían ejecutado."""
        ordenes = []

        def correr(orden, **k):
            ordenes.append(orden)
            if orden[0] != "osascript":
                return subprocess.CompletedProcess(orden, 0)
            if isinstance(respuesta, Exception):
                raise respuesta
            return subprocess.CompletedProcess(orden, respuesta[0], stdout=respuesta[1], stderr="")

        with patch.object(nav.subprocess, "run", correr), patch.object(nav.sys, "platform", plataforma), \
                patch.object(nav, "navegador_por_defecto", lambda: app), patch.object(nav.shutil, "which", lambda c: c):
            nav.abrir(URL, recargar)
        return ordenes

    def test_con_la_app_ya_abierta_no_abre_otra_pestana(self):
        self.assertEqual(self._abrir((0, "si\n")), [["osascript", "-", "si", URL, "http://localhost:8600"]])
        self.assertEqual(self._abrir((0, "si\n"), recargar=False)[0][2], "no")

    def test_si_no_se_puede_reutilizar_abre_una_nueva(self):
        nueva = ["open", URL]
        for respuesta in ((0, "no\n"), (1, ""), subprocess.TimeoutExpired("osascript", 1), OSError()):
            with self.subTest(respuesta=respuesta):
                self.assertEqual(self._abrir(respuesta)[1:], [nueva])
        # Firefox no se deja controlar, y fuera de macOS no hay con qué.
        self.assertEqual(self._abrir((0, "si"), app="org.mozilla.firefox"), [nueva])
        self.assertEqual(self._abrir((0, "si"), plataforma="linux"), [nueva])

    def test_lee_el_navegador_por_defecto(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(nav.navegador_por_defecto(Path(tmp)), "com.apple.safari")
            ruta = Path(tmp) / "Library/Preferences/com.apple.LaunchServices/com.apple.launchservices.secure.plist"
            ruta.parent.mkdir(parents=True)
            ruta.write_bytes(plistlib.dumps({"LSHandlers": [
                {"LSHandlerContentType": "public.html", "LSHandlerRoleAll": "otro"},
                {"LSHandlerURLScheme": "http", "LSHandlerRoleAll": "com.brave.browser"},
            ]}))
            self.assertEqual(nav.navegador_por_defecto(Path(tmp)), "com.brave.browser")
            ruta.write_bytes(b"roto")
            self.assertEqual(nav.navegador_por_defecto(Path(tmp)), "com.apple.safari")


if __name__ == "__main__":
    unittest.main()
