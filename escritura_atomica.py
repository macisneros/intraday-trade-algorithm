"""Escritura atómica de archivos: se escribe en un temporal de la misma carpeta y se reemplaza el destino.

Así un corte a mitad de escritura (Ctrl+C, apagón) o una lectura simultánea nunca ven un archivo a medias.
"""

from __future__ import annotations

import os
import tempfile


def escribir_bytes_atomico(ruta, datos: bytes, permisos: int | None = None) -> None:
    ruta = os.fspath(ruta)
    carpeta = os.path.dirname(ruta) or "."
    os.makedirs(carpeta, exist_ok=True)
    fd, ruta_tmp = tempfile.mkstemp(dir=carpeta, prefix="." + os.path.basename(ruta) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(datos)
            fh.flush()
            os.fsync(fh.fileno())
        if permisos is not None:
            os.chmod(ruta_tmp, permisos)
        os.replace(ruta_tmp, ruta)
    except BaseException:
        try:
            os.remove(ruta_tmp)
        except OSError:
            pass
        raise


def escribir_texto_atomico(ruta, texto: str, permisos: int | None = None) -> None:
    escribir_bytes_atomico(ruta, texto.encode("utf-8"), permisos=permisos)
