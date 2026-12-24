"""Turnos de los cálculos pesados de la API: lo que alguien espera en pantalla pasa delante de lo adelantado de fondo.

Un cálculo de fondo (`en_fondo`) no coge el turno mientras haya alguien esperándolo y, si llega alguien a mitad, lo
suelta entre dos tandas (`ceder_si_esperan`) y vuelve a empezar después. El resultado es el mismo; solo cambia el orden.
"""
from __future__ import annotations

import threading

_COND = threading.Condition()
_LOCAL = threading.local()
_esperando = 0


class CedeElTurno(BaseException):
    """El cálculo de fondo se deja a medias. No es `Exception` para que nadie lo tome por un fallo del cálculo."""


class Turno:
    """Como un `Lock` con `with`, pero lo de fondo va siempre detrás."""

    def __init__(self) -> None:
        self._ocupado = False

    def __enter__(self) -> "Turno":
        global _esperando
        with _COND:
            if es_fondo():
                _COND.wait_for(lambda: not self._ocupado and not _esperando)
            else:
                _esperando += 1
                try:
                    _COND.wait_for(lambda: not self._ocupado)
                finally:
                    _esperando -= 1
            self._ocupado = True
        return self

    def __exit__(self, *_exc) -> None:
        with _COND:
            self._ocupado = False
            _COND.notify_all()


def es_fondo() -> bool:
    return bool(getattr(_LOCAL, "fondo", False))


def ceder_si_esperan() -> None:
    """Entre dos tandas de un cálculo de fondo: lo deja si alguien espera un turno."""
    if es_fondo() and _esperando:
        raise CedeElTurno


def en_fondo(calcular):
    """Ejecuta `calcular()` como cálculo de fondo, repitiéndolo si tuvo que ceder el turno."""
    while True:
        _LOCAL.fondo = True
        try:
            return calcular()
        except CedeElTurno:
            continue
        finally:
            _LOCAL.fondo = False
