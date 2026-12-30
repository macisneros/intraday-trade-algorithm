"""🤖 Los datos que se envían a Claude en «Analizar con IA»: lo que la app ya tiene calculado, resumido.

Nunca van el capital, las acciones, lo ganado en dinero, las notas ni nada que diga quién eres: los resultados, en %. Lo que se
envió se guarda con cada análisis, y el panel lo enseña.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
import math

import pandas as pd

from api.lectura_segura import leer_con_reintento, leer_paquete_datos_vivo_seguro
from api.seguridad import sanear_respuesta
from nucleo import calendario_resultados, config_persistencia, diario_metricas, eventos_macro, macro_automatico, noticias, pares, riesgo_correlacionado
from nucleo.ia_cliente import MAX_ORDEN
from positions_manager import TZ_NY, PositionManager

MARCOS = ("5m", "15m", "1h", "4h", "1D", "1W")
N_VELAS = 24
MAX_CIERRES = 40
_VACIO = (None, "", "-")
INDICES = ("SPY", "QQQ")
MIN_SECTOR = 3


def _n(v, dec: int = 2) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return round(f, dec) if math.isfinite(f) else None


def _precio(v) -> float | None:
    f = _n(v, 6)
    return None if f is None else round(f, 2 if abs(f) >= 1 else 5)


def _limpio(d: dict) -> dict:
    return {k: v for k, v in d.items() if v not in _VACIO and v != {} and v != []}


def _hora(t) -> str:
    return pd.Timestamp(int(t), unit="s").strftime("%m-%d %H:%M")


def _pct(desde, hasta) -> float | None:
    a, b = _n(desde, 6), _n(hasta, 6)
    return None if not a or b is None else round((b / a - 1) * 100, 2)


def _ahora() -> pd.Timestamp:
    return pd.Timestamp.now(tz=TZ_NY)


def _senales(ticker: str, marco: str) -> tuple[dict, dict, dict]:
    """(la señal en cada marco, los votos en `marco`, la señal del SPY y el QQQ), como en el Radar."""
    from api.rutas.radar import obtener_radar

    por_marco, votos, indices = {}, {}, {i: {} for i in INDICES}
    for m in MARCOS:
        try:
            r = obtener_radar(m, sin_heatmaps=m != marco)
        except Exception:
            continue

        def de(filas) -> dict:
            return next((f for f in filas or [] if str(f.get("Ticker", "")).upper() == ticker), {})

        if m in (marco, "1h", "1D"):
            for i in INDICES:
                f = next((x for x in getattr(r, "basico_filas", None) or [] if str(x.get("Ticker", "")).upper() == i), None)
                if f:
                    indices[i][m] = f"{f.get('Veredicto')} ({_n(f.get('Confluencia'))})"
        fila = {**de(getattr(r, "resumen_filas", None)), **de(getattr(r, "basico_filas", None))}
        if not fila:
            continue
        campos = {
            "veredicto": fila.get("Veredicto"),
            "confluencia": _n(fila.get("Confluencia")),
            "setup": fila.get("Setup"),
            "regimen": fila.get("Regimen"),
            "prob_exito": fila.get("Prob_1R"),
        }
        if m == marco:
            campos |= {
                "espacio_libre": fila.get("Espacio"),
                "extension_en_atr": _n(fila.get("Ext_ATR")),
                "volumen_relativo": _n(fila.get("RVOL")),
                "divergencia": fila.get("Divergencia"),
                "impulso": fila.get("Impulso"),
            }
            votos = {
                k: v
                for origen in ("heatmap_estrategias", "heatmap_indicadores")
                for k, v in de(getattr(r, origen, None)).items()
                if k != "Ticker"
            }
        por_marco[m] = _limpio(campos)
    return por_marco, votos, indices


def _grafico(ticker: str, marco: str):
    from api.rutas.grafico import obtener_grafico

    return obtener_grafico(
        ticker, marco, n_velas=120, niveles_htf=True, perfil_volumen=False, inferior="volumen", solo_activo_avisos=True,
        activos_avisos="", desde_fecha="", desde_hora="", hasta_fecha="", hasta_hora="",
    )


def _mercado(g, marco: str) -> dict:
    velas = [v if isinstance(v, dict) else v.model_dump() for v in g.velas]
    series = g.series if isinstance(g.series, dict) else g.series.model_dump()

    def ultimo(nombre: str) -> float | None:
        serie = series.get(nombre) or []
        p = serie[-1] if serie else {}
        return _n(p.get("value") if isinstance(p, dict) else None, 4)

    cierre = _precio(g.ultimo_cierre)
    dic = lambda x: x if isinstance(x, dict) else x.model_dump()  # noqa: E731
    niveles = [
        {"nivel": str(x["nombre"]), "precio": _precio(x["valor"]), "a_pct": _pct(cierre, x["valor"])} for x in map(dic, g.niveles_clave or [])
    ]
    niveles += [
        {"nivel": f"{x['tipo']} ({', '.join(x['marcos'])})", "precio": _precio(x["nivel"]), "a_pct": _pct(cierre, x["nivel"])}
        for x in map(dic, g.niveles_htf or [])
    ]
    rec = dic(g.recorrido) if g.recorrido else {}
    recorrido = None
    if rec.get("es_hoy") and rec.get("atr_diario"):
        recorrido = round((rec["maximo"] - rec["minimo"]) / rec["atr_diario"] * 100)
    intradia = marco not in ("1D", "1W")
    return _limpio(
        {
            "ultimo_cierre": cierre,
            "vwap": _precio(ultimo("vwap")) if intradia else None,
            "ema9": _precio(ultimo("ema9")),
            "ema21": _precio(ultimo("ema21")),
            "atr_14": _n(ultimo("atr"), 3),
            "fuerza_frente_al_spy_pct": _n(ultimo("fuerza")),
            "atr_diario_recorrido_hoy_pct": recorrido,
            "rango_de_apertura": [_precio(g.orb_low), _precio(g.orb_high)] if intradia and g.orb_high and pares.clase(g.ticker) in ("", "indice") else None,
            "niveles": niveles,
            "ultimas_velas": {
                "columnas": "hora NY, apertura, máximo, mínimo, cierre, volumen",
                "filas": [
                    [_hora(v["time"]), *(_precio(v[k]) for k in ("open", "high", "low", "close")), _n(v.get("volume"), 0)]
                    for v in velas[-N_VELAS:]
                ],
            },
        }
    )


def _eventos(ticker: str, params: dict) -> list[dict]:
    """Los de hoy y los próximos 3 días que afectan a ese activo; sin él, todos. Con 🌐 Contexto Macro apagado, también."""
    hoy = _ahora().normalize()
    salida = []
    for i in range(4):
        dia = (hoy + pd.Timedelta(days=i)).strftime("%Y-%m-%d")
        for e in eventos_macro.activos_del_dia(params.get("eventos_macro"), dia):
            if ticker and not eventos_macro._afecta(e, ticker):
                continue
            # Una fila sin fecha es de todos los días: basta una vez.
            if i and not str(e.get("fecha") or "").strip():
                continue
            salida.append({"dia": dia, "hora_ny": e.get("hora_ny"), "evento": e.get("evento"), "impacto": e.get("impacto")})
    return salida[:12]


def _resultados(ticker: str) -> str | None:
    d = calendario_resultados.fechas_proximas([ticker]).get(ticker)
    return f"{d.isoformat()} (en {(d - _ahora().date()).days} días)" if isinstance(d, date) else None


def _cerradas() -> list[dict]:
    todas = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or []
    ops = [
        p for p in todas
        if str(p.get("estado", "")).upper() == "CERRADA" and not p.get("ficticia") and _n(p.get("pnl_usd_realizado")) is not None
    ]
    return sorted(diario_metricas.unir_parciales(ops), key=lambda p: str(p.get("salida_ts") or ""))


def _resumen(ops: list[dict]) -> dict | None:
    if not ops:
        return None
    ganadas = [p for p in ops if (_n(p.get("pnl_usd_realizado")) or 0) > 0]
    perdidas = [p for p in ops if (_n(p.get("pnl_usd_realizado")) or 0) < 0]
    return _limpio(
        {
            "operaciones": len(ops),
            "ganadoras": len(ganadas),
            "resultado_medio_pct": _n(diario_metricas.pnl_pct_invertido(ops)),
            "media_ganadoras_pct": _n(diario_metricas.pnl_pct_invertido(ganadas)),
            "media_perdedoras_pct": _n(diario_metricas.pnl_pct_invertido(perdidas)),
        }
    )


def _tramo(p: dict) -> str:
    return diario_metricas._tramo_hora(diario_metricas._ts(p.get("entrada_ts")))


def _historial(ticker: str, direccion: str, marco: str) -> dict:
    ops = [p for p in _cerradas() if str(p.get("direccion", "LONG")).upper() == direccion]
    ahora = diario_metricas._tramo_hora(_ahora())
    return _limpio(
        {
            "en_esta_direccion": _resumen(ops),
            "en_este_activo": _resumen([p for p in ops if str(p.get("ticker", "")).upper() == ticker]),
            "en_este_marco": _resumen([p for p in ops if p.get("marco") == marco]),
            f"entrando a esta hora ({ahora})": _resumen([p for p in ops if _tramo(p) == ahora]),
        }
    )


def _precio_en_vivo(ticker: str, marco: str) -> float | None:
    """El de la vela en curso, si Yahoo lo da ahora."""
    from api.rutas.grafico import _preparar_fantasma

    try:
        ctx = _preparar_fantasma(ticker, marco)
        return None if ctx.motivo or ctx.viva is None else _precio(ctx.real["close"])
    except Exception:
        return None


def params_y_marco() -> tuple[dict, str]:
    from api.rutas.posiciones import _cargar_params_y_foto

    params, _ = _cargar_params_y_foto()
    cfg = leer_con_reintento(config_persistencia.cargar_configuracion, por_defecto=None)
    if isinstance(cfg, dict) and "eventos_macro" in cfg:
        params["eventos_macro"] = cfg["eventos_macro"]
    return params, str(params.get("marco") or "5m")


def _velas_publicadas() -> dict:
    """{activo: {marco: velas}}, con las diarias."""
    _, paquete = leer_paquete_datos_vivo_seguro()
    intra, dias = ((paquete or {}).get(k) or {} for k in ("intra", "diario"))
    return {tk: {**(intra.get(tk) or {}), **(dias.get(tk) or {})} for tk in {*intra, *dias}}


def _mercado_general(ticker: str, senales_indices: dict) -> tuple[dict, dict]:
    """(el SPY, el QQQ y el VIX; cómo van hoy los demás activos del Radar de su mismo sector)."""
    velas = _velas_publicadas()
    reg = macro_automatico.detectar(velas) or {}
    general = _limpio(
        {
            "dia_de_los_datos": reg.get("fecha_ref"),
            "tipo_de_dia": str(reg.get("regimen") or "").replace("_", " ").lower(),
            "vix_al_cierre_anterior": reg.get("vix"),
            **{
                m["ticker"]: {"cambio_del_dia_pct": m["cambio_pct"], "sobre_su_media_de_20_dias": m["sobre_media"], "senal": senales_indices.get(m["ticker"])}
                for m in reg.get("indices") or []
            },
        }
    )
    sectores = riesgo_correlacionado.sectores_conocidos([ticker, *velas])
    sector = sectores.get(ticker) or ""
    # En divisas, «subir» depende de qué moneda va delante: su media no dice nada.
    if sector in ("", riesgo_correlacionado.ps.SIN_SECTOR) or pares.clase(ticker) == pares.DIVISA:
        return general, {}
    # Solo los que tienen velas de esa misma sesión: el cambio de otro día no se mezcla.
    medidas = [macro_automatico._medir_indice(velas, tk) for tk in velas if tk != ticker and sectores.get(tk) == sector]
    hoy = [m["cambio_pct"] for m in medidas if m and m["fecha_ref"] == reg.get("fecha_ref")]
    if len(hoy) < MIN_SECTOR:
        return general, {"nombre": sector}
    return general, {
        "nombre": sector,
        "otros_activos_del_radar": len(hoy),
        "suben": sum(x > 0 for x in hoy),
        "cambio_medio_del_dia_pct": round(sum(hoy) / len(hoy), 2),
    }


def _otras_posiciones(ticker: str, pos_id: str) -> list[dict]:
    """Qué más tiene abierto de verdad: solo el activo, el sector y si es compra o venta."""
    todas = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or []
    otras = [p for p in todas if str(p.get("estado", "")).upper() == "ABIERTA" and not p.get("ficticia") and p.get("id") != pos_id]
    sectores = riesgo_correlacionado.sectores_conocidos([p.get("ticker") for p in otras])
    pares_vistos = dict.fromkeys(
        (str(p.get("ticker") or "").upper(), "COMPRA" if str(p.get("direccion", "LONG")).upper() == "LONG" else "VENTA") for p in otras
    )
    return [{"activo": tk, "direccion": d, "sector": sectores.get(tk)} for tk, d in list(pares_vistos)[:20]]


def _noticias(ticker: str) -> list[dict] | str:
    lista = noticias.titulares(ticker)
    if lista is None:
        return "no se pudieron leer"
    return lista or f"ninguna en las últimas {noticias.HORAS} horas"


def _base(ticker: str, direccion: str, marco: str, params: dict, g, pos_id: str = "") -> dict:
    senales, votos, indices = _senales(ticker, marco)
    try:
        general, sector = _mercado_general(ticker, indices)
    except Exception:
        general, sector = {}, {}
    # Lo que tus reglas piden para que haya veredicto.
    return {
        "ahora_ny": _ahora().strftime("%Y-%m-%d %H:%M"),
        "activo": ticker,
        "direccion": "COMPRA" if direccion == "LONG" else "VENTA",
        "marco": marco,
        "umbral_de_confluencia_para_dar_senal": _n(g.umbral_veredicto),
        "senal_por_marco": senales,
        "votos_en_su_marco": votos,
        "precio_y_niveles": _mercado(g, marco),
        "mercado_general": general,
        "su_sector": sector,
        "tus_otras_posiciones_abiertas": _otras_posiciones(ticker, pos_id),
        "eventos_proximos": _eventos(ticker, params),
        "proximos_resultados": _resultados(ticker),
        "noticias": _noticias(ticker),
        "tus_operaciones_cerradas": _historial(ticker, direccion, marco),
    }


class SinDatos(Exception):
    pass


def _grafico_o_error(ticker: str, marco: str):
    g = _grafico(ticker, marco)
    if not g.disponible or not g.velas:
        raise SinDatos(g.motivo or f"No hay velas de {ticker} en {marco}.")
    return g


def _riesgo(precio: float | None, sl, tp, signo: int) -> dict:
    p, s, t = _n(precio, 6), _n(sl, 6), _n(tp, 6)
    arriesga = (p - s) * signo if p and s else None
    gana = (t - p) * signo if p and t else None
    return _limpio(
        {
            "stop": _precio(sl),
            "objetivo": _precio(tp),
            "hasta_el_stop_pct": _n(arriesga / p * 100) if arriesga is not None else None,
            "hasta_el_objetivo_pct": _n(gana / p * 100) if gana is not None else None,
            "beneficio_entre_riesgo": _n(gana / arriesga) if gana is not None and arriesga and arriesga > 0 else None,
        }
    )


def entrada(ticker: str, direccion: str) -> tuple[dict, dict]:
    """(lo que se envía, lo que hace falta para ver luego cómo acabó)."""
    from api.rutas.posiciones import obtener_plan_radar

    params, marco = params_y_marco()
    g = _grafico_o_error(ticker, marco)
    signo = 1 if direccion == "LONG" else -1
    plan = {}
    try:
        plan = obtener_plan_radar(ticker=ticker, direccion=direccion, ficticia=False, apalancamiento=None).get("plan") or {}
    except Exception:
        plan = {}
    cierre = _n(g.ultimo_cierre, 6)
    vivo = _precio_en_vivo(ticker, marco)
    precio = vivo or _n(plan.get("precio_entrada"), 6) or cierre
    sl, tp = _n(plan.get("sl"), 6), _n(plan.get("tp"), 6)
    ref = _n(plan.get("precio_entrada"), 6)
    if ref and precio:
        # El Stop y el objetivo de la app salen del último cierre: con el precio de ahora se mueven lo mismo.
        sl, tp = (sl + precio - ref if sl else None), (tp + precio - ref if tp else None)
    datos = _base(ticker, direccion, marco, params, g)
    datos["entrada"] = _limpio(
        {"precio_de_ahora": _precio(precio), "es_precio_en_vivo": vivo is not None, "niveles_que_propone_la_app": _riesgo(precio, sl, tp, signo)}
    )
    seg = {"precio": _precio(precio), "sl": _precio(sl), "tp": _precio(tp), "desde": _ahora().isoformat()}
    return sanear_respuesta(_limpio(datos)), {"marco": marco, "datos_id": g.datos_id, "seguimiento": seg, "firma": []}


_COMUNES = ("ahora_ny", "marco", "umbral_de_confluencia_para_dar_senal", "mercado_general", "tus_otras_posiciones_abiertas")


def _para_comparar(d: dict, breve: bool) -> dict:
    """De una entrada, lo que decide: sin velas ni votos. `breve`, con muchos activos: de los otros marcos, solo la señal."""
    precio = {k: v for k, v in (d.get("precio_y_niveles") or {}).items() if k != "ultimas_velas"}
    precio["niveles"] = sorted(precio.get("niveles") or [], key=lambda n: abs(n.get("a_pct") or 0))[: 3 if breve else 6]
    senales, titulares = d.get("senal_por_marco") or {}, d.get("noticias")
    if breve:
        senales = {m: v if m == d["marco"] else f"{v.get('veredicto')} ({v.get('confluencia')})" for m, v in senales.items()}
        precio = {k: v for k, v in precio.items() if k not in ("ema9", "ema21", "vwap", "rango_de_apertura")}
    if isinstance(titulares, list):
        titulares = [{k: n[k] for k in ("hace_minutos", "titular")} for n in titulares[: 2 if breve else 4]]
    return _limpio(
        {
            "activo": d["activo"],
            "direccion": d["direccion"],
            "senal_por_marco": senales,
            "precio_y_niveles": _limpio(precio),
            "entrada": d.get("entrada"),
            "su_sector": (d.get("su_sector") or {}).get("nombre") if breve else d.get("su_sector"),
            "proximos_resultados": d.get("proximos_resultados"),
            "noticias": titulares,
        }
    )


def comparar(activos: list[tuple[str, str]]) -> tuple[dict, dict]:
    """Las entradas que se quieran en una sola petición: lo común, una vez; de cada activo, un resumen. Los que no tienen velas
    ahora se quedan fuera (`sin_datos`)."""

    def leer(x: tuple[str, str]):
        try:
            return entrada(*x)
        except SinDatos:
            return None

    # Por orden alfabético: da igual en qué orden se marquen, y el primero no sale favorecido.
    activos = sorted(activos)
    # El primero deja calculado lo que comparten todos; los demás casi solo esperan a Yahoo, y van varios a la vez.
    primero = leer(activos[0])
    with ThreadPoolExecutor(max_workers=6) as hilos:
        leidos = [primero, *hilos.map(leer, activos[1:])]
    con_datos = [x for x in leidos if x]
    if not con_datos:
        raise SinDatos("Ahora no hay velas de ninguno de esos activos.")
    breve = len(con_datos) > MAX_ORDEN
    eventos, sectores, firma = {}, {}, []
    for d, extra in con_datos:
        for e in d.get("eventos_proximos") or []:
            eventos.setdefault((e["dia"], e.get("hora_ny"), e.get("evento")), {**e, "afecta_a": []})["afecta_a"].append(d["activo"])
        if (sec := d.get("su_sector") or {}).get("suben") is not None:
            sectores.setdefault(sec["nombre"], sec)
        titulares = d.get("noticias")
        firma += [d["activo"], d["direccion"], extra["datos_id"], [n["titular"] for n in titulares] if isinstance(titulares, list) else []]
    for e in eventos.values():
        if len(e["afecta_a"]) == len(con_datos):
            e["afecta_a"] = "todos"
    datos = {
        **{k: con_datos[0][0][k] for k in _COMUNES if k in con_datos[0][0]},
        "sectores_hoy": list(sectores.values()) if breve else [],
        "eventos_proximos": list(eventos.values()),
        "activos": [_para_comparar(d, breve) for d, _ in con_datos],
    }
    return _limpio(datos), {
        "marco": datos["marco"], "datos_id": "", "ticker": ",".join(tk for tk, _ in activos), "direccion": "", "seguimiento": {}, "firma": firma,
        "sin_datos": [tk for (tk, _), x in zip(activos, leidos) if not x],
    }


def posicion(pos_id: str) -> tuple[dict, dict]:
    from api.rutas.posiciones import _cargar_params_y_foto, _evaluar_contexto

    todas = leer_con_reintento(PositionManager.cargar_posiciones, por_defecto=[]) or []
    pos = next((p for p in todas if p.get("id") == pos_id and str(p.get("estado", "")).upper() == "ABIERTA"), None)
    if pos is None:
        raise SinDatos("Esa posición ya no está abierta.")
    evs = _evaluar_contexto(todas, *_cargar_params_y_foto())[0]
    ev = next((e for e in evs if e.get("id") == pos_id), pos)
    params, marco_cfg = params_y_marco()
    ticker, marco = str(pos["ticker"]).upper(), str(pos.get("marco") or marco_cfg)
    direccion = str(pos.get("direccion", "LONG")).upper()
    signo = 1 if direccion == "LONG" else -1
    g = _grafico_o_error(ticker, marco)
    precio, ent = _n(ev.get("precio_actual"), 6) or _n(g.ultimo_cierre, 6), float(pos["precio_entrada"])
    datos = _base(ticker, direccion, marco, params, g, pos_id)
    abierta = next((x if isinstance(x, dict) else x.model_dump() for x in g.posiciones or [] if (x.get("id") if isinstance(x, dict) else x.id) == pos_id), {})
    mejor = max((float(m["precio"]) * signo for m in abierta.get("mejores") or []), default=None)
    pct = _pct(ent, precio)
    datos["posicion"] = _limpio(
        {
            "entrada": _precio(ent),
            "cuando_ny": str(pos.get("entrada_ts") or "")[:16].replace("T", " "),
            "setup_al_entrar": pos.get("setup"),
            "precio_actual": _precio(precio),
            "va_ganando_pct": None if pct is None else round(pct * signo, 2),
            "lo_mejor_que_llego_pct": None if mejor is None else round((_pct(ent, mejor * signo) or 0) * signo, 2),
            "tiene_stop": bool(_n(pos.get("sl"))),
            **_riesgo(precio, pos.get("sl"), pos.get("tp"), signo),
            "resultado_si_salta_el_stop_pct": None if not _n(pos.get("sl")) else round((_pct(ent, pos["sl"]) or 0) * signo, 2),
        }
    )
    seg = {"precio": _precio(precio), "desde": _ahora().isoformat(), "pos_id": pos_id}
    return sanear_respuesta(_limpio(datos)), {
        "marco": marco, "datos_id": g.datos_id, "ticker": ticker, "direccion": direccion, "seguimiento": seg,
        "firma": [pos_id, ent, pos.get("sl"), pos.get("tp"), pos.get("cantidad")],
    }


def diario() -> tuple[dict, dict]:
    ops = _cerradas()
    if not ops:
        raise SinDatos("Aún no tienes operaciones reales cerradas en el Diario.")
    params, _ = params_y_marco()
    t = diario_metricas.totales(ops)
    rasgos = {
        "hora": _tramo,
        "dia": lambda p: diario_metricas.DIAS_SEMANA[ts.weekday()] if (ts := diario_metricas._ts(p.get("entrada_ts"))) is not None else "?",
        "direccion": lambda p: "COMPRA" if str(p.get("direccion", "LONG")).upper() == "LONG" else "VENTA",
        "marco": lambda p: str(p.get("marco") or "-"),
        "activo": lambda p: str(p.get("ticker") or "-").upper(),
        "stop": lambda p: "con Stop" if (_n(p.get("sl_inicial")) or 0) > 0 else "sin Stop",
        "motivo_de_cierre": lambda p: str(p.get("motivo_cierre") or "Manual"),
    }
    grupos = {}
    for nombre, de in rasgos.items():
        por: dict[str, list[dict]] = {}
        for p in ops:
            por.setdefault(de(p), []).append(p)
        mayores = sorted(por.items(), key=lambda x: -len(x[1]))[:10]
        grupos[nombre] = {k: _resumen(v) for k, v in mayores}
    filas = [
        [
            str(p.get("entrada_ts") or "")[:16].replace("T", " "),
            str(p.get("salida_ts") or "")[:16].replace("T", " "),
            str(p.get("ticker") or "").upper(),
            "COMPRA" if str(p.get("direccion", "LONG")).upper() == "LONG" else "VENTA",
            p.get("marco"),
            p.get("setup"),
            _n(diario_metricas.pnl_pct_invertido([p])),
            "con Stop" if (_n(p.get("sl_inicial")) or 0) > 0 else "sin Stop",
            p.get("motivo_cierre") or "Manual",
        ]
        for p in ops[-MAX_CIERRES:]
    ]
    datos = {
        "ahora_ny": _ahora().strftime("%Y-%m-%d %H:%M"),
        "todas": {
            **(_resumen(ops) or {}),
            **_limpio(
                {
                    "minutos_en_ganadoras": _n(t.get("duracion_ganadoras_min"), 0),
                    "minutos_en_perdedoras": _n(t.get("duracion_perdedoras_min"), 0),
                    "pct_con_stop": t.get("pct_con_sl"),
                    "rachas": t.get("rachas"),
                }
            ),
        },
        "por_grupo": grupos,
        "ultimas_operaciones": {
            "columnas": "entrada NY, salida NY, activo, dirección, marco, setup, resultado %, Stop, motivo de cierre",
            "filas": filas,
        },
        "eventos_proximos": _eventos("", params),
    }
    firma = [len(ops), *(str(x) for x in filas)]
    return sanear_respuesta(_limpio(datos)), {"marco": "", "datos_id": "", "ticker": "", "direccion": "", "seguimiento": {}, "firma": firma}
