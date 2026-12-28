"""🪜🏁 «Entrar por partes» y «Salir por partes»: alternarlos no cambia las operaciones que ya están abiertas."""
from __future__ import annotations

import json
import unittest

from nucleo import config_persistencia, entrada_escalonada, motor_estado, salida_escalonada
from positions_manager import PositionManager
from tests.test_partes_basico import TOCA, BaseBasico, _velas

SUBE_1R = _velas([("2026-12-22 10:05", 100, 106, 99.9, 105.5)])


def _entrada(**k) -> dict:
    return entrada_escalonada.sugerir_entrada(
        direccion="COMPRA", precio=100, sl=95, r=5, acciones=10, regimen="LATERAL", prob_pct=40, **k
    )


class TestSugerencias(unittest.TestCase):
    def test_apagados_todo_de_una_vez_sin_perder_los_motivos(self) -> None:
        si, no = _entrada(), _entrada(por_partes=False)
        self.assertEqual((si["partes"], no["partes"]), (3, 1))
        self.assertEqual(no["motivos"], si["motivos"])
        self.assertEqual([t["acciones"] for t in no["tramos"]], [10])
        self.assertIn("Motivos de cautela: mercado lateral", no["resumen"])
        self.assertIs(entrada_escalonada.reescalar_plan(no, 7)["por_partes"], False)
        datos = {"direccion": "COMPRA", "precio": 100, "sl": 95, "acciones": 9, "tp": 115}
        self.assertEqual(salida_escalonada.sugerir_salida(**datos)["partes"], 3)
        no = salida_escalonada.sugerir_salida(**datos, por_partes=False)
        self.assertEqual([(t["acciones"], t["precio"]) for t in no["tramos"]], [(9, 115)])


class TestAlternar(BaseBasico):
    def ajustar(self, **compartidos) -> None:
        r = self.cliente.put("/api/ajustes", json={"compartidos": compartidos})
        self.assertEqual(r.status_code, 200, r.text)
        self.PARAMS = {**self.PARAMS, **compartidos}

    def test_se_guardan_y_llegan_al_motor(self) -> None:
        self.ajustar(entrada_por_partes=False, salida_por_partes=False)
        for de in (config_persistencia.cargar_configuracion(), motor_estado.leer_foto_config()["params"]):
            self.assertEqual((de["entrada_por_partes"], de["salida_por_partes"]), (False, False))

    def test_una_operacion_abierta_no_cambia_por_mucho_que_se_alterne(self) -> None:
        self.alta()
        antes = json.dumps(PositionManager.cargar_posiciones())
        tarjetas = [(self.tarjeta(), self.tarjeta(SUBE_1R))]
        for i in range(6):
            self.ajustar(entrada_por_partes=bool(i % 2), salida_por_partes=bool(i % 3))
            tarjetas.append((self.tarjeta(), self.tarjeta(SUBE_1R)))
        self.assertTrue(all(t == tarjetas[0] for t in tarjetas))
        self.assertEqual(json.dumps(PositionManager.cargar_posiciones()), antes)
        self.assertEqual(tarjetas[0][0]["siguiente"]["parte"], 2)
        self.assertEqual(tarjetas[0][0]["salida"]["partes"], 3)

    def test_abierta_con_la_salida_apagada_sigue_entera_al_encenderla(self) -> None:
        self.ajustar(salida_por_partes=False)
        pid = self.alta()
        self.ajustar(salida_por_partes=True)
        t = self.tarjeta(SUBE_1R)
        self.assertEqual(t["salida"]["partes"], 1)
        self.assertEqual(t["aviso_1r"], "Sube el Stop a breakeven ($100.00) y déjala entera hasta el objetivo.")
        # Ni comprar más ni corregirla cambian su modo.
        self.assertEqual(self.enviar(promediar_pos_id=pid, cantidad=3, precio_entrada=97.5, tenia=4).status_code, 201)
        self.assertEqual(self.cliente.patch(f"/api/posiciones/{pid}", json={"tp": 120}).status_code, 200)
        self.assertEqual(self.tarjeta()["salida"]["partes"], 1)
        # Y viaja con ella (exportar, importar y deshacer un borrado usan el registro normalizado).
        p = PositionManager.cargar_posiciones()[0]
        self.assertIs(PositionManager._normalizar_registro(json.loads(json.dumps(p)))["salida_por_partes"], False)

    def test_vender_una_parte_y_apagar_sigue_con_su_plan(self) -> None:
        pid = self.alta(cantidad=9)
        r = self.cliente.post(f"/api/posiciones/{pid}/cerrar", json={"precio_salida": 105, "cantidad_cerrar": 3, "motivo_cierre": "Manual"})
        self.assertEqual(r.status_code, 200, r.text)
        antes = self.tarjeta()["salida"]
        self.assertEqual(antes["tramos"][0]["estado"], "hecha")
        self.ajustar(salida_por_partes=False)
        self.assertEqual(self.tarjeta()["salida"], antes)

    def test_cuenta_el_modo_que_se_veia_al_confirmar(self) -> None:
        self.ajustar(salida_por_partes=False)  # en otra pestaña, con la tarjeta de antes aún a la vista
        self.alta(salida_por_partes=True)
        self.assertEqual(self.tarjeta()["salida"]["partes"], 3)
        self.assertNotIn("salida_por_partes", PositionManager.cargar_posiciones()[0])

    def test_cerrar_y_volver_a_entrar_usa_el_modo_de_ahora(self) -> None:
        pid = self.alta()
        self.cliente.post(f"/api/posiciones/{pid}/cerrar", json={"precio_salida": 101, "motivo_cierre": "Manual"})
        self.ajustar(entrada_por_partes=False, salida_por_partes=False)
        r = self.enviar(plan_entrada=_entrada(por_partes=False), cantidad=10, entrada_ts="2026-12-22T10:01:00-05:00")
        self.assertEqual(r.status_code, 201, r.text)
        t = self.tarjeta(TOCA)
        self.assertEqual((t["partes"], t["siguiente"], t["salida"]["partes"]), (1, None, 1))


if __name__ == "__main__":
    unittest.main()
