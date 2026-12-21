"""Ajustes separados para el modo básico y el modo avanzado de la interfaz (sin Streamlit).

El motor trabaja con una sola configuración: la del modo en el que está la interfaz. Lo que el modo
básico deja tocar (dinero, estilo y avisos) se guarda aparte para cada modo:

- Al pasar a básico, se guarda una copia de esos ajustes como «perfil_avanzado» y se cargan los del
  básico (la primera vez el básico empieza con los mismos valores que el avanzado).
- Al volver a avanzado, se guarda lo del básico en «perfil_basico» y se restaura el avanzado tal cual.

Todo lo demás (los activos en radar, el marco temporal, métodos de Stop, filtros no mostrados en básico, alertas,
grabación…) es uno solo y vale para los dos modos: añadir o quitar un activo, o cambiar de marco, en un
modo lo cambia en el otro. Los perfiles guardados antes con «tickers» o «marco» se leen sin problema;
esas claves simplemente se ignoran.
"""

from __future__ import annotations

import copy

MARCOS = ("5m", "15m", "1h", "4h", "1D", "1W")

CLAVE_PERFIL = {"Avanzado": "perfil_avanzado", "Básico": "perfil_basico"}

# Primer nivel que cambia el modo básico (2. Tu dinero y los interruptores de 4. Avisos). Los activos
# («tickers») NO están aquí: se comparten entre los dos modos.
CLAVES_COMPARTIDAS = (
    "capital",
    "riesgo_pct",
    "gestion_riesgo_activa",
    "ntfy_activo",
    "browser_notif_senales",
    "ntfy_marcos_vigilados",
    "ntfy_movil_senales",
)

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

# 🔔 Notificaciones por marco que toca el básico.
CLAVES_AVISOS_MARCO = ("ntfy_alertar_senales", "ntfy_tipo_senal")


def foto_perfil(cfg: dict) -> dict:
    """Copia de lo que el modo básico puede cambiar, tal como está ahora en `cfg`."""
    from nucleo import ajustes_avanzados, ajustes_notificaciones

    avanzados = {}
    avisos = {}
    for m in MARCOS:
        av = ajustes_avanzados.valores_de_marco(cfg, m)
        avanzados[m] = {k: copy.deepcopy(av[k]) for k in CLAVES_ESTILO if k in av}
        nt = ajustes_notificaciones.valores_de_marco(cfg, m)
        avisos[m] = {k: copy.deepcopy(nt[k]) for k in CLAVES_AVISOS_MARCO if k in nt}
    return {
        "compartidos": {k: copy.deepcopy(cfg[k]) for k in CLAVES_COMPARTIDAS if k in cfg},
        "avanzados": avanzados,
        "notificaciones": avisos,
    }


def aplicar_perfil(cfg: dict, perfil: dict, cambiar_marco) -> None:
    """Devuelve a `cfg` los valores de `perfil`. Solo escribe lo que cambia, para no crear entradas de
    marcos que no la tenían. `cambiar_marco` se conserva en la firma por compatibilidad (ya no se usa)."""
    from nucleo import ajustes_avanzados, ajustes_notificaciones

    if not isinstance(perfil, dict):
        return
    # El marco es común a los dos modos: no se cambia al pasar de uno a otro (se ignora «marco» si existe).
    comp = perfil.get("compartidos") if isinstance(perfil.get("compartidos"), dict) else {}
    for k in CLAVES_COMPARTIDAS:
        if k in comp:
            cfg[k] = copy.deepcopy(comp[k])
    vigente = str(cfg.get("marco", "") or "")
    avz = perfil.get("avanzados") if isinstance(perfil.get("avanzados"), dict) else {}
    for m, vals in avz.items():
        if m not in MARCOS or not isinstance(vals, dict):
            continue
        actual = ajustes_avanzados.valores_de_marco(cfg, m)
        dif = {k: copy.deepcopy(v) for k, v in vals.items() if k in CLAVES_ESTILO and actual.get(k) != v}
        if dif:
            ajustes_avanzados.aplicar_a_config(cfg, m, dif, marco_vigente=vigente)
    ntf = perfil.get("notificaciones") if isinstance(perfil.get("notificaciones"), dict) else {}
    for m, vals in ntf.items():
        if m not in MARCOS or not isinstance(vals, dict):
            continue
        actual = ajustes_notificaciones.valores_de_marco(cfg, m)
        dif = {k: copy.deepcopy(v) for k, v in vals.items() if k in CLAVES_AVISOS_MARCO and actual.get(k) != v}
        if dif:
            ajustes_notificaciones.aplicar_a_config(cfg, m, dif, marco_vigente=vigente)
    ajustes_notificaciones.recomputar_mov_marcos(cfg)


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
