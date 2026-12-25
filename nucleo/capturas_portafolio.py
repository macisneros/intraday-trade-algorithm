"""📸 Capturas de portafolios: el registro de los portafolios de 2️⃣ Portafolio que se guardan con su botón.

Van a `<carpeta del motor>/capturas_portafolio.db`. Lo de 💼 Gestión de Riesgo (capital, acciones, SL, TP y riesgo) se
guarda siempre, con `gestion_activa` para saber si estaba encendida: apagada, es lo que habría salido con lo que tenía. Las del ⚖️ reparto óptimo llevan además su resultado y lo que se eligió. Este módulo NO importa streamlit.
"""
from __future__ import annotations

from contextlib import closing
from datetime import date, datetime
import json
import math
from pathlib import Path
import sqlite3
import time
import uuid
from zoneinfo import ZoneInfo

from nucleo import criterios_portafolio, motor_estado, optimizar_portafolio
from nucleo.portafolio_sectores import DIRECCIONES

_TZ_NY = ZoneInfo("America/New_York")
_MARCOS = ("5m", "15m", "1h", "4h", "1D", "1W")
_TEXTOS = ("Ticker", "Sector", "Veredicto", "Dirección")
_NUMEROS = ("Confluencia", "Precio", "Acciones", "Inversión $", "SL", "TP", "Riesgo $", "Peso del riesgo", *criterios_portafolio.COLUMNAS)
_GESTION = ("capital", "riesgo_pct", "ratio_rr", "riesgo_total", "riesgo_pct_cuenta", "inversion_total")
_NUMEROS_OPTIMO = ("Peso óptimo", "Peso actual", "Cambio", "Monto $", "Acciones", "Aporte al riesgo", "Rend. esperado", "Rend. anual", "Volatilidad")
_MEDIDAS = ("Rend. anual", "Volatilidad", "Sharpe", "Sortino", "Calmar", "Caída máx.", "CVaR", "Diversificación")
_PARAMS = ("tasa_libre", "peso_min", "peso_max", "max_sector", "volatilidad_max", "rendimiento_min", "confianza")
_PRUEBA = ("rendimiento", "volatilidad", "caida")
_ERRORES = (sqlite3.Error, OSError)
MAX_NOMBRE = 40
MAX_PARTES = 12
# Los mismos límites que el capital de 💼 Gestión de Riesgo.
CAPITAL_MIN, CAPITAL_MAX = 1.0, 5_000_000.0

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS capturas (id TEXT PRIMARY KEY, creada REAL NOT NULL, datos TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS capturas_creada ON capturas (creada);
"""


def _limpio(nombre) -> str:
    return " ".join(str(nombre or "").split())[:MAX_NOMBRE].strip()


def _criterio(texto) -> str | None:
    try:
        return ",".join(criterios_portafolio.leer(texto)) if texto else None
    except ValueError:
        return None


def _por_sector(d) -> dict[str, int] | None:
    if not isinstance(d, dict):
        return None
    return {str(s)[:60]: n for s, n in list(d.items())[:50] if isinstance(n, int) and not isinstance(n, bool) and n >= 0} or None


def ruta_db() -> Path:
    return motor_estado.carpeta_motor() / "capturas_portafolio.db"


def _conectar() -> sqlite3.Connection:
    con = sqlite3.connect(ruta_db(), timeout=3.0)
    con.executescript(_ESQUEMA)
    return con


def _numero(valor) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return valor if math.isfinite(valor) else None


def _exacto(valor) -> float:
    n = _numero(valor)
    if n is None:
        raise ValueError("falta un número")
    return n


def _capital(valor) -> float | None:
    n = _numero(valor)
    return round(float(n), 2) if n and n > 0 else None


def capital_de(c: dict) -> float | None:
    """Con cuánto dinero trabaja: el suyo o, en los que se guardaron antes de tenerlo, el de 💼 Gestión de Riesgo de entonces."""
    if propio := _capital(c.get("capital")):
        return propio
    g = c.get("gestion") or {}
    capital = _numero(g.get("capital")) or 0.0
    filas = ((c.get("optimizacion") or {}).get("resultado") or {}).get("filas") or []
    monto = sum(_numero(f.get("Monto $")) or 0.0 for f in filas)
    # En los primeros se podía escribir a mano cuánto repartir: se nota en que no es lo que proponía la app.
    propuesto = min(_numero(g.get("inversion_total")) or capital, capital) if c.get("gestion_activa") else 0.0
    return _capital(monto) if monto > 0 and abs(monto - propuesto) > 1 else _capital(capital)


def _capital_antes(v) -> dict:
    """`capital_antes`: [{hasta, capital}], el que tenía hasta ese día (incluido) cada vez que lo cambiaste, para que lo
    ganado entonces se siga midiendo con él. Nada, si nunca se cambió."""
    van = {}
    for c in v if isinstance(v, list) else []:
        try:
            dia, capital = date.fromisoformat(c["hasta"]).isoformat(), _capital(c["capital"])
        except (KeyError, TypeError, ValueError):
            continue
        if capital:
            van[dia] = capital
    return {"capital_antes": [{"hasta": d, "capital": van[d]} for d in sorted(van)]} if van else {}


def _es_partes(n) -> bool:
    return isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= MAX_PARTES


def _es_fecha(v) -> bool:
    try:
        return isinstance(v, str) and datetime.fromisoformat(v).tzinfo is not None
    except ValueError:
        return False


def _partes(o: dict, tickers: set[str]) -> dict:
    """En cuántas partes se entra (no se dice si es de una vez); en `partes_activo`, los activos que llevan otras, y en
    `partes_desde`, cuándo se eligieron las de cada uno: solo las compras de después cuentan como partes hechas."""
    n = o.get("partes")
    n = n if _es_partes(n) else 1
    de = o.get("partes_activo")
    otras = {t: v for t, v in de.items() if t in tickers and _es_partes(v) and v != n} if isinstance(de, dict) else {}
    cuando = o.get("partes_desde")
    desde = {t: v for t, v in cuando.items() if t in tickers and _es_fecha(v)} if isinstance(cuando, dict) else {}
    return {**({"partes": n} if n > 1 else {}), **({"partes_activo": otras} if otras else {}), **({"partes_desde": desde} if desde else {})}


def _optimizacion(o: dict) -> dict:
    """⚖️ El reparto óptimo de la captura con solo lo que debe llevar. ValueError, KeyError o TypeError si no es válido."""
    p, r = o["params"], o["resultado"]
    if p["objetivo"] not in optimizar_portafolio.TODOS or p["periodo"] not in optimizar_portafolio.PERIODOS:
        raise ValueError("objetivo o histórico desconocido")
    filas = [
        {
            **{k: str(f.get(k) or "")[:60] for k in _TEXTOS if k in f},
            **{k: _numero(f.get(k)) for k in _NUMEROS_OPTIMO if k in f},
            "Peso óptimo": _exacto(f["Peso óptimo"]),
        }
        for f in r["filas"]
    ]
    comparacion = [{"Reparto": str(f["Reparto"])[:40], **{k: _numero(f.get(k)) for k in _MEDIDAS}} for f in r["comparacion"]]
    if not filas or not comparacion:
        raise ValueError("reparto vacío")
    t = r.get("prueba")
    bl = {}
    if p["objetivo"] == "black_litterman":
        bl = {
            "prima_mercado": _exacto(p["prima_mercado"]),
            "opiniones": [
                {
                    "activo": str(o["activo"])[:20],
                    "contra": str(o.get("contra") or "")[:20],
                    "rendimiento": _exacto(o["rendimiento"]),
                    "confianza": _exacto(o["confianza"]),
                }
                for o in p["opiniones"][:50]
            ],
        }
    return {
        **_partes(o, {f["Ticker"] for f in filas if "Ticker" in f}),
        "params": {"objetivo": p["objetivo"], "periodo": p["periodo"], **{k: _exacto(p[k]) for k in _PARAMS}, **bl},
        "resultado": {
            "columnas": [k for k in r["columnas"] if k in _TEXTOS or k in _NUMEROS_OPTIMO],
            "filas": filas,
            "comparacion": comparacion,
            "prueba": {
                "dias": int(t["dias"]),
                "desde": str(t["desde"])[:10],
                **{q: {k: _exacto(t[q][k]) for k in _PRUEBA} for q in ("optimo", "iguales")},
            }
            if t
            else None,
            "avisos": [str(a)[:500] for a in r.get("avisos") or []][:50],
            "sin_margen": str(r["sin_margen"])[:500] if r.get("sin_margen") else None,
            "dias": int(r["dias"]),
            "desde": str(r["desde"])[:10],
            "hasta": str(r["hasta"])[:10],
        },
    }


def _normalizar(c: dict) -> dict | None:
    """La captura con solo lo que debe llevar, o None si no es válida (la de un archivo puede venir dañada)."""
    try:
        creada = float(c["creada"])
        datetime.fromtimestamp(creada, _TZ_NY)
        filas = [
            {
                **{k: str(f.get(k) or "")[:60] for k in _TEXTOS if k in f},
                **{k: _numero(f.get(k)) for k in _NUMEROS if k in f},
            }
            for f in c["filas"]
            if str(f.get("Ticker") or "").strip()
        ]
        ident, maximo = str(c["id"]).strip()[:64], int(c["max_por_sector"])
        optimizacion = _optimizacion(c["optimizacion"]) if c.get("optimizacion") else None
    except (KeyError, TypeError, ValueError, OverflowError, OSError, AttributeError):
        return None
    if not ident or not filas or c.get("marco") not in _MARCOS or c.get("direccion") not in DIRECCIONES:
        return None
    g = c.get("gestion")
    return {
        "id": ident,
        "creada": creada,
        # El que le puso el usuario; vacío, el de por defecto.
        "nombre": _limpio(c.get("nombre")),
        # El dinero con el que trabaja (None: guardado antes de tenerlo, ver `capital_de`).
        "capital": _capital(c.get("capital")),
        **_capital_antes(c.get("capital_antes")),
        # 🏁 Cuándo se cerró; si sigue abierto, no va.
        **({"cerrado": c["cerrado"]} if _es_fecha(c.get("cerrado")) else {}),
        "marco": c["marco"],
        "direccion": c["direccion"],
        "max_por_sector": maximo,
        "por_sector": _por_sector(c.get("por_sector")),
        "incluir_indices": bool(c.get("incluir_indices")),
        "solo_veredicto": c.get("solo_veredicto") is not False,
        "criterio": _criterio(c.get("criterio")),
        **{k: [str(t)[:20] for t in c[k]][:1000] if isinstance(c.get(k), list) else [] for k in ("a_mano", "excluidos")},
        "filas": filas,
        "gestion": {k: _numero(g.get(k)) for k in _GESTION} if isinstance(g, dict) else None,
        # Las primeras capturas solo llevaban la gestión si estaba encendida.
        "gestion_activa": isinstance(g, dict) and c.get("gestion_activa") is not False,
        "optimizacion": optimizacion,
    }


def _insertar(con: sqlite3.Connection, c: dict) -> None:
    datos = {k: v for k, v in c.items() if k not in ("id", "creada")}
    con.execute(
        "INSERT OR IGNORE INTO capturas (id, creada, datos) VALUES (?, ?, ?)",
        (c["id"], c["creada"], json.dumps(datos, ensure_ascii=False, allow_nan=False)),
    )


def guardar(captura: dict) -> dict:
    """Guarda el portafolio que se está viendo, con el capital que haya en 💼 Gestión de Riesgo. ValueError si no tiene
    activos o no es válido; un fallo del disco se propaga."""
    capital = (captura.get("gestion") or {}).get("capital")
    c = _normalizar({**captura, "capital": capital, "id": uuid.uuid4().hex, "creada": time.time()})
    if c is None:
        raise ValueError("No hay un portafolio que guardar.")
    with closing(_conectar()) as con, con:
        _insertar(con, c)
    return c


def listar(limite: int | None = None, desde: int = 0) -> list[dict]:
    """De la más nueva a la más vieja; detrás, los 🏁 cerrados, del último que se cerró al primero."""
    try:
        with closing(_conectar()) as con:
            filas = con.execute("SELECT id, creada, datos FROM capturas ORDER BY creada DESC, id").fetchall()
        todas = [{"id": i, "creada": t, **json.loads(d)} for i, t, d in filas]
    except (*_ERRORES, ValueError):
        return []
    abiertos = [c for c in todas if not c.get("cerrado")]
    cerrados = sorted((c for c in todas if c.get("cerrado")), key=lambda c: datetime.fromisoformat(c["cerrado"]), reverse=True)
    return [*abiertos, *cerrados][int(desde) : None if limite is None else int(desde) + int(limite)]


def total() -> int:
    try:
        with closing(_conectar()) as con:
            return int(con.execute("SELECT COUNT(*) FROM capturas").fetchone()[0])
    except _ERRORES:
        return 0


def ids_guardados() -> set[str] | None:
    """None si no se pueden leer: no es lo mismo que no tener ninguno."""
    try:
        with closing(_conectar()) as con:
            return {i for (i,) in con.execute("SELECT id FROM capturas")}
    except _ERRORES:
        return None


def sin_huerfanas(posiciones: list[dict]) -> list[dict]:
    """Las mismas posiciones; las de un portafolio que aquí ya no está cuentan como de ninguno (lo guardado no cambia)."""
    if not any(p.get("portafolio_id") for p in posiciones):
        return posiciones
    guardados = ids_guardados()
    if guardados is None:
        return posiciones
    return [
        {k: v for k, v in p.items() if k != "portafolio_id"} if p.get("portafolio_id") and p["portafolio_id"] not in guardados else p
        for p in posiciones
    ]


def fecha_ny(creada: float) -> str:
    return datetime.fromtimestamp(creada, _TZ_NY).strftime("%Y-%m-%d %H:%M")


def nombre_defecto(c: dict) -> str:
    return f"Portafolio {fecha_ny(c['creada'])}"


def etiqueta(c: dict) -> str:
    """«💾 Jubilación» o, sin nombre propio, «💾 22/12 10:35»: para decir de qué portafolio es una posición."""
    return f"💾 {c.get('nombre') or f'{datetime.fromtimestamp(c["creada"], _TZ_NY):%d/%m %H:%M}'}"


def renombrar(ident: str, nombre: str) -> str | None:
    """Le cambia el nombre (vacío = el de por defecto) y devuelve con cuál queda; None si ya no está. ValueError si otro
    se llama igual; un fallo del disco se propaga."""
    nuevo = _limpio(nombre)
    with closing(_conectar()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        todas = {i: {"creada": t, **json.loads(d)} for i, t, d in con.execute("SELECT id, creada, datos FROM capturas")}
        c = todas.get(ident)
        if c is None:
            return None
        if nuevo == nombre_defecto(c):
            nuevo = ""
        ajenos = {n.casefold() for i, o in todas.items() if i != ident for n in (o.get("nombre") or "", nombre_defecto(o))}
        if nuevo and nuevo.casefold() in ajenos:
            raise ValueError("Ya tienes otro portafolio con ese nombre.")
        datos = {k: v for k, v in c.items() if k != "creada"} | {"nombre": nuevo}
        con.execute("UPDATE capturas SET datos = ? WHERE id = ?", (json.dumps(datos, ensure_ascii=False, allow_nan=False), ident))
    return nuevo or nombre_defecto(c)


def cambiar_partes(ident: str, ticker: str, partes: int, en_total: bool = False) -> bool:
    """En cuántas partes se compra lo que falta de ese activo desde ahora o, con `en_total`, contando como hechas las compras
    que ya lleva (sin fecha en `partes_desde`, cuentan todas). False si ya no está; ValueError si el activo no es suyo; un
    fallo del disco se propaga."""
    with closing(_conectar()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        fila = con.execute("SELECT datos FROM capturas WHERE id = ?", (ident,)).fetchone()
        if fila is None:
            return False
        c = json.loads(fila[0])
        o = c.get("optimizacion") or {}
        tickers = {f.get("Ticker") for f in (o.get("resultado") or {}).get("filas") or [] if (f.get("Peso óptimo") or 0) >= 0.05}
        if ticker not in tickers or not _es_partes(partes):
            raise ValueError(f"{ticker} no está en ese portafolio o tiene un 0 % en él.")
        desde = {t: v for t, v in (o.get("partes_desde") or {}).items() if t != ticker}
        if not en_total:
            desde[ticker] = datetime.now(_TZ_NY).isoformat()
        nuevas = _partes(
            {
                **o,
                "partes_activo": {**(o.get("partes_activo") or {}), ticker: partes},
                "partes_desde": desde,
            },
            tickers,
        )
        c["optimizacion"] = {**{k: v for k, v in o.items() if k not in ("partes", "partes_activo", "partes_desde")}, **nuevas}
        con.execute("UPDATE capturas SET datos = ? WHERE id = ?", (json.dumps(c, ensure_ascii=False, allow_nan=False), ident))
    return True


def cambiar_capital(ident: str, capital: float) -> bool:
    """Con cuánto dinero trabaja ese portafolio desde ahora; el de 💼 Gestión de Riesgo no cambia. Se apunta el que tenía. False
    si ya no está; un fallo del disco se propaga."""
    with closing(_conectar()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        fila = con.execute("SELECT datos FROM capturas WHERE id = ?", (ident,)).fetchone()
        if fila is None:
            return False
        c = json.loads(fila[0])
        tenia, hoy = capital_de(c), datetime.now(_TZ_NY).date().isoformat()
        antes = _capital_antes(c.get("capital_antes")).get("capital_antes", [])
        # De varios cambios el mismo día cuenta el que había al empezarlo.
        if tenia and tenia != _capital(capital) and all(a["hasta"] != hoy for a in antes):
            c["capital_antes"] = [*antes, {"hasta": hoy, "capital": tenia}]
        c["capital"] = _capital(capital)
        con.execute("UPDATE capturas SET datos = ? WHERE id = ?", (json.dumps(c, ensure_ascii=False, allow_nan=False), ident))
    return True


def cerrar(ident: str) -> bool:
    """🏁 Lo da por terminado: se conserva con su resultado, pero ya no propone ni admite compras. Que no le queden posiciones
    abiertas lo comprueba quien llama. False si ya no está; un fallo del disco se propaga."""
    with closing(_conectar()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        fila = con.execute("SELECT datos FROM capturas WHERE id = ?", (ident,)).fetchone()
        if fila is None:
            return False
        c = json.loads(fila[0])
        if not c.get("cerrado"):
            c["cerrado"] = datetime.now(_TZ_NY).isoformat()
            con.execute("UPDATE capturas SET datos = ? WHERE id = ?", (json.dumps(c, ensure_ascii=False, allow_nan=False), ident))
    return True


def reabrir(*ids: str) -> list[dict]:
    """Los de estos que estaban cerrados vuelven a estar abiertos; devuelve cuáles. Un fallo del disco se propaga."""
    vueltos = []
    if not ids:
        return vueltos
    with closing(_conectar()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        for ident in dict.fromkeys(ids):
            fila = con.execute("SELECT creada, datos FROM capturas WHERE id = ?", (ident,)).fetchone()
            c = json.loads(fila[1]) if fila else {}
            if c.pop("cerrado", None):
                con.execute("UPDATE capturas SET datos = ? WHERE id = ?", (json.dumps(c, ensure_ascii=False, allow_nan=False), ident))
                vueltos.append({"id": ident, "creada": fila[0], **c})
    return vueltos


def borrar(*ids: str) -> int:
    if not ids:
        return 0
    try:
        with closing(_conectar()) as con, con:
            return sum(con.execute("DELETE FROM capturas WHERE id = ?", (str(i),)).rowcount for i in ids)
    except _ERRORES:
        return 0


# ---------------------------------------------------------------------------
# 📦 Exportar e importar
# ---------------------------------------------------------------------------


def valida(c: dict) -> bool:
    return _normalizar(c) is not None


def las_que_faltan(capturas: list[dict]) -> list[dict]:
    """De estas capturas de otra instancia, las que no están aquí (y son válidas)."""
    vistas = {c["id"] for c in listar()}
    nuevas: dict[str, dict] = {}
    for c in filter(None, map(_normalizar, capturas)):
        if c["id"] not in vistas:
            nuevas.setdefault(c["id"], c)
    return list(nuevas.values())


def importar(capturas: list[dict]) -> list[str]:
    """Añade capturas de otra instancia y devuelve sus ids."""
    if not capturas:
        return []
    try:
        with closing(_conectar()) as con, con:
            for c in capturas:
                _insertar(con, c)
        return [c["id"] for c in capturas]
    except _ERRORES:
        return []
