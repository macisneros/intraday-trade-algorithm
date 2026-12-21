"""Ajustes separados para el modo básico y el modo avanzado de la interfaz (sin Streamlit).

El motor trabaja con una sola configuración: la del modo en el que está la interfaz. Lo que el modo
básico deja tocar en «Estilo» (los 🔧 Ajustes Avanzados que fija, por marco) se guarda aparte para cada modo:

- Al pasar a básico, se guarda una copia de esos ajustes como «perfil_avanzado» y se cargan los del
  básico (la primera vez el básico empieza con los mismos valores que el avanzado).
- Al volver a avanzado, se guarda lo del básico en «perfil_basico» y se restaura el avanzado tal cual.

Todo lo demás (los activos en radar, el marco temporal, tu dinero —capital, % de riesgo y cálculo de
acciones y Stop—, los avisos, métodos de Stop, filtros no mostrados en básico, alertas,
grabación…) es uno solo y vale para los dos modos: cambiarlo en un modo lo cambia en el otro. Los perfiles
guardados antes con «compartidos», «marco» o «notificaciones» se leen sin problema; esas partes
simplemente se ignoran.
"""

from __future__ import annotations

import copy

MARCOS = ("5m", "15m", "1h", "4h", "1D", "1W")

CLAVE_PERFIL = {"Avanzado": "perfil_avanzado", "Básico": "perfil_basico"}

# Ya no hay ajustes de primer nivel separados por modo: activos, dinero y avisos se comparten.
CLAVES_COMPARTIDAS: tuple[str, ...] = ()

# 🔧 Ajustes Avanzados que fija el «Estilo» del básico (web/src/ajustes/estilos.ts), por marco.
CLAVES_ESTILO = (
    "usar_umbral_personalizado",
    "umbral_veredicto",
    "chasing_chop_activo",
    "filtro_regimen_chop",
    "filtro_anti_chasing",
    "espacio_niveles_activo",
    "filtro_espacio_niveles",
    "filtro_calidad_vela",
    "exigir_alineacion_mtf",
    "confirmacion_senales_activa",
    "confirmacion_entrada_activa",
    "confirmacion_entrada_velas",
)

def foto_perfil(cfg: dict) -> dict:
    """Copia de lo que se guarda por modo (el «Estilo» de cada marco), tal como está ahora en `cfg`."""
    from nucleo import ajustes_avanzados

    avanzados = {}
    for m in MARCOS:
        av = ajustes_avanzados.valores_de_marco(cfg, m)
        avanzados[m] = {k: copy.deepcopy(av[k]) for k in CLAVES_ESTILO if k in av}
    return {"avanzados": avanzados}


def aplicar_perfil(cfg: dict, perfil: dict, cambiar_marco) -> None:
    """Devuelve a `cfg` el «Estilo» guardado en `perfil`. Solo escribe lo que cambia, para no crear entradas
    de marcos que no la tenían. Activos, marco, dinero y avisos son comunes y no se tocan (se ignoran si un
    perfil antiguo los trae). `cambiar_marco` se conserva en la firma por compatibilidad (ya no se usa)."""
    from nucleo import ajustes_avanzados

    if not isinstance(perfil, dict):
        return
    vigente = str(cfg.get("marco", "") or "")
    avz = perfil.get("avanzados") if isinstance(perfil.get("avanzados"), dict) else {}
    for m, vals in avz.items():
        if m not in MARCOS or not isinstance(vals, dict):
            continue
        actual = ajustes_avanzados.valores_de_marco(cfg, m)
        dif = {k: copy.deepcopy(v) for k, v in vals.items() if k in CLAVES_ESTILO and actual.get(k) != v}
        if dif:
            ajustes_avanzados.aplicar_a_config(cfg, m, dif, marco_vigente=vigente)


def cambiar_modo(cfg: dict, nuevo: str, cambiar_marco) -> bool:
    """Guarda los ajustes del modo que se deja y carga los del modo nuevo. False si no hay cambio."""
    previo = str(cfg.get("modo_interfaz", "Avanzado") or "Avanzado")
    if nuevo not in CLAVE_PERFIL or nuevo == previo:
        return False
    if previo in CLAVE_PERFIL:
        cfg[CLAVE_PERFIL[previo]] = foto_perfil(cfg)
    guardado = cfg.get(CLAVE_PERFIL[nuevo])
    if isinstance(guardado, dict) and guardado:
        aplicar_perfil(cfg, guardado, cambiar_marco)
    cfg["modo_interfaz"] = nuevo
    return True
