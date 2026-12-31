"""🔑 La clave de la Consola de Claude de quien usa esta copia de la app: cada persona pone la suya y gasta de su cuenta.

Va sola en `<carpeta del motor>/ia_clave.json`, que solo puede leer su usuario del equipo: ni en los ajustes, ni en los
Chunckies, ni en lo que se exporta, ni en ninguna respuesta de la API. Sin clave propia vale la cuenta conectada en el equipo
(`ANTHROPIC_API_KEY` o `ant auth login`), y el panel lo dice.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from escritura_atomica import escribir_texto_atomico
from nucleo import motor_estado

_FORMA = re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,300}")
CUENTA_DEL_EQUIPO = "equipo"


def _ruta() -> Path:
    return motor_estado.carpeta_comun() / "ia_clave.json"


def valida(clave: str) -> bool:
    return bool(_FORMA.fullmatch(clave))


def leer() -> str | None:
    """None si no hay. Un archivo que no se puede leer falla: usar en su lugar la cuenta del equipo gastaría de otra persona."""
    try:
        texto = _ruta().read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    clave = str(json.loads(texto).get("clave") or "")
    if not valida(clave):
        raise ValueError("La clave guardada está dañada.")
    return clave


def guardar(clave: str) -> None:
    escribir_texto_atomico(_ruta(), json.dumps({"clave": clave}), permisos=0o600)


def quitar() -> None:
    _ruta().unlink(missing_ok=True)


def cuenta(clave: str | None) -> str:
    """Con qué nombre se apunta el gasto: una huella, de la que no se puede sacar la clave."""
    return hashlib.sha256(clave.encode()).hexdigest()[:16] if clave else CUENTA_DEL_EQUIPO
