"""Ajustes separados para el modo básico y el modo avanzado de la interfaz (sin Streamlit).

El motor trabaja con una sola configuración: la del modo en el que está la interfaz. Lo que el modo
básico deja tocar en «Estilo» (los 🔧 Ajustes Avanzados que fija, por marco) se guarda aparte para cada modo:

- Al pasar a básico, se guarda una copia de esos ajustes como «perfil_avanzado» y se cargan los del
  básico (la primera vez el básico empieza con los mismos valores que el avanzado).
- Al volver a avanzado, se guarda lo del básico en «perfil_basico» y se restaura el avanzado tal cual.
- Los marcos de «basico_marcos_avanzado» (interruptor «Usar configuración del modo avanzado en…» del básico)
  usan en los dos modos los ajustes del avanzado; su «Estilo» del básico queda guardado para al apagarlo.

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

def marcos_con_avanzado(cfg: dict) -> list[str]:
    """Marcos que en modo básico usan los ajustes del modo avanzado."""
    lista = cfg.get("basico_marcos_avanzado")
    return [m for m in MARCOS if m in lista] if isinstance(lista, (list, tuple)) else []


def _avanzados_de(perfil) -> dict:
    avz = perfil.get("avanzados") if isinstance(perfil, dict) else None
    return avz if isinstance(avz, dict) else {}


def _foto_basico(cfg: dict) -> dict:
    """Perfil del básico: lo que hay ahora, salvo en los marcos que usan el avanzado, que conservan su «Estilo»."""
    foto = foto_perfil(cfg)
    previo = _avanzados_de(cfg.get("perfil_basico"))
    for m in marcos_con_avanzado(cfg):
        if isinstance(previo.get(m), dict):
            foto["avanzados"][m] = copy.deepcopy(previo[m])
        else:
            foto["avanzados"].pop(m, None)
    return foto


def usar_avanzado_en_marco(cfg: dict, marco: str, activo: bool) -> bool:
    """Enciende o apaga en `marco` el uso de los ajustes del modo avanzado desde el básico. False si ya estaba así."""
    if marco not in MARCOS:
        raise ValueError(f"marco inválido; valores válidos: {', '.join(MARCOS)}")
    lista = marcos_con_avanzado(cfg)
    if (marco in lista) == bool(activo):
        return False
    en_basico = str(cfg.get("modo_interfaz", "Avanzado") or "Avanzado") == "Básico"
    if activo and en_basico:
        # El «Estilo» que tenía este marco se guarda para recuperarlo al apagarlo.
        cfg["perfil_basico"] = _foto_basico(cfg)
    cfg["basico_marcos_avanzado"] = [m for m in MARCOS if (m in lista or m == marco) and (activo or m != marco)]
    if en_basico:
        vals = _avanzados_de(cfg.get("perfil_avanzado" if activo else "perfil_basico")).get(marco)
        if isinstance(vals, dict):
            aplicar_perfil(cfg, {"avanzados": {marco: vals}}, None)
    return True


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
        cfg[CLAVE_PERFIL[previo]] = _foto_basico(cfg) if previo == "Básico" else foto_perfil(cfg)
    guardado = cfg.get(CLAVE_PERFIL[nuevo])
    if nuevo == "Básico" and isinstance(guardado, dict):
        # Los marcos que usan el avanzado se quedan con lo que ya hay (los ajustes del modo avanzado).
        usan = marcos_con_avanzado(cfg)
        guardado = {"avanzados": {m: v for m, v in _avanzados_de(guardado).items() if m not in usan}}
    if isinstance(guardado, dict) and guardado:
        aplicar_perfil(cfg, guardado, cambiar_marco)
    cfg["modo_interfaz"] = nuevo
    return True
