"""💼 Varias cuentas en la misma app: cada una es como una copia aparte, con su propia carpeta de datos.

«Principal» son los datos de siempre, donde siempre estuvieron. Las demás viven en `<carpeta de cuentas>/<id>/`: posiciones, Diario,
capital, portafolios, Radar, ajustes, Chunckies, alertas, señales, notificaciones e historial de la IA. `lanzador.py` arranca la app con la
cuenta activa y un motor por cuenta, y le dice a cada proceso cuál es la suya con las variables `TRADING_*` (`entorno`): ningún proceso
trabaja con los datos de dos cuentas. Solo es común lo que es del mercado y la clave de la IA con su gasto (`motor_estado.carpeta_comun`).

La lista va en `<carpeta de cuentas>/cuentas.json`. Si está dañada se dice y no se escribe encima: detrás hay cuentas con dinero apuntado.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

from escritura_atomica import escribir_texto_atomico

PRINCIPAL = "principal"
MAX_NOMBRE = 30
_RAIZ = Path(__file__).resolve().parent.parent
_ID = re.compile(r"c[0-9a-f]{8}")
_LOCK = threading.Lock()


class ErrorCuenta(ValueError):
    """Lo pedido no se puede hacer; el mensaje es para el usuario."""


def actual() -> str:
    """La cuenta de este proceso (no la que se acaba de elegir, que es `activa`)."""
    return os.environ.get("WARREN_CUENTA", "").strip() or PRINCIPAL


def carpeta() -> Path:
    fija = os.environ.get("TRADING_CUENTAS_DIR", "").strip()
    if fija:
        return Path(fija)
    # En Docker los datos van en un volumen: junto a la carpeta del motor.
    motor = os.environ.get("TRADING_MOTOR_DIR", "").strip()
    return (Path(motor).parent if motor else _RAIZ) / "cuentas"


def _ruta() -> Path:
    return carpeta() / "cuentas.json"


def leer() -> dict:
    """{"activa": id, "cuentas": [{id, nombre, archivada}]}, con «Principal» siempre la primera."""
    try:
        texto = _ruta().read_text(encoding="utf-8")
    except FileNotFoundError:
        texto = "{}"
    try:
        datos = json.loads(texto)
        lista = [
            {"id": c["id"], "nombre": str(c["nombre"]), "archivada": bool(c.get("archivada"))}
            for c in datos.get("cuentas", [])
            if c["id"] == PRINCIPAL or _ID.fullmatch(c["id"])
        ]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ErrorCuenta(f"El archivo de cuentas está dañado ({_ruta()}). Tus datos siguen en su carpeta.") from exc
    if not any(c["id"] == PRINCIPAL for c in lista):
        lista.insert(0, {"id": PRINCIPAL, "nombre": "Principal", "archivada": False})
    abiertas = {c["id"] for c in lista if not c["archivada"]}
    activa_ = datos.get("activa")
    return {"activa": activa_ if activa_ in abiertas else PRINCIPAL, "cuentas": lista}


def activa() -> str:
    return leer()["activa"]


def en_marcha() -> list[str]:
    """Las que hay que vigilar: todas menos las archivadas."""
    return [c["id"] for c in leer()["cuentas"] if not c["archivada"]]


def _guardar(datos: dict) -> None:
    escribir_texto_atomico(str(_ruta()), json.dumps(datos, ensure_ascii=False, indent=1))


def _buscar(datos: dict, ident: str) -> dict:
    c = next((x for x in datos["cuentas"] if x["id"] == ident), None)
    if c is None:
        raise ErrorCuenta("Esa cuenta ya no existe.")
    return c


def _nombre_valido(datos: dict, nombre: str, ident: str = "") -> str:
    limpio = " ".join(str(nombre or "").split())
    if not limpio:
        raise ErrorCuenta("Escribe un nombre para la cuenta.")
    if len(limpio) > MAX_NOMBRE:
        raise ErrorCuenta(f"El nombre no puede pasar de {MAX_NOMBRE} letras.")
    if any(c["id"] != ident and c["nombre"].casefold() == limpio.casefold() for c in datos["cuentas"]):
        raise ErrorCuenta("Ya hay una cuenta con ese nombre.")
    return limpio


# ---------------------------------------------------------------- dónde guarda cada una lo suyo
def entorno(ident: str, base: dict | None = None) -> dict[str, str]:
    """Variables con las que arranca un proceso de esa cuenta. `base` son las del lanzador, que son las de «Principal»."""
    env = dict(os.environ if base is None else base)
    motor_principal = Path(env.get("TRADING_MOTOR_DIR", "").strip() or _RAIZ / ".motor")
    raiz = carpeta().resolve()
    env.update(WARREN_CUENTA=ident, TRADING_CUENTAS_DIR=str(raiz), TRADING_COMUN_DIR=str(motor_principal.resolve()))
    if ident == PRINCIPAL:
        return env
    if not _ID.fullmatch(ident):
        raise ErrorCuenta("Cuenta no válida.")
    suya = raiz / ident
    env.pop("TRADING_DB_PATH", None)  # la base de señales va junto a su CSV
    env.update(
        TRADING_CONFIG_CSV=str(suya / "user_config.csv"),
        TRADING_SIGNALS_CSV=str(suya / "senales_historial.csv"),
        TRADING_POSITIONS_JSON=str(suya / "user_positions.json"),
        TRADING_PRESETS_JSON=str(suya / "user_presets.json"),
        TRADING_TICKER_CACHE_JSON=str(suya / ".ticker_cache.json"),
        TRADING_NTFY_DIR=str(suya),
        TRADING_MOTOR_DIR=str(suya / ".motor"),
    )
    return env


def _ruta_posiciones(ident: str) -> Path:
    if ident == actual():
        from positions_manager import PositionManager

        return Path(PositionManager.ruta_archivo())
    if ident != PRINCIPAL:
        return carpeta() / ident / "user_positions.json"
    # Desde otra cuenta, las variables de este proceso ya no son las de «Principal»: el lanzador las deja en esta.
    return Path(os.environ.get("WARREN_POSICIONES_PRINCIPAL", "").strip() or _RAIZ / "user_positions.json")


def posiciones_abiertas(ident: str) -> int:
    """Cuántas posiciones reales abiertas tiene. Si no se puede saber, falla: de esto depende dejar de vigilarla."""
    ruta = _ruta_posiciones(ident)
    try:
        raw = json.loads(ruta.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return 0
    except (OSError, ValueError) as exc:
        raise ErrorCuenta("No se pudieron leer las posiciones de esa cuenta.") from exc
    lista = raw.get("posiciones", []) if isinstance(raw, dict) else raw
    return sum(
        1
        for p in lista
        if isinstance(p, dict) and str(p.get("estado", "ABIERTA")).upper() == "ABIERTA" and not p.get("ficticia")
    )


# ---------------------------------------------------------------- crear y cambiar
def _tema_ntfy(cfg: dict) -> str:
    """El topic que usa la cuenta de ahora: sin él, la nueva no avisaría en el móvil. Nunca sale de aquí."""
    from nucleo import motor_estado

    tema = str(cfg.get("ntfy_tema") or "").strip() or str((motor_estado.leer_foto_config() or {}).get("ntfy_tema") or "").strip()
    if tema:
        return tema
    try:
        import tomllib

        texto = (_RAIZ / ".streamlit" / "secrets.toml").read_text(encoding="utf-8")
        return str(tomllib.loads(texto).get("NTFY_TOPIC", "") or "").strip()
    except (OSError, ValueError):
        return ""


def _config_inicial(capital: float, copiar: bool) -> dict:
    from nucleo import config_persistencia
    from nucleo.config_schema import _valores_por_defecto

    de_ahora = config_persistencia.cargar_configuracion()
    cfg = de_ahora if copiar else _valores_por_defecto()
    cfg["ntfy_tema"] = _tema_ntfy(de_ahora)
    cfg["capital"] = capital
    # De la cuenta copiada no vienen sus alertas de precio ni el momento de ⏪ Replay en el que estaba.
    cfg.update(alertas_precio_activas=[], alertas_precio_disparadas=[], modo_replay=False, replay_ts_iso="")
    # Las fechas que agrega la app las vuelve a poner ella; con las copiadas creería que las editaste tú.
    cfg["eventos_macro"] = [e for e in cfg.get("eventos_macro") or [] if isinstance(e, dict) and not e.get("auto_id")]
    return cfg


def crear(nombre: str, capital: float, copiar: bool) -> str:
    """Cuenta nueva sin operaciones, con los ajustes por defecto o, con `copiar`, el Radar, los ajustes y los Chunckies de la de ahora."""
    import pandas as pd

    from nucleo import config_persistencia
    from nucleo.presets_manager import PresetManager

    with _LOCK:
        datos = leer()
        limpio = _nombre_valido(datos, nombre)
        ident = "c" + uuid.uuid4().hex[:8]
        suya = carpeta() / ident
        suya.mkdir(parents=True)
        try:
            filas = config_persistencia.filas_configuracion(_config_inicial(float(capital), copiar), efectos=False)
            escribir_texto_atomico(str(suya / "user_config.csv"), pd.DataFrame(filas).to_csv(index=False), permisos=0o600)
            presets = Path(PresetManager.ruta_archivo())
            if copiar and presets.is_file():
                shutil.copyfile(presets, suya / "user_presets.json")
            datos["cuentas"].append({"id": ident, "nombre": limpio, "archivada": False})
            _guardar(datos)
        except BaseException:
            shutil.rmtree(suya, ignore_errors=True)  # recién creada y sin nada del usuario
            raise
    return ident


def renombrar(ident: str, nombre: str) -> None:
    with _LOCK:
        datos = leer()
        _buscar(datos, ident)["nombre"] = _nombre_valido(datos, nombre, ident)
        _guardar(datos)


def archivar(ident: str, archivada: bool) -> None:
    """Archivada no se vigila ni se puede abrir, pero sus datos se quedan. No si tiene posiciones: se quedarían sin avisos."""
    with _LOCK:
        datos = leer()
        c = _buscar(datos, ident)
        if archivada:
            if ident == PRINCIPAL:
                raise ErrorCuenta("La cuenta principal no se puede archivar.")
            if ident in (actual(), datos["activa"]):
                raise ErrorCuenta("Cambia a otra cuenta antes de archivar esta.")
            n = posiciones_abiertas(ident)
            if n:
                raise ErrorCuenta(f"Tiene {n} {'posición abierta' if n == 1 else 'posiciones abiertas'}: ciérralas antes de archivarla.")
        c["archivada"] = bool(archivada)
        _guardar(datos)


def activar(ident: str) -> None:
    """La deja elegida. `lanzador.py` lo ve y vuelve a arrancar la app con ella."""
    with _LOCK:
        datos = leer()
        if _buscar(datos, ident)["archivada"]:
            raise ErrorCuenta("Esa cuenta está archivada: recupérala antes de abrirla.")
        datos["activa"] = ident
        _guardar(datos)


# ---------------------------------------------------------------- en cada proceso
def asegurar_foto() -> None:
    """Una cuenta recién creada aún no tiene la foto de ajustes que lee su motor: sale de su configuración."""
    from nucleo import config_escritura, config_persistencia, motor_estado

    if actual() == PRINCIPAL or motor_estado.ruta_foto_config().exists():
        return
    cfg = config_persistencia.cargar_configuracion()
    foto = config_escritura.foto_desde_config(cfg, {})
    motor_estado.guardar_foto_config({**foto, "ntfy_tema": str(cfg.get("ntfy_tema") or ""), "alertas_pausadas_ids": []})


_NOMBRE_MOVIL: dict = {"hasta": 0.0, "nombre": ""}


def titulo_movil(titulo: str) -> str:
    """Al móvil llegan los avisos de todas las cuentas: con más de una, el título dice de cuál es."""
    ahora = time.monotonic()
    if ahora >= _NOMBRE_MOVIL["hasta"]:
        try:
            vivas = [c for c in leer()["cuentas"] if not c["archivada"]]
            nombre = next((c["nombre"] for c in vivas if c["id"] == actual()), "") if len(vivas) > 1 else ""
        except (ErrorCuenta, OSError):
            nombre = _NOMBRE_MOVIL["nombre"]
        _NOMBRE_MOVIL.update(hasta=ahora + 5.0, nombre=nombre)
    return f"💼 {_NOMBRE_MOVIL['nombre']} · {titulo}" if _NOMBRE_MOVIL["nombre"] else titulo
