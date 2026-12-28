"""📱 🌐 Por dónde llegan los avisos: un solo canal del móvil y uno del navegador, comunes a 🔔 Notificaciones y a
🎯 Alertas de precio (los botones de la cabecera).

El archivo sigue guardando una clave por cada tipo de aviso, como siempre; aquí se mantienen iguales. Si venían
distintas (de antes de los botones, o de un archivo o un Chunckie antiguo), el canal cuenta como encendido: es mejor
recibir un aviso de más que perder uno.
"""

from __future__ import annotations

PAREJAS = (
    ("ntfy_movil_senales", "ntfy_movil_alertas"),
    ("browser_notif_senales", "browser_notif_alertas"),
)


def emparejar(valores: dict, presentes=None) -> dict:
    """Iguala en `valores` las dos claves de cada canal. Si solo una está escrita (en `presentes`, o en los propios
    `valores`), la otra la copia; un canal del que no se dice nada no se toca."""
    donde = valores if presentes is None else presentes
    for pareja in PAREJAS:
        escritas = [k for k in pareja if k in donde and k in valores]
        if escritas:
            encendido = any(bool(valores[k]) for k in escritas)
            for k in pareja:
                valores[k] = encendido
    return valores
