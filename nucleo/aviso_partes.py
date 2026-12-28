"""🪜 Aviso de «toca otra parte» de los portafolios guardados con una ⏳ estrategia de entrada (`estrategia_entrada`).

El motor lo revisa en cada ciclo y avisa una sola vez por parte (cada compra empieza una nueva) cuando un activo con
compras por hacer pasa a cumplir su condición o ya esperó demasiado (`max_espera`). Solo los portafolios de 4h, 1D y 1W
en marcha y con su botón 🔔 encendido (`avisar` de la captura, encendido por defecto). Sin estrategia («Cuando quieras») no
avisa: la parte siempre toca. Nada se compra solo.

«Compras por hacer»: lo que dice «Qué hacer», medido por lo invertido (no por cuántas compras: muchas de $1 no terminan un
activo), sin haber salido de él (`vendidas`). Es una copia de la regla de la web (`seguimiento.ts`), que es la que manda.
Este módulo NO importa streamlit.
"""
from __future__ import annotations

import logging

from nucleo import calendario_resultados, capturas_portafolio, estrategia_entrada, rentabilidad_portafolio as rp, seguimiento_portafolio as sp

_log = logging.getLogger(__name__)
MARCOS = ("4h", "1D", "1W")


def pendientes(captura: dict, todas: list[dict], precio_de, fraccionadas: bool = False) -> set[str]:
    """Los activos de compra de ese portafolio a los que aún les queda algo por comprar, medido por lo invertido como «Qué
    hacer» (`web/src/portafolio/seguimiento.ts`): por debajo de su peso más allá de su margen y con dinero para una acción
    (o, con acciones fraccionadas, para $1). Así, muchas compras pequeñas no dan por terminado un activo."""
    o = captura.get("optimizacion") or {}
    filas = (o.get("resultado") or {}).get("filas") or []
    pesos = {str(f.get("Ticker")): float(f.get("Peso óptimo") or 0) for f in filas if (f.get("Peso óptimo") or 0) >= 0.05 and str(f.get("Dirección") or "Compra") != "Venta"}
    n = o.get("partes") or 1
    por = o.get("partes_activo") or {}
    desde = o.get("partes_desde") or {}
    suyas = [p for p in sp.posiciones_de(captura["id"], todas) if rp.abierta(p) and p.get("direccion") != "SHORT" and p["ticker"] in pesos]
    try:
        fuera = sp.vendidas(captura["id"], todas, captura, capturas_portafolio.capital_de(captura), precio_de)
    except Exception:
        _log.exception("Ventas del portafolio %s", captura.get("id"))
        fuera = {}
    monto = (capturas_portafolio.capital_de(captura) or 0.0) + sp.ganado(captura["id"], todas)
    if monto <= 0:
        return set()

    def precio(t: str, respaldo: float = 0.0) -> float:
        try:
            x = float(precio_de(t) or 0.0)
        except Exception:
            x = 0.0
        return x if x > 0 else respaldo

    hay = {t: sum(float(p.get("cantidad") or 0) for p in suyas if p["ticker"] == t) for t in pesos}
    coste = sum(float(p.get("cantidad") or 0) * float(p.get("precio_entrada") or 0) for p in suyas)
    precios = {t: precio(t, next((float(p.get("precio_entrada") or 0) for p in suyas if p["ticker"] == t), 0.0)) for t in pesos}
    valor = sum(hay[t] * precios[t] for t in pesos)
    base = valor * monto / coste if coste > monto else max(monto + valor - coste, valor)
    out = set()
    for t, peso in pesos.items():
        if fuera.get((t, False)) or not precios[t] or base <= 0:
            continue
        partes = int(por.get(t, n) or 1)
        objetivo = base * peso / 100.0 / precios[t]
        nuevas = sum(sp.acciones_desde(p, desde.get(t)) for p in suyas if p["ticker"] == t)
        antes = max(0.0, hay[t] - nuevas)
        compras = sum(sp.compras_hechas(p, desde.get(t)) for p in suyas if p["ticker"] == t)
        llevas = (hay[t] - antes) * partes / (objetivo - antes) if objetivo > antes else float(partes)
        # Como en «Qué hacer»: hechas tantas compras como partes y con 3/4 de lo que toca, ya entró del todo.
        acabado = llevas >= partes - 1e-6 or (compras >= partes and llevas >= max(partes - 1, 0.75 * partes))
        banda = min(5.0, peso / 4.0)
        # Media parte de lo que se reparte de verdad (lo que faltaba al elegirlas), como en «Qué hacer».
        reparto = max(0.0, peso - 100.0 * antes * precios[t] / base)
        margen = banda if acabado or partes <= 1 else min(banda, reparto / partes / 2.0)
        falta = peso - 100.0 * hay[t] * precios[t] / base
        faltan = objetivo - hay[t]
        if falta > margen and (faltan * precios[t] >= 1.0 if fraccionadas else faltan >= 1.0 - 1e-6):
            out.add(t)
    return out


def avisos(marcos: list[str], todas: list[dict], diarios: dict, precio_de, senales_de, fraccionadas: bool = False) -> list[dict]:
    """Los avisos que tocan ahora: {clave, firma, titulo, mensaje}. `senales_de(marco)`: {ticker: veredicto} de ese marco."""
    out: list[dict] = []
    for c in capturas_portafolio.listar():
        if c.get("cerrado") or c.get("avisar") is False or c.get("marco") not in marcos:
            continue
        cfg = estrategia_entrada.normalizar(c.get("entrada"))
        if not estrategia_entrada.activa(cfg):
            continue
        quedan = pendientes(c, todas, precio_de, fraccionadas)
        if not quedan:
            continue
        senales = senales_de(c["marco"]) if estrategia_entrada.usa_senal(cfg) else {}
        suyas = sp.posiciones_de(c["id"], todas)
        resultados = calendario_resultados.fechas_proximas(sorted(quedan)) if estrategia_entrada.usa(cfg, "resultados") else {}
        estado = estrategia_entrada.estado(cfg, c, suyas, diarios, precio_de, senales.get, con_toca=True, resultados_de=resultados.get)
        nombre = capturas_portafolio.etiqueta(c)
        for t in sorted(quedan):
            e = estado.get(t)
            if not e or e["espera"]:
                continue
            por_que = f"llevas {e['dias']} días esperando, así que toca igual" if e.get("forzada") else e["texto"]
            out.append(
                {
                    "clave": f"{c['id']}|{t}",
                    # Una vez por parte: la siguiente compra cambia desde dónde se mide.
                    "firma": e.get("desde") or "primera",
                    "titulo": f"🪜 Toca otra parte · {t}",
                    "mensaje": (
                        f"🪜 {nombre} ({c['marco']}): toca la siguiente parte de {t} ({por_que}).\n"
                        "Cuando la compres, apúntala en Portafolio con «📝 Registrar compras»."
                    ),
                }
            )
    return out
