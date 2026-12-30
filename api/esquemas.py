"""Modelos Pydantic de respuesta para la API FastAPI de Warren Strategy.

Este módulo NO importa ui/ ni streamlit.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SaludMotorResponse(BaseModel):
    activo: bool
    sano: bool
    motivo: str = ""
    pid: int | None = None
    ultimo_latido_ts: float | None = None
    edad_latido_seg: float | None = None
    ultimo_ciclo: dict[str, Any] | None = None
    datos_vivo_disponibles: bool = False
    datos_vivo_id: str | None = None
    datos_vivo_descargado_en: float | None = None
    marco_publicado: str | None = None


class ConfigResponse(BaseModel):
    marco_activo: str
    marcos_validos: list[str]
    ntfy_tema_configurado: bool
    config: dict[str, Any]
    # Capital ocupado por las posiciones abiertas (las reales; en el backtesting de Replay, las ficticias), para
    # «💰 Disponible» en Gestión de Riesgo: el mismo que se mira al registrar.
    capital_invertido: float = 0.0
    n_abiertas: int = 0
    # Lo que los cierres de hoy ya sumaron al capital: el tope diario en % se mide con el del inicio del día.
    capital_sumado_hoy: float = 0.0


class ConfigMarcoResponse(BaseModel):
    marco: str
    es_marco_activo: bool
    tiene_ajustes_guardados: bool
    evaluacion: dict[str, Any] = Field(default_factory=dict)
    notificaciones: dict[str, Any] = Field(default_factory=dict)
    estado_ui: dict[str, Any] = Field(default_factory=dict)


class CuadroResponse(BaseModel):
    disponible: bool
    marco_solicitado: str
    marco_publicado: str | None = None
    motor_activo: bool = False
    datos_id: str | None = None
    slot: int | None = None
    descargado_en: float | None = None
    motivo: str = ""
    total: int = 0
    filas: list[dict[str, Any]] = Field(default_factory=list)
    indicadores: list[dict[str, Any]] | None = None


class VelaItem(BaseModel):
    timestamp: str
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    volume: float | None = None
    indicadores: dict[str, Any] | None = None


class VelasResponse(BaseModel):
    disponible: bool
    ticker: str
    marco: str
    datos_id: str | None = None
    descargado_en: float | None = None
    motivo: str = ""
    total: int = 0
    velas: list[VelaItem] = Field(default_factory=list)


class NotificacionItem(BaseModel):
    id: int
    creada: float
    titulo: str
    mensaje: str
    canales: list[str]
    tipo: str
    activo: str
    activos: list[str]
    marco: str


class NotificacionesResponse(BaseModel):
    total_historial: int = 0
    total_filtradas: int
    devueltas: int
    offset: int
    limite: int
    no_vistas: int
    visto_id: int = 0
    ultimo_id: int
    activos_disponibles: list[str] = Field(default_factory=list)
    items: list[NotificacionItem] = Field(default_factory=list)


class PosicionesResponse(BaseModel):
    total: int
    abiertas: int
    cerradas: int
    devueltas: int
    posiciones: list[dict[str, Any]] = Field(default_factory=list)


class PresetItem(BaseModel):
    nombre: str
    secciones: list[str]
    actualizado_en: str = ""
    ntfy_tema_incluido_y_omitido: bool = False
    datos: dict[str, Any] = Field(default_factory=dict)


class PresetsResponse(BaseModel):
    total: int
    secciones_disponibles: dict[str, str] = Field(default_factory=dict)
    presets: list[PresetItem] = Field(default_factory=list)
    puede_deshacer: bool = False
    deshacer_etiqueta: str = ""
    condiciones_cierre_actual: dict[str, Any] = Field(default_factory=dict)


class ColumnaRadar(BaseModel):
    id: str
    etiqueta: str
    ayuda: str = ""
    formato: str | None = None
    # Apartado de «👁️ Columnas»; vacío en las que no se pueden ocultar.
    grupo: str = ""


class AvisoRadar(BaseModel):
    nivel: str
    texto: str


class KpisRadar(BaseModel):
    marco: str
    compras: int = 0
    ventas: int = 0
    compras_desacelerando: int = 0
    ventas_desacelerando: int = 0
    lider_rvol: str = "-"
    rvol_top: float = 0.0
    gestion_riesgo_activa: bool = True
    riesgo_por_op: float = 0.0
    riesgo_delta: str | None = None
    riesgo_alto: bool = False


class RadarResponse(BaseModel):
    disponible: bool
    marco: str
    motivo: str = ""
    # Sin activos en 📡 Activos en Radar: solo van las operaciones abiertas.
    radar_vacio: bool = False
    marco_interfaz: str | None = None
    origen: str | None = None
    motor_activo: bool = False
    datos_id: str | None = None
    descargado_en: float | None = None
    kpis: KpisRadar | None = None
    columnas: list[ColumnaRadar] = Field(default_factory=list)
    filas: list[dict[str, Any]] = Field(default_factory=list)
    # Resumen del activo de 4️⃣ Gráfico (columnas fijas).
    resumen_columnas: list[ColumnaRadar] = Field(default_factory=list)
    resumen_filas: list[dict[str, Any]] = Field(default_factory=list)
    # La Prob. Éxito (y la «Entrada», que depende de ella) aún se calcula: solo si se pidió con `prob_despues`.
    prob_pendiente: bool = False
    # Solo están calculados los activos a la vista (si se pidió con `visibles` o `primeros`): los demás van sin
    # datos, sin KPIs ni mapas de calor.
    parcial: bool = False
    # Modo básico: mismas filas con columnas fijas para decidir.
    basico_filas: list[dict[str, Any]] = Field(default_factory=list)
    # 🪜 Modo básico: posiciones abiertas por activo con su plan escalonado (En curso / siguiente parte).
    posiciones_basico: list[dict[str, Any]] = Field(default_factory=list)
    # Activos con alguna operación abierta (real o de prueba), para marcarlos en el modo básico.
    tickers_con_posicion: list[str] = Field(default_factory=list)
    favoritos: list[str] = Field(default_factory=list)
    umbral_espacio_pct: float = 50.0
    umbral_espacio_atr: float = 1.5
    aviso_capital: AvisoRadar | None = None
    posiciones_en_radar: str | None = None
    heatmap_estrategias_cols: list[str] = Field(default_factory=list)
    heatmap_estrategias: list[dict[str, Any]] = Field(default_factory=list)
    heatmap_indicadores_cols: list[str] = Field(default_factory=list)
    heatmap_indicadores: list[dict[str, Any]] = Field(default_factory=list)
    tickers_cache: list[str] = Field(default_factory=list)
    gestion_riesgo_activa: bool = True
    permitir_fraccionadas: bool = False
    capital_cuenta: float = 25000.0
    exposicion_max_pct: float = 50.0
    capital_disponible: float | None = None
    en_horario_regular: bool = True
    motivo_horario: str = ""
    # Cuándo cierra la vela de acciones en curso del marco (ms); None con la bolsa cerrada o en Replay.
    proxima_vela_ms: int | None = None
    limite_diario_alcanzado: bool = False
    limite_diario_motivos: list[str] = Field(default_factory=list)
    pausa_activa: bool = False
    pausa_texto: str = ""
    modo_replay: bool = False
    replay_ts_iso: str = ""
    replay_operaciones_ficticias: bool = False


class VolumenResponse(BaseModel):
    """Pestaña 3️⃣: escáner de volumen y diagnóstico numérico unidos por Ticker."""

    disponible: bool
    marco: str
    motivo: str = ""
    datos_id: str | None = None
    columnas_escaner: list[ColumnaRadar] = Field(default_factory=list)
    columnas_diagnostico: list[ColumnaRadar] = Field(default_factory=list)
    filas: list[dict[str, Any]] = Field(default_factory=list)
    umbral_espacio_pct: float = 50.0
    umbral_espacio_atr: float = 1.5


class PortafolioResponse(BaseModel):
    """Pestaña «2️⃣ Portafolio»: portafolio diversificado por sectores (solo propone, no abre posiciones)."""

    disponible: bool
    motivo: str = ""
    direccion: str = "Solo compras"
    marco: str = "global"
    marco_interfaz: str | None = None
    max_por_sector: int = 1
    # Cuántos caben en cada sector del Radar, si se eligió uno por uno.
    por_sector: dict[str, int] | None = None
    incluir_indices: bool = False
    solo_veredicto: bool = True
    # Con qué se elige si un sector tiene más de los que caben (varios, con comas), las columnas con sus datos y si se tuvo que usar otro.
    criterio: str | None = None
    columnas_criterio: list[str] = Field(default_factory=list)
    nota_criterio: str = ""
    # Los que están solo porque se añadieron a mano, y los que se pidieron pero aún no tienen velas.
    a_mano: list[str] = Field(default_factory=list)
    a_mano_sin_datos: list[str] = Field(default_factory=list)
    # Los que se excluyeron.
    excluidos: list[str] = Field(default_factory=list)
    gestion_riesgo_activa: bool = True
    capital: float = 0.0
    fraccionadas: bool = False
    # 🏛️ Festivos, cierres tempranos y horario elegido, para saber si una fecha y hora escritas eran de mercado abierto.
    bolsa: dict[str, Any] | None = None
    n_sectores_total: int = 11
    resumen: dict[str, Any] = Field(default_factory=dict)
    columnas: list[str] = Field(default_factory=list)
    filas: list[dict[str, Any]] = Field(default_factory=list)
    descartados: list[dict[str, Any]] = Field(default_factory=list)
    radar_por_sector: list[dict[str, Any]] = Field(default_factory=list)
    modo_replay: bool = False
    replay_ts_iso: str = ""
    # Último día con cierre diario: al cambiar, el reparto y los análisis se calculan otra vez.
    dia_cierres: str = ""
    # 💼 Lo que acompaña a la 📸 captura de este portafolio (None con la Gestión de Riesgo apagada).
    gestion: dict[str, Any] | None = None
    # Con ella apagada, {filas, gestion} con lo que saldría encendida: la captura lo guarda por si se quiere ver luego.
    captura: dict[str, Any] | None = None
    # ⚠️ Los que presentan resultados en los próximos días: {TICKER: texto}.
    resultados: dict[str, str] = Field(default_factory=dict)
    # Posiciones abiertas del portafolio guardado que se pide y las que se le podrían enlazar (`suya` False):
    # [{id, ticker, venta, acciones, precio, suya, compras}]. Solo en «ahora»; None si no se pudieron leer.
    posiciones: list[dict[str, Any]] | None = None
    # Las acciones suyas de las que ya saliste: [{ticker, venta, acciones}], lo que ganaron o perdieron sus ventas (se suma a su
    # capital) y lo que queda del capital de la cuenta para comprar.
    vendidas: list[dict[str, Any]] = Field(default_factory=list)
    ganado: float = 0.0
    capital_libre: float | None = None
    # 🔔 Cómo le habría ido cada mes con sus pesos (None sin cierres para tanto).
    meses: dict[str, Any] | None = None
    # ⏳ La estrategia de entrada del portafolio guardado, y qué activos esperan para la siguiente parte
    # ({ticker: {espera, forzada, dias, texto}}, `estrategia_entrada.estado`).
    estrategia: dict[str, Any] | None = None
    espera: dict[str, Any] | None = None
    # 📏 Precio medio frente a haberlo comprado todo en la primera compra (`estrategia_entrada.coste_de_esperar`).
    coste_espera: dict[str, Any] | None = None


class SectoresResponse(BaseModel):
    """🏷️ Sector de cada activo del Radar, de Favoritos y de las posiciones abiertas («Sin sector» si no se conoce)."""

    sectores: dict[str, str] = Field(default_factory=dict)
    # Aún se está pidiendo alguno a Yahoo.
    descargando: bool = False
    # Ejemplos de activos de cada sector que existe, para cubrir los que falten en el Radar.
    ejemplos: dict[str, list[str]] = Field(default_factory=dict)


class RangoBarrido(BaseModel):
    """📏 Rango automático del barrido con el precio de ahora."""

    desde: float
    hasta: float
    paso: float


class VelaFantasmaResponse(BaseModel):
    """👻 Vela fantasma de 4️⃣ Gráfico: la vela en curso y el veredicto si cerrara a `cierre`."""

    disponible: bool
    motivo: str = ""
    ticker: str
    marco: str
    time: int | None = None
    horario: str = ""
    # La vela trae lo que Yahoo lleva de ella; si no, parte del último cierre.
    en_vivo: bool = False
    # Cripto o divisa con la bolsa cerrada: el motor no publica sus velas y el gráfico se pide otra vez con cada una.
    sin_motor: bool = False
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    # Precio al que se supone que cierra (el tuyo o, sin él, `close`).
    cierre: float | None = None
    ultimo_cierre: float | None = None
    atr: float | None = None
    veredicto: str = ""
    confluencia: float | None = None
    falta_confirmar: bool = False
    sl: float | None = None
    tp: float | None = None
    veredicto_actual: str = ""
    confluencia_actual: float | None = None
    # Lo que la vela dibuja en el gráfico inferior: volumen (llevado y estimado al cierre), squeeze, votos, ATR, RVOL, fuerza frente al SPY y confluencia.
    abajo: dict[str, Any] | None = None
    # Segundos desde que Yahoo dio el dato.
    antiguedad_seg: float | None = None
    # Fila del resumen del activo con esa vela, con las mismas columnas que la del Radar.
    resumen_fila: dict[str, Any] = Field(default_factory=dict)
    # Solo si se pide (`con_rango`).
    rango_barrido: RangoBarrido | None = None
    espacio_usd: float | None = None
    r_espacio: float | None = None


class PuntoBarrido(BaseModel):
    precio: float
    veredicto: str
    confluencia: float | None = None
    falta_confirmar: bool = False


class TramoBarrido(BaseModel):
    """Precios de cierre seguidos con el mismo veredicto (en las tablas del Radar, los «ESPERAR…» van juntos)."""

    veredicto: str
    desde: float
    hasta: float
    # Probabilidad de que la vela cierre ahí (None sin muestra suficiente).
    prob: float | None = None
    conf_min: float | None = None
    conf_max: float | None = None


class BarridoResponse(BaseModel):
    """📏 Barrido de 4️⃣ Gráfico: qué daría la vela en curso en cada precio de cierre de un rango."""

    disponible: bool
    motivo: str = ""
    ticker: str
    marco: str
    time: int | None = None
    horario: str = ""
    # Cuándo cierra esa vela (segundos desde 1970): después, el barrido ya no vale.
    cierra_en: float | None = None
    # Precio desde el que se calculan las probabilidades y la de cerrar fuera del rango.
    precio_actual: float | None = None
    prob_fuera: float | None = None
    paso: float | None = None
    tramos: list[TramoBarrido] = Field(default_factory=list)
    puntos: list[PuntoBarrido] = Field(default_factory=list)
    # ⚠️ Si la sesión en curso abrió con un salto grande (`prob_cierre.aviso_salto`), toda la sesión; vacío si no.
    aviso_salto: str = ""


class BarridoActivo(BaseModel):
    """📏 Un activo del barrido del Radar."""

    ticker: str
    disponible: bool = True
    motivo: str = ""
    horario: str = ""
    # Cuándo cierra la vela (segundos UTC): después, el resultado ya no vale.
    cierra_en: float | None = None
    # False: Yahoo no dio el precio de ahora y se parte del último cierre.
    en_vivo: bool = False
    precio_actual: float | None = None
    prob_fuera: float | None = None
    tramos: list[TramoBarrido] = Field(default_factory=list)


class BarridoActivosResponse(BaseModel):
    """📏 Barrido de los activos a la vista en una tabla del Radar."""

    disponible: bool
    motivo: str = ""
    marco: str
    horario: str = ""
    en_replay: bool = False
    activos: list[BarridoActivo] = Field(default_factory=list)


class GraficoResponse(BaseModel):
    """Pestaña «4️⃣ Gráfico y Estructura»: velas, indicadores y niveles listos para dibujar."""

    disponible: bool
    motivo: str = ""
    ticker: str
    marco: str
    es_swing: bool = False
    datos_id: str | None = None
    velas: list[dict[str, Any]] = Field(default_factory=list)
    series: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    squeeze_on: list[dict[str, Any]] = Field(default_factory=list)
    orb_high: float | None = None
    orb_low: float | None = None
    niveles_clave: list[dict[str, Any]] = Field(default_factory=list)
    niveles_htf: list[dict[str, Any]] = Field(default_factory=list)
    niveles_htf_disponible: bool = False
    perfil: dict[str, Any] | None = None
    posiciones: list[dict[str, Any]] = Field(default_factory=list)
    # 📌 La última que cerraste en ese activo, para el panel «Tu operación» sin ninguna abierta.
    operacion_cerrada: dict[str, Any] | None = None
    # ⚖️ Panel «¿Vale la pena?»: niveles y Stop propuesto en cada vela (solo si se pide).
    vale: dict[str, Any] | None = None
    ultimo_cierre: float | None = None
    ultima_alcista: bool = True
    cierre_vela_ms: int | None = None
    votos: list[dict[str, Any]] = Field(default_factory=list)
    confluencia: dict[str, Any] | None = None
    # El umbral del veredicto de ese marco (para ▲▲ ▼▼ del título de la pestaña).
    umbral_veredicto: float | None = None
    avisos: list[dict[str, Any]] = Field(default_factory=list)
    sesiones_disponibles: list[str] = Field(default_factory=list)
    horas_por_sesion: dict[str, list[str]] = Field(default_factory=dict)
    rango_desde_ts: int | None = None
    rango_hasta_ts: int | None = None
    # Lo que lleva recorrido la última sesión (máximo, mínimo) y el ATR diario con el que empezó.
    recorrido: dict[str, Any] | None = None
    aviso_rango: str = ""  # sin velas en la ventana Desde/Hasta: se envían las últimas
    espacio_usd: float | None = None
    r_espacio: float | None = None
