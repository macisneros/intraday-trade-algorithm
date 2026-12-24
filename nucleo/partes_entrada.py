"""🪜 Partes pendientes de una entrada escalonada, sin Streamlit.

Al confirmar «✅ Entré» desde una tarjeta, la posición guarda el plan de entrada (`plan_entrada`): cuántas
partes, cuántas acciones y en qué condición entra cada una. Aquí se mira, con las velas del marco de la
posición, si ya toca la siguiente parte:

- **retroceso** («si retrocede a $X»): lista en cuanto una vela posterior a la entrada toca ese precio, mientras
  el precio no vuelva a cerrar peor que tu primera entrada (entonces espera a que lo toque otra vez). Se mira con
  velas de 5m: en 4h, 1D o 1W el toque puede llegar dentro de la misma vela en la que entraste.
- **confirmación** («si la siguiente vela cierra por encima de $X»): se mira la primera vela cerrada posterior a la
  entrada; si cierra a favor queda lista (mientras el precio siga a favor) y si no, caduca.
- No se propone comprar más cuando ya no conviene (`_freno`): con el Stop u objetivo tocado o tras llegar a +1R no
  hay parte pendiente; con la señal en contra, cerca del cierre (marcos intradía) o alrededor de un evento macro
  importante queda en pausa, pero se puede confirmar si ya entraste.
- Las partes hechas se deducen de las acciones compradas en total: una parte está hecha cuando llegas a sus
  acciones acumuladas; si te quedas a medias, se propone lo que falta de ella (puedes entrar en más trozos que
  los sugeridos) y el plan solo se completa al llegar al total. Lo que faltara de la primera se suma a la siguiente
  que toque, y las que confirmas en otro orden (la 3 antes que la 2) cuentan como esa parte, no como la anterior.
- Con «✋ No pondré más partes» la entrada se da por terminada con lo que llevas.

La app no está conectada al broker: solo propone; el usuario confirma lo que de verdad hizo.
"""
from __future__ import annotations

import pandas as pd

from nucleo import entrada_escalonada, sesion_bolsa
from sync_scheduler import calcular_fin_vela_ny

_TZ_NY = "America/New_York"
_MINUTOS_MARCO = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1D": 1440, "1W": 10080}
_TIPOS = ("ahora", "retroceso", "confirmacion")


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def tolerancia(total) -> float:
    """Acciones que pueden faltar para dar una parte por hecha: una centésima (el redondeo del bróker) o, si el total es
    muy pequeño, algo que no llegue a ser una parte. La web usa la misma (`toleranciaPlan`, web/src/basico/semaforo.ts)."""
    return min(0.01, 0.015 * float(total or 0))


def plan_para_posicion(plan: dict | None, direccion: str, precio=None, sl=None) -> dict | None:
    """Plan de entrada de la tarjeta → lo que se guarda en la posición (la parte 1 ya entró).

    Con `precio` (y `sl`), los niveles se cuentan desde tu precio de compra, no desde el de la señal."""
    if not isinstance(plan, dict):
        return None
    if precio:
        try:
            compra = str(direccion).upper() not in ("VENTA", "SHORT")
            plan = entrada_escalonada.reajustar_plan(plan, precio, sl, compra) or plan
        except Exception:
            pass
    tramos = []
    for t in plan.get("tramos") or []:
        if not isinstance(t, dict):
            continue
        parte, acciones, precio = _num(t.get("parte")), _num(t.get("acciones")), _num(t.get("precio"))
        tipo = str(t.get("tipo") or "")
        if not parte or not acciones or acciones <= 0 or tipo not in _TIPOS:
            continue
        tramos.append(
            {
                "parte": int(parte),
                "tipo": tipo,
                "pct": int(_num(t.get("pct")) or 0),
                "acciones": float(acciones),
                "precio": float(precio) if precio else None,
                "cuando": str(t.get("cuando") or "")[:200],
            }
        )
    if not tramos:
        return None
    return {
        "partes": len(tramos),
        "direccion": "VENTA" if str(direccion).upper() in ("VENTA", "SHORT") else "COMPRA",
        "tramos": tramos,
        "entradas": [1],
        "descartadas": [],
    }


def _ts_ny(valor) -> pd.Timestamp | None:
    try:
        t = pd.Timestamp(valor)
    except Exception:
        return None
    if pd.isna(t):
        return None
    return t.tz_localize(_TZ_NY) if t.tzinfo is None else t.tz_convert(_TZ_NY)


def _velas_tras_entrada(df: pd.DataFrame | None, entrada_ts, marco: str) -> tuple[pd.DataFrame, bool]:
    """(velas que empiezan después de la entrada, ¿la última está cerrada?).

    La que empieza justo a la hora de entrada no cuenta: desde el Radar y en Replay esa hora es la de la vela
    en la que entraste. En 1D y 1W, si entraste antes de abrir la bolsa, la de ese día (o semana) sí es posterior:
    lleva la hora 00:00, pero empieza a las 09:30."""
    if not isinstance(df, pd.DataFrame) or df.empty or not {"Open", "High", "Low", "Close"} <= set(df.columns):
        return pd.DataFrame(), False
    t0 = _ts_ny(entrada_ts)
    if t0 is None:
        return pd.DataFrame(), False
    idx = df.index
    try:
        idx_ny = idx.tz_localize(_TZ_NY) if idx.tz is None else idx.tz_convert(_TZ_NY)
    except Exception:
        return pd.DataFrame(), False
    dia = t0.normalize()
    if marco in ("1D", "1W") and dia < t0 < dia + pd.Timedelta(hours=9, minutes=30):
        tras = df[idx_ny >= dia]
    else:
        tras = df[idx_ny > t0]
    if tras.empty:
        return tras, False
    ultima = _ts_ny(tras.index[-1])
    # 1h y 4h: la última de la sesión acaba con el cierre de la bolsa.
    fin = calcular_fin_vela_ny(ultima, marco) if ultima is not None else None
    if fin is None and ultima is not None:
        fin = ultima + pd.Timedelta(minutes=_MINUTOS_MARCO.get(marco, 5))
    cerrada = fin is not None and fin <= pd.Timestamp.now(tz=_TZ_NY)
    return tras, cerrada


def _velas_de_toque(tras: pd.DataFrame, df_5m: pd.DataFrame | None, entrada_ts) -> pd.DataFrame:
    """Velas con las que se mira si el precio tocó el nivel: las de 5m y, antes de la primera, las del marco."""
    finas, _ = _velas_tras_entrada(df_5m, entrada_ts, "5m")
    if finas.empty:
        return tras
    t0, primera = _ts_ny(entrada_ts), _ts_ny(df_5m.index[0])
    if tras.empty or primera <= t0:
        return finas
    idx = tras.index.tz_localize(_TZ_NY) if tras.index.tz is None else tras.index.tz_convert(_TZ_NY)
    # Las del marco van por día: solo cuentan las de días que ya no están en 5m.
    previas = tras[idx.normalize() < primera.normalize()]
    return pd.concat([previas.reset_index(drop=True), finas.reset_index(drop=True)])


def _fmt_acc(acc: float, fraccionadas: bool = False) -> str:
    acc = float(acc or 0)
    return f"{acc:.4f}".rstrip("0").rstrip(".") if fraccionadas or not acc.is_integer() else str(int(acc))


def _cerca_del_cierre(marco: str, ahora=None) -> bool:
    """True en los últimos 15 minutos de la sesión (15:45–16:00 NY, o antes si la bolsa cierra temprano). Solo marcos
    intradía. `ahora`: la hora del Replay."""
    if marco not in ("5m", "15m", "1h"):
        return False
    t = _ts_ny(ahora) if ahora else None
    if t is None:
        t = pd.Timestamp.now(tz=_TZ_NY)
    return sesion_bolsa.cerca_del_cierre(t)


def _senal_en_contra(ev: dict | None, compra: bool) -> str:
    """El veredicto de ahora en el marco de la posición si va en su contra; "" si no."""
    senal = str((ev or {}).get("senal_marco") or "").strip().upper()
    return senal if senal.startswith("VENTA" if compra else "COMPRA") else ""


def conviene_anadir(pos: dict, ev: dict | None) -> bool:
    """False si no hay que ofrecer «+ Añadir acciones» en una posición reducida: Stop u objetivo tocado, tras llegar a
    +1R (toca recoger) o con la señal en contra."""
    compra = str(pos.get("direccion", "LONG")).upper() not in ("VENTA", "SHORT")
    return _freno(ev, compra, "")[0] not in ("stop", "retirada") and not _senal_en_contra(ev, compra)


def _freno(ev: dict | None, compra: bool, marco: str) -> tuple[str, str]:
    """(tipo, motivo) por el que no conviene comprar más: "stop", "retirada", "pausa" o "" si nada lo impide.

    `ev`: la posición evaluada (sl_tocado, tp_tocado, r_actual, mfe_r) con `senal_marco`, el veredicto de ahora en
    el marco de la posición (si se conoce), `ahora_replay`, la hora del Replay si está en Replay, y `pausa_evento`, el
    evento macro que está por salir o acaba de salir."""
    ev = ev if isinstance(ev, dict) else {}
    if ev.get("sl_tocado"):
        return "stop", "el precio tocó tu Stop"
    if ev.get("tp_tocado"):
        return "stop", "el precio llegó a tu objetivo"
    if max(_num(ev.get("r_actual")) or 0.0, _num(ev.get("mfe_r")) or 0.0) >= 1.0:
        return "retirada", "ya pasó de +1R: toca recoger, no comprar más"
    senal = _senal_en_contra(ev, compra)
    if senal:
        return "pausa", f"la señal ahora es {senal}"
    if _cerca_del_cierre(marco, ev.get("ahora_replay")):
        return "pausa", "el mercado está por cerrar"
    if ev.get("pausa_evento"):
        return "pausa", str(ev["pausa_evento"])
    return "", ""


def _estado_condicion(
    t: dict, compra: bool, tras: pd.DataFrame, ultima_cerrada: bool, entrada: float | None, toques: pd.DataFrame
) -> str:
    """«lista», «esperando» o «caducada» según la condición de la parte (retroceso / confirmación / ahora).

    `entrada`: precio de tu primera entrada. `toques`: velas con las que se mira el retroceso (`_velas_de_toque`)."""
    if t.get("tipo") == "ahora":
        return "lista"
    if t.get("tipo") == "retroceso" and t.get("precio"):
        tras = toques
    if tras.empty:
        return "esperando"
    if t.get("tipo") == "retroceso" and t.get("precio"):
        nivel = float(t["precio"])
        if entrada:
            # Solo cuentan los toques desde el último cierre peor que tu entrada: si no, el nivel ya quedó atrás.
            lejos = ((tras["Close"] > entrada) if compra else (tras["Close"] < entrada)).to_numpy().nonzero()[0]
            if len(lejos):
                tras = tras.iloc[lejos[-1] + 1 :]
        tocado = (tras["Low"] <= nivel).any() if compra else (tras["High"] >= nivel).any()
        return "lista" if bool(tocado) else "esperando"
    if t.get("tipo") == "confirmacion":
        cerradas = tras if ultima_cerrada else tras.iloc[:-1]
        if cerradas.empty:
            return "esperando"
        v = cerradas.iloc[0]
        ref = _num(t.get("precio")) or float(v["Open"])

        def a_favor(cierre) -> bool:
            return float(cierre) > ref if compra else float(cierre) < ref

        if not a_favor(v["Close"]):
            return "caducada"
        return "lista" if a_favor(tras["Close"].iloc[-1]) else "esperando"
    return "esperando"


def estado_partes(
    pos: dict, df_marco: pd.DataFrame | None, ev: dict | None = None, df_5m: pd.DataFrame | None = None
) -> dict | None:
    """Estado de cada parte del plan guardado en la posición; None si la posición no tiene plan escalonado.

    Mandan las acciones compradas en total: una parte está hecha solo cuando las acciones llegan a su acumulado;
    si te quedas a medias en una parte, se propone lo que falta de ella (así puedes entrar en más trozos que los
    sugeridos). Con «✋ No pondré más partes» (`terminada`) no se propone nada más. Con `ev` (la posición evaluada)
    tampoco cuando ya no conviene comprar (ver `_freno`). `df_5m`: velas de 5m, para no perder un retroceso que
    llegue dentro de la vela en la que entraste.

    Devuelve {partes, entradas, tramos: [... + estado], siguiente (parte lista), proxima (lista o en espera),
    compradas, total, en_curso_texto}. Estados: "entrada", "descartada", "lista", "esperando", "caducada".
    Una parte en pausa lleva `pausa` con el motivo."""
    plan = pos.get("plan_entrada") if isinstance(pos, dict) else None
    if not isinstance(plan, dict) or not plan.get("tramos"):
        return None
    compra = str(plan.get("direccion") or "").upper() != "VENTA"
    compradas = _num(plan.get("acciones_compradas"))
    terminada = bool(plan.get("terminada"))
    entradas_expl = {int(x) for x in (plan.get("entradas") or [1]) if _num(x)}
    descartadas = {int(x) for x in (plan.get("descartadas") or []) if _num(x)}
    marco = str(pos.get("marco") or "5m")
    tras, ultima_cerrada = _velas_tras_entrada(df_marco, pos.get("entrada_ts"), marco)
    toques = _velas_de_toque(tras, df_5m, pos.get("entrada_ts"))
    freno, motivo = _freno(ev, compra, marco)
    entrada_1 = next((_num(t.get("precio")) for t in plan["tramos"] if t.get("tipo") == "ahora"), None)
    entrada_1 = entrada_1 or _num(pos.get("precio_entrada"))
    total = sum(float(_num(t.get("acciones")) or 0) for t in plan["tramos"])
    tol = tolerancia(total)
    tramos = []
    # Acumulado de cada parte, primero las que confirmaste: si la 3 llegó antes que la 2, la que falta es la 2.
    orden = sorted(plan["tramos"], key=lambda t: (int(t.get("parte") or 0) not in entradas_expl, int(t.get("parte") or 0)))
    hasta: dict[int, float] = {}
    suma = 0.0
    for t in orden:
        suma += float(_num(t.get("acciones")) or 0)
        hasta[int(t.get("parte") or 0)] = suma
    for t in plan["tramos"]:
        n = int(t.get("parte") or 0)
        acc = float(_num(t.get("acciones")) or 0)
        acumulado = hasta[n]
        previo = acumulado - acc
        if compradas is None:  # Planes sin acciones compradas registradas: partes confirmadas a mano.
            hecha, parcial, falta = n in entradas_expl, False, acc
        else:
            hecha = compradas + tol >= acumulado
            parcial = not hecha and compradas > previo + 1e-9
            falta = acumulado - compradas if parcial else acc
        falta = round(falta, 4) if falta % 1 else float(round(falta))
        if hecha:
            estado = "entrada"
        elif terminada or n in descartadas:
            estado = "descartada"
        else:
            estado = _estado_condicion(t, compra, tras, ultima_cerrada, entrada_1, toques)
            if freno in ("stop", "retirada"):
                estado = "caducada"
            elif freno == "pausa" and estado == "lista":
                estado = "esperando"
        pausa = motivo if freno == "pausa" and estado == "esperando" else ""
        tramos.append({**t, "acciones": falta, "parcial": parcial, "estado": estado, "pausa": pausa})
    hechas = sum(1 for t in tramos if t["estado"] == "entrada")
    # Lo que faltó de la parte 1 no espera ningún precio: no debe tapar a otra que ya toca, así que se suma a ella.
    lista_1 = next((t for t in tramos if t["estado"] == "lista" and t.get("tipo") == "ahora"), None)
    siguiente = next((t for t in tramos if t["estado"] == "lista" and t is not lista_1), None)
    if siguiente and lista_1:
        siguiente = {**siguiente, "acciones": round(siguiente["acciones"] + lista_1["acciones"], 4)}
    siguiente = siguiente or lista_1
    # Parte pendiente que se puede confirmar ya aunque su condición no se haya cumplido (entraste antes).
    proxima = siguiente or next((t for t in tramos if t["estado"] == "esperando"), None)
    if compradas is None:
        if hechas >= len(tramos):
            texto = "✅ En curso · entraste con todo"
        elif proxima is None:
            texto = f"✅ En curso · entrada terminada ({hechas} de {len(tramos)} partes)"
        else:
            texto = f"✅ En curso · parte {hechas} de {len(tramos)}"
    elif compradas + tol >= total:
        texto = "✅ En curso · entraste con todo"
    elif proxima is None and freno != "stop":
        texto = f"✅ En curso · entrada terminada ({_fmt_acc(compradas)} de {_fmt_acc(total)} acc.)"
    else:
        texto = f"✅ En curso · llevas {_fmt_acc(compradas)} de {_fmt_acc(total)} acc."
    return {
        "partes": len(tramos),
        "entradas": hechas,
        "tramos": tramos,
        "siguiente": siguiente,
        "proxima": proxima,
        "compradas": compradas,
        "total": total,
        "en_curso_texto": texto,
    }


def precio_sugerido(siguiente: dict, df_marco: pd.DataFrame | None) -> float | None:
    """Precio para rellenar «✅ Entré»: el nivel de mejora en un retroceso; el último cierre en una confirmación."""
    if siguiente.get("tipo") == "retroceso" and siguiente.get("precio"):
        return float(siguiente["precio"])
    if isinstance(df_marco, pd.DataFrame) and not df_marco.empty and "Close" in df_marco.columns:
        ultimo = _num(df_marco["Close"].iloc[-1])
        if ultimo:
            return round(ultimo, 2)
    return float(siguiente["precio"]) if siguiente.get("precio") else None


def _acc_parte(siguiente: dict, fraccionadas: bool) -> str:
    acc = _fmt_acc(float(siguiente.get("acciones") or 0), fraccionadas)
    return f"faltan {acc} acc." if siguiente.get("parcial") else f"{acc} acc."


def texto_parte_pendiente(siguiente: dict, fraccionadas: bool = False) -> str:
    """«Parte 2 pendiente: 22 acc. · si retrocede a $156.32» para una parte cuya condición aún no se cumple."""
    cuando = str(siguiente.get("cuando") or "").strip()
    cuando = (cuando[0].lower() + cuando[1:]) if cuando else ""
    return (
        f"Parte {int(siguiente.get('parte') or 0)} pendiente: {_acc_parte(siguiente, fraccionadas)}"
        f"{' · ' + cuando if cuando else ''}"
        f"{' · ⏸️ en pausa: ' + str(siguiente['pausa']) if siguiente.get('pausa') else ''}"
    )


def texto_parte_lista(ticker: str, siguiente: dict, fraccionadas: bool = False) -> str:
    """«Toca la parte 2 de CRM: 22 acc. a $156.32 (…)» para avisos y tarjetas."""
    n = int(siguiente.get("parte") or 0)
    tipo = siguiente.get("tipo")
    if tipo == "ahora":
        return f"Parte {n} de {ticker}: {_acc_parte(siguiente, fraccionadas)} Puedes completarla cuando quieras."
    precio = siguiente.get("precio")
    donde = f" a ${float(precio):,.2f}" if precio and tipo == "retroceso" else ""
    motivo = "el precio llegó al nivel de mejora" if tipo == "retroceso" else "la vela siguiente cerró a favor"
    return f"Toca la parte {n} de {ticker}: {_acc_parte(siguiente, fraccionadas).rstrip('.')}{donde} ({motivo})."
