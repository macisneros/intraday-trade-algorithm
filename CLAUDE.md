# CLAUDE.md — Warren Strategy

Mapa técnico, guía de operación y reglas de desarrollo de **Warren Strategy**, plataforma de análisis de trading multi-timeframe (`5m`, `15m`, `1h`, `4h`, `1D`, `1W`) en **Python 3.12 + FastAPI** (API local) y **React + TypeScript** (interfaz web), compatible con **macOS y Windows**. La interfaz Streamlit anterior se retiró.

---

## 1. Mapa del proyecto

### Raíz (`/`)
| Archivo | Responsabilidad |
|---|---|
| `iniciar.sh` / `iniciar.bat` / `iniciar.command` | Lanzadores recomendados (Linux/Mac/Windows): inician `motor.py` y la app React + FastAPI (`http://127.0.0.1:8600`), abriendo el navegador; al cerrar detienen ambos procesos. |
| `Dockerfile` / `docker-compose.yml` | Imagen en 2 etapas (compila `web/` con Node y ejecuta `iniciar.sh` en Python 3.12-slim). Dentro del contenedor la API escucha en `0.0.0.0` (`WARREN_API_HOST`), pero el compose publica el puerto solo en `127.0.0.1:8600` del anfitrión; datos en el volumen `./datos`. |
| `motor.py` | Proceso independiente en segundo plano: latido periódico, ciclo en vivo cada cierre de vela dentro de horario NY (regular o extendido), reevaluación ~3 s tras cambios de ajustes/notificaciones y procesamiento de la cola de trabajos retrospectivos. |
| `main.py` | Entrada CLI (modo consola). |
| `config.py` | Valores por defecto del sistema (watchlist, riesgo, 6 métodos SL, filtros, desaceleración, divergencia, macro, sincronización). |
| `market_data.py` | Descarga `5m`/`1d`/`1wk` con `yfinance`, remuestreo alineado a `09:30 NY` (`15m`, `1h`, `4h`) y cálculo de indicadores técnicos. |
| `scanner.py` | Escáner de actividad institucional (RVOL por franja horaria, apertura, ORB y Pre-Market). |
| `intraday_advisor.py` | Motor central `MultiTimeframeIntradayAdvisor`: confluencia ponderada `[-10, +10]`, filtros de calidad, sizing y veredictos. |
| `stop_loss_calculator.py` | Calculadora unificada de los 6 métodos de Stop Loss, cantidad de acciones, TP y riesgo USD. |
| `sl_live_sync.py` | Lectura de parámetros de riesgo/SL desde la configuración guardada (`params`) y recálculo de filas de ejecución. |
| `signal_history.py` | Historial de señales en SQLite (`senales_historial.db` + copia CSV), grabación en vivo, barrido retrospectivo y seguimiento. |
| `sync_scheduler.py` | Reloj de sincronización alineado al cierre de vela en `America/New_York` y ventana de mercado (regular `09:30–16:05` / extendido `04:00–20:05`, L–V); la última vela de 1h y 4h termina con la bolsa, también en los cierres tempranos. |
| `replay_engine.py` | Motor de Modo Replay (viaje en el tiempo sin sesgo futuro en los 6 marcos). |
| `positions_manager.py` | Gestión y persistencia de posiciones reales y ficticias (`user_positions.json`), evaluación de SL/TP/+1R/condiciones de cierre y resumen de diario (una posición vendida por partes es una sola operación, `unir_parciales` en `nucleo/diario_metricas.py`; tras promediar, el +1R solo cuenta desde la última compra; el límite diario solo cuenta lo de hoy de las abiertas). |
| `escritura_atomica.py` | Escritura atómica mediante archivo temporal + `os.replace` (segura frente a cortes y concurrencia). |

### `advisor/` (lógica pura de señales, sin Streamlit)
- `advisor/indicadores_estrategias.py`: 6 estrategias (`E1..E6`), 4 indicadores (`I1..I4`), régimen de mercado y calidad de vela.
- `advisor/contexto_evaluador.py`: niveles clave, espacio libre al TP, alineación MTF, filtro `1D`, moduladores y contexto macro.
- `advisor/desaceleracion.py`: máquina de estados de desaceleración (`COMPRA/VENTA DESACELERANDO`), absorción, pausa sana y quiebre brusco.
- `advisor/calibracion_probabilidad.py`: calibración de probabilidad de éxito (isotónica + Wilson) por múltiplo `+R`, método, activo y dirección.
- `advisor/niveles_htf.py`: detección informativa de niveles de día/semana/mes anteriores cerca del precio.
- `advisor/perfil_volumen.py`: perfil de volumen de la sesión regular (VAH, VAL, POC).

### `nucleo/` (lógica de negocio y motor sin dependencia de Streamlit)
- **Configuración, esquemas y presets (sin Streamlit):**
  - `nucleo/esquema_tablas.py`: catálogo `TABLAS_CON_MENU`, operadores y normalización del estado de filtros/orden de tablas.
  - `nucleo/esquema_heatmaps_macro.py`: constantes de marcos, heatmaps, escenas macro y normalizadores puros (`estilo_activo`, `escena_desde_cfg`, `normalizar_subconjuntos_hm`, `normalizar_df_eventos`).
  - `nucleo/presets_manager.py`: gestión y composición de presets parciales («Chunckies») en `user_presets.json`.
  - `nucleo/config_por_marco.py`: esquema y normalizadores puros de ajustes por marco temporal (`config_por_marco`, `eval_por_marco`, `ntfy_por_marco`).
  - `nucleo/config_schema.py`: constantes de validación, parsers y valores por defecto del sistema.
  - `nucleo/config_persistencia.py`: resolución de ruta CSV (`TRADING_CONFIG_CSV`), lectura, serialización `filas_configuracion` y escritura atómica (`guardar_configuracion`, `guardar_claves`).
- **Notificaciones `ntfy`, movimientos e historial SQLite (sin Streamlit):**
  - `nucleo/alcances_avisos.py`: alcances y tipos propios de desaceleración, divergencia y posiciones.
  - `nucleo/alcance_sector.py`: 🏷️ alcance «Por sector» de los avisos y las grabaciones en vivo y retrospectiva (claves `*_sectores`): qué activos entran según la caché de sectores de 2️⃣ Portafolio, sin usar la red; se resuelve en cada ciclo, así que un activo nuevo del Radar entra solo, y los que aún no tienen sector conocido entran siempre.
  - `nucleo/movimientos_fuertes.py`: cálculo y deduplicación por episodio de subidas/caídas fuertes en 5m–1W.
  - `nucleo/historial_notificaciones.py`: base SQLite `.notificaciones.db`, fusión de canales, clasificación, extracción de activos/marcos y filtros.
  - `nucleo/ntfy_transporte.py`: transporte HTTP síncrono/asíncrono, circuit breaker, locks de red y RFC 2047.
  - `nucleo/ntfy_estado.py`: persistencia atómica de los 5 JSON, caché en dict inyectable, fusión disco→memoria y regla de los 20 minutos.
  - `nucleo/ntfy_formato.py`: formateo de velas/`desde…`, recorte móvil (3.500 bytes), orden por importancia y reglas de alcance/tipo.
  - `nucleo/ntfy_senales.py`: procesamiento de señales del Cuadro, desaceleración, quiebre, agrupación cerca del límite y resúmenes de vigentes.
  - `nucleo/ntfy_eventos.py`: alertas de precio, divergencia, movimientos fuertes, posiciones abiertas y cierres automáticos.
  - `nucleo/notificador_ntfy.py`: orquestador `NtfyNotifierBase` sin Streamlit (usado directamente por el motor con sesión en dict).
- **Posiciones y coordinación (sin Streamlit):**
  - `nucleo/contexto_macro.py`: 🌐 Contexto Macro y Eventos desde la API (lectura normalizada, validación; la escena fija entorno y dirección salvo en «Personalizado»).
  - `nucleo/ajustes_avanzados.py`: 🔧 Ajustes Avanzados por marco sin Streamlit (límites de cada control, valores efectivos y «_guardado» como los entrega la barra lateral, y guardado en `config_por_marco`, `eval_por_marco` con su `estado_ui` y el primer nivel si es el marco a la vista).
  - `nucleo/ajustes_notificaciones.py`: 🔔 Notificaciones desde la API sin Streamlit (generales y por marco en `ntfy_por_marco`, recomputación de `ntfy_mov_marcos`, sin exponer `ntfy_tema`).
  - `nucleo/ajustes_alertas.py`: 🎯 Alertas de precio desde la API sin Streamlit (último precio y niveles rápidos desde `datos_vivo.pkl`, creación/edición/reactivación/borrado con `olvidar_alerta_precio`).
  - `nucleo/ajustes_presets.py`: lectura, guardado, composición/aplicación y borrado de presets parciales («Chunckies») desde la API sin exponer ni sobrescribir secretos (`ntfy_tema`).
  - `nucleo/exportar_importar.py`: 📦 pasar la información de una instancia a otra con un solo CSV (`seccion,clave,valor`): operaciones, Diario, capital, activos, ajustes, Chunckies, alertas, eventos propios, señales y notificaciones, sin `ntfy_tema`, Replay ni lo que la app descarga sola. Al exportar y al importar se elige qué partes en un pop-up: las listas se combinan sin duplicar ni borrar (una operación y sus ventas parciales van juntas; la del archivo solo sustituye a la de aquí si es posterior), los ajustes se reemplazan, y con activos y favoritos se elige añadir (los de aquí primero) o reemplazar (`modo_activos`); junto a las operaciones se elige si lo que ganaron o perdieron se suma al capital de aquí (`sumar_capital`), que se excluye con traer el capital del archivo (este solo se propone si va por delante), y, salvo con el del archivo, la curva se recalcula con el capital de aquí (`capital_cuenta.encajar_importados`; una operación que se borró del Diario y vuelve no se suma ni mueve la curva, porque el capital ya la contaba: `ya_contados`; si solo lo parece, no se propone sumarla: `quiza_contados`; las que se borran se recuerdan en `<carpeta del motor>/capital_borradas.json`: si se restaron del capital, vuelven a sumar), la misma operación apuntada a mano en las dos no se duplica, y el resumen dice qué es distinto aquí, qué ya está apuntado y qué viene dañado (unos ajustes cortados se rechazan enteros); se puede deshacer mientras la API siga abierta, respetando lo que se cambie después. Un ajuste nuevo viaja solo; un dato nuevo guardado fuera de `user_config.csv` hay que añadirlo aquí. Las notificaciones importadas llevan id negativo (ni suenan ni cuentan para el límite del móvil) y una alerta cuyo precio ya se alcanzó entra como disparada.
  - `nucleo/grafico_calculos.py`: cálculo puro de Votos por vela, Confluencia (EMA) y avisos cerrables (quiebre de impulso, posible divergencia 5m, desaceleración y niveles HTF): lo cerrado en vivo se persiste en `.ticker_cache.json`; en ⏪ Replay van aparte, solo en memoria, y reaparecen al volver a una vela anterior y repetirla.
  - `nucleo/vela_fantasma.py`: 👻 vela fantasma de 4️⃣ Gráfico (todos los marcos, solo modo avanzado): añade en memoria una vela supuesta detrás de las cerradas (en 1D y 1W, en el sitio de la del día o la semana, que Yahoo ya publica a medias; siempre en horario regular), recalcula los indicadores de ese activo y lo evalúa a él solo; no toca lo publicado, los avisos ni las señales grabadas.
  - `nucleo/prob_cierre.py`: 🎲 probabilidad de que la vela en curso cierre en cada tramo del 📏 Barrido, según lo que se movieron todos los activos publicados a esa hora y con ese tiempo por delante (en ATR de 5m; sin opinar sobre la dirección; la vela de las 09:30 usa solo otras aperturas; los días enteros que falten en 1W, o en 1D en Replay, salen de los cierres diarios de 2 años, en ATR diario).
  - `nucleo/premarket_datos.py`: descarga y ejecución del Escáner Pre-Market de Gappers (04:00–09:29 NY) sin Streamlit.
  - `nucleo/config_escritura.py`: validación y guardado de ajustes desde la API (General, Activos en Radar, 👁️ Vistas, 💼 Gestión de Riesgo, 🌐 Contexto Macro, stop/R:R, 🔧 Ajustes Avanzados, 🔔 Notificaciones por marco, interruptores de 🎯 Alertas, 📹 Registro de Señales y estados de menú de tablas `tc_*`): actualiza `user_config.csv`, la foto del motor y la marca `config_externa.json` para que Streamlit recargue sin pisar el cambio.
  - `nucleo/senales_detalle.py`: Resumen por Setup y textos del detalle de configuración grabada (Contexto Macro y Ajustes Avanzados) de la pestaña 5️⃣, usados por la API.
  - `nucleo/portafolio_sectores.py`: portafolio diversificado por sectores de la pestaña 2️⃣ (sectores con caché, selección por Confluencia, avisos).
  - `nucleo/ticker_cache_disco.py`: lectura/escritura atómica de `.ticker_cache.json` sin Streamlit.
  - `nucleo/calendario_resultados.py`: 📅 próximas presentaciones de resultados (earnings) desde yfinance en segundo plano, con caché diaria en `<carpeta del motor>/resultados_empresas.json` (columna «Resultados» del Cuadro, aviso en las tarjetas del básico y motivo de cautela de la entrada; la descarga solo se habilita en la app real, nunca en pruebas).
  - `nucleo/entrada_escalonada.py`: sugerencia de entrada completa o escalonada (1, 2 o 3 partes) según los motivos de cautela de la señal, sin cambiar Stop ni total de acciones (columna «Entrada» del Cuadro y bloque «🪜 Cómo entrar» del modo básico).
  - `nucleo/salida_escalonada.py`: sugerencia de salida por partes (todo en el objetivo, o vender una parte en +1R y subir el Stop a breakeven, y otra a mitad de camino entre +1R y el objetivo con objetivos de +3R o más: +2R con +3R, +5.5R con +10R; máximo 3 partes), con su texto para el aviso de +1R y la segunda venta (vender otra parte y Stop a +1R); con la posición abierta, `estado_salida` descuenta los cierres parciales ya hechos en cada paso para no pedir dos veces la misma parte y muestra el plan en «Ver detalles» (columna «Salida» del Cuadro, bloque «🏁 Cómo salir» del modo básico, avisos de 6️⃣ Posiciones y ntfy; en las posiciones abiertas y sus avisos, solo con 💼 Gestión de Riesgo activada).
  - `nucleo/partes_entrada.py`: 🪜 partes pendientes del plan de entrada escalonada guardado en la posición al confirmar «✅ Entré» (`plan_entrada`): cuándo toca la siguiente (retroceso al nivel de mejora o vela siguiente a favor; no se propone con el Stop u objetivo tocado ni tras +1R, y queda en pausa con la señal en contra o alrededor de un evento macro importante, o en los últimos 15 minutos de la sesión en marcos intradía), con su texto para la tarjeta del modo básico y 6️⃣ Posiciones; también se guarda al registrar desde el Radar o 6️⃣ (`plan_entrada` de `GET /api/posiciones/plan-radar`: parte 1 propuesta, solo a favor de la señal); mandan las acciones compradas en total (corregir la cantidad a mano las ajusta) y la entrada se da por terminada al subir el Stop a breakeven, vender una parte o con «✋ No pondré más partes».
  - `nucleo/capital_cuenta.py`: 💰 capital de la cuenta: cada cierre real (también por partes y EOD) guarda en la operación el capital que había en 💼 Gestión de Riesgo (`capital_cierre`) y le suma su resultado (`config_escritura.sumar_al_capital`); crecimiento del periodo sin contar lo que se mete o se saca (tarjeta «Capital» y curva del Diario; con filtros de activo, sector o motivo, solo lo que aportaron esas operaciones), corrección por operación y relleno, una sola vez, de los cierres anteriores. Las ficticias, los Chunckies y restablecer no lo tocan; al borrar del Diario se elige si se resta (`restar_capital` de `POST /api/posiciones/cerradas/eliminar`, por defecto no; `eliminar_cerradas`) y la curva queda seguida en los dos casos; el límite de pérdida diaria en % se mide con el del inicio del día.
  - `nucleo/riesgo_correlacionado.py`: 🔗 riesgo abierto concentrado por sector y dirección entre posiciones abiertas (sectores de la caché de Portafolio, descarga en segundo plano solo en la app real) para el banner de `GET /api/estado-global` (umbral `pct_riesgo_correlacionado`, 0 = sin aviso).
  - `nucleo/macro_automatico.py`: 🤖 escena «Automático» de 🌐 Contexto Macro: régimen del día (tendencia alcista/bajista, rango o volatilidad alta) a partir de SPY, QQQ y el VIX del cierre anterior (`vix_diario.json` en la carpeta del motor), aplicado al construir el asesor, como banner y como motivo de cautela de la entrada escalonada.
  - `nucleo/calendario_macro.py`: 🗓️ calendario macro automático: una vez al día, en segundo plano y solo en la app real (hilo de la API), descarga festivos y cierres tempranos (NYSE), decisiones de la Fed y datos de EE. UU. (Yahoo) a `<carpeta del motor>/calendario_macro.json` y escribe los de los próximos 45 días en `eventos_macro` con `fecha`, activos afectados y `auto_id`; respeta las filas editadas, no repone las quitadas salvo con «↩️ Recuperar quitados» (`POST /api/ajustes/macro/recuperar-evento`, `calendario_macro_tabla.json`), retira las pasadas y solo reescribe esa fila de `user_config.csv` (sin contarlo como cambio de ajustes).
  - `nucleo/eventos_macro.py`: 📅 eventos macro con `fecha` (vacía = todos los días): si cuentan ese día (también en Replay), aviso «📅 Hoy» del banner, motivo para entrar por partes y pausa de partes nuevas alrededor de la hora (impacto ALTO o MEDIO).
  - `nucleo/sesion_bolsa.py`: 🏛️ festivos y hora de cierre de cada día (16:00 o cierre temprano) leídos de ese archivo; los usan el horario del motor, el aviso de cierre, la pausa de partes y la validación de horarios de posiciones.
  - `nucleo/laboratorio_filtros.py`: 🧪 Laboratorio de filtros de la pestaña 5️⃣ (acierto, expectativa, rachas y caída máxima de la muestra con y sin filtros de dirección, confluencia, probabilidad, activos y tramos de factores, con desglose por factor).
  - `nucleo/cuadro_ejecucion.py`: tabla «Cuadro Detallado de Ejecución y Sizing», ayudas de columnas, etiquetas de Prob. Éxito/Espacio y KPIs superiores de la pestaña 1 (usado por la API).
  - `nucleo/posiciones_logica.py`: formateadores, cálculo de tamaño de posición desde monto, estados de abiertas y estilos CSS de celdas.
  - `nucleo/posiciones_vista.py`: filas de «📌 Posiciones Abiertas» (con la columna «Plan» de entrada y salida por partes; el plan y sus avisos solo salen con 💼 Gestión de Riesgo activada) y del Diario de cerradas, texto y acciones sugeridas de alertas de salida (`detalle_alerta_salida`), etiquetas de selectores y `extraer_plan_ticker_desde_tablero`, usados por la API.
  - `nucleo/firmas_eval.py`: `CLAVES_IGNORAR_EVAL`, `firma_muestra` (de qué ajustes y contexto macro depende la muestra de velas de la Prob. Éxito; los de `CLAVES_IGNORAR_MUESTRA` no la recalculan y uno nuevo sí, mientras no se añada ahí), clasificación de marcos swing, formateo puro de barra de estado y recorte incremental de Replay.
  - `nucleo/coordinacion_motor.py`: armado de foto de config para el motor y política de canales UI vs motor (`espejo_movil`, `posiciones_al_movil`, `solo_conciliar`).
- **Motor en segundo plano y datos de mercado:**
  - `nucleo/market_service.py`: lógica pura de `MarketDataService` (recorte de sesión regular, referencia de precio, evaluación de tableros/posiciones, lectura del paquete publicado por el motor y descargas en fondo), sin dependencia de Streamlit.
  - `nucleo/retro_background.py`: ejecución de grabaciones retrospectivas en segundo plano o delegadas al motor vía cola de trabajos, sin dependencia de Streamlit.
  - `nucleo/motor_estado.py`: latido del motor, foto de configuración compartida (`config_interfaz.pkl`), velas/tableros publicados (`datos_vivo.pkl`), rutas compartidas de historial móvil y marca `config_externa.json` (ajustes guardados desde la app React).
  - `nucleo/cola_trabajos.py`: cola persistente en SQLite (`.motor/cola_trabajos.db`) para encargos de la interfaz al motor (grabaciones retrospectivas).
  - `nucleo/ciclo_vivo.py`: ciclo en vivo sin interfaz (descargar velas → evaluar marcos vigilados → grabar señales → enviar notificaciones `ntfy`); descarga siempre los activos con posición abierta o alerta de precio activa aunque no estén en el Radar; si Yahoo no devuelve las velas de un activo usa las anteriores hasta 30 min, y si no devuelve nada no publica. Cero imports de `streamlit`.

### `api/` (API local FastAPI, sin `streamlit`; escrituras locales seguras con `_exigir_origen_local`)
- `api/main.py`: aplicación FastAPI (`crear_app`, CORS y `Host` acotados a `127.0.0.1`/`localhost`) pensada para escuchar únicamente en `127.0.0.1:8600`.
- `api/esquemas.py`: modelos Pydantic v2 de respuesta.
- `api/seguridad.py`: redacción recursiva de secretos (`ntfy_tema`, `NTFY_TOPIC`, tokens/claves) y saneamiento JSON (`NaN`/`Inf`/`Timestamp`).
- `api/lectura_segura.py`: lectura tolerante a concurrencia (reintentos breves, caché por id de `datos_vivo.pkl`, sin escribir archivos).
- `api/barrido_activos.py`: 📏 barrido de los activos a la vista en ⭐ Favoritos o en el Cuadro (todos los marcos): rango automático por activo que deja fuera ~1 % de los cierres, evaluaciones a saltos que se afinan casi al centavo donde cambia la señal, tramos y probabilidades comunes con el barrido de 4️⃣ Gráfico (que sin rango escrito usa el mismo automático) y reparto en procesos auxiliares que se cierran tras 10 min sin uso.
- `api/evaluacion_paralela.py`: reparto entre 4 procesos de lo que la API calcula en vivo activo por activo (Cuadro y muestra de velas de la Prob. Éxito), con el mismo resultado y en el orden de 📡 Activos en Radar; con menos de 8 activos, los procesos arrancando o un fallo se calcula como siempre; se cierran tras 10 min sin uso, o con la app si esta se cierra de golpe (como los del Replay y el barrido, `replay_paralelo._w_inicio`).
- `api/rutas/`:
  - `salud.py`: `GET /api/salud` (latido, salud del motor y metadatos de `datos_vivo`), `GET /api/estado-global` (banners transversales de límite diario, alertas de posiciones, riesgo simultáneo, tickers sin datos y estado de Replay) y `POST /api/refrescar` (descarga y publicación manual inmediata sin enviar `ntfy`).
  - `config.py`: `GET /api/config` y `GET /api/config/marcos/{marco}` (sin secretos).
  - `grafico.py`: `GET /api/grafico/{ticker}/{marco}` (pestaña 4️⃣: velas e indicadores publicados, ventana Desde/Hasta sesión y hora, ORB, niveles clave, 🧱 niveles 1D·1W·1M, perfil de volumen, líneas de posiciones abiertas, Votos por vela, Confluencia EMA, Espacio/1R y avisos cerrables; horas NY como UTC para lightweight-charts), `POST /api/grafico/avisos/cerrar` y `GET/PUT /api/grafico/lista-personalizada`.
  - `grafico.py` también sirve `GET /api/grafico/{ticker}/{marco}/fantasma` (👻 veredicto si la vela en curso cerrara a cierto precio; la apertura, el máximo, el mínimo y el volumen son los que lleva en Yahoo; sin `cierre`, también el precio; con `con_rango=true`, además el rango automático del barrido con el precio de ahora, que los campos Desde/Hasta/Paso siguen solos sin barrer hasta que se tocan; panel en `web/src/grafico/PanelVelaFantasma.tsx`; trae la fila del resumen del activo con esa vela, que usan ese panel y la casilla «Precio en vivo», `web/src/grafico/usePrecioEnVivo.ts`, cada 13 s; en el modo básico va siempre puesto, sin casilla) y `GET /api/grafico/{ticker}/{marco}/barrido?desde=&hasta=&paso=` (📏 veredicto y confluencia de esa vela en cada precio de cierre del rango, máximo 300 pasos; sin rango, el automático, que es con el que se abre; `web/src/grafico/BarridoFantasma.tsx`) y `GET /api/barrido/{marco}?tickers=` (📏 barrido de varios activos a la vez para las tablas del Radar; el cálculo está en `api/barrido_activos.py`).
  - `volumen.py`: `GET /api/volumen/{marco}` (pestaña 3️⃣: escáner de volumen y flujo institucional unido por Ticker con el Diagnóstico numérico del marco) y `POST /api/volumen/premarket` (🌅 Escáner Pre-Market de Gappers con marca `En_Radar`).
  - `mercado.py`: `GET /api/cuadro/{marco}` y `GET /api/velas/{ticker}/{marco}` (lee `datos_vivo.pkl` publicado por el motor, sin recalcular ni descargar).
  - `notificaciones.py`: `GET /api/notificaciones` (filtros por marco, tipo, activo, fecha NY, `desde_id` y paginación sobre `.notificaciones.db`) y escrituras locales seguras `POST /api/notificaciones/vistas` y `POST /api/notificaciones/borrar` (por `ids`, `hasta_id` o `filtro`).
  - `portafolio.py`: `GET /api/sectores` (🏷️ sector de cada activo del Radar, Favoritos y posiciones abiertas, para los selectores «Por sector»; los que falten se piden en segundo plano) y `GET /api/portafolio` (pestaña 2️⃣: dirección, marco, máx. por sector e índices; usa el mismo Cuadro que el Radar, sin descargar velas).
  - `posiciones.py`: `GET /api/posiciones`, `GET /api/posiciones/vista` (pestaña 6️⃣: alertas con acciones sugeridas, KPIs, abiertas evaluadas con detalle/trailing, EOD, parámetros/horario/límite diario, Diario y Resumen por Setup; el Diario se filtra por periodo, tipo, activos (todos, favoritos, `sectores` o `tickers`: en la web, un solo selector) y motivo), `GET /api/posiciones/plan-radar`, `GET /api/posiciones/calcular-tamano`, y escrituras locales seguras (403 fuera de localhost, 415 sin JSON, bajo `PositionManager.bloqueo_posiciones()`): `POST /api/posiciones`, `POST /api/posiciones/{id}/cerrar`, `POST /api/posiciones/{id}/ignorar-alerta`, `PATCH /api/posiciones/{id}`, `POST /api/posiciones/{id}/breakeven`, `POST /api/posiciones/{id}/trailing-sl`, `POST /api/posiciones/{id}/descartar-parte` (🪜 «✋ No pondré más partes»), `POST /api/posiciones/cerrar-eod`, `POST /api/posiciones/abiertas/eliminar`, `PATCH /api/posiciones/cerradas/{id}` (motivo, nota, precio de salida, que recalcula la ganancia, y capital al cerrar), `POST /api/posiciones/cerradas/rellenar-capital`, `POST /api/posiciones/cerradas/eliminar` y `PUT /api/posiciones/plantilla-condiciones` (⭐ guardar / 🚫 desactivar la plantilla por defecto de condiciones de cierre, también en la foto del motor).
  - `presets.py`: `GET /api/presets` (sin secretos), `POST /api/presets` (guardar/actualizar Chunckie desde config actual), `POST /api/presets/aplicar` (componer y aplicar Chunckies con respaldo previo), `POST /api/presets/deshacer` y `DELETE /api/presets/{nombre}`.
  - `ajustes.py`: `PUT /api/ajustes` (guarda ajustes compartidos, vistas, filtros de mapas de calor, `tc_*` de tablas, stop/R:R, avanzados y notificaciones por marco; 422 con errores por campo, 403 fuera de `localhost`/`127.0.0.1`, 415 sin JSON), `POST /api/ajustes/copiar-marco`, `POST /api/ajustes/restablecer` (conservando siempre `ntfy_tema`; la foto del motor recibe los Ajustes Avanzados efectivos y su `estado_ui`), `PUT /api/ajustes/ntfy-tema` (✏️ topic de ntfy solo escritura, nunca se devuelve), `PUT /api/ajustes/basico-avanzado` (modo básico: usar en ese marco los filtros del modo avanzado en vez de un estilo; `basico_marcos_avanzado`, `nucleo/perfiles_modo.py`), `PUT /api/ajustes/marco` (⏱️ Marco Temporal Global: lo guarda y carga al primer nivel los ajustes propios de ese marco), `GET /api/ajustes/macro`, `GET /api/ajustes/avanzados/{marco}`, `GET /api/ajustes/notificaciones/{marco}`, `GET/POST/PATCH/DELETE /api/ajustes/alertas` (+ `/reactivar`) y `POST /api/ajustes/validar-tickers`.
  - `datos.py`: `GET /api/datos/partes` (📦 qué se puede exportar y cuánto pesa), `GET /api/datos/exportar?secciones=&nombre=` (CSV con esas partes, o con todas, y el nombre de archivo escrito en el pop-up), `POST /api/datos/analizar` (qué trae un archivo y qué cambiaría aquí, sin tocar nada), `POST /api/datos/importar` (solo las `secciones` elegidas) y `POST /api/datos/deshacer`.
  - `replay.py`: `GET/PUT /api/replay/estado` (⏪ Modo Replay, navegación por fecha/hora NY y backtesting ficticio con recorte sin fuga futura compartido por Radar, Portafolio, Volumen, Gráfico y Posiciones), `POST /api/replay/retro/iniciar`, `POST /api/replay/retro/cancelar` y `POST /api/replay/retro/descartar-resultado` (📼 Grabación retrospectiva en segundo plano o delegada al motor).
  - `senales.py`: `GET /api/senales` (historial con seguimiento actual, sin persistir), `GET /api/senales/{id}/detalle`, `PATCH /api/senales/{id}` (Operada/Nota), `POST /api/senales/csv`, `POST /api/senales/eliminar`, `POST /api/senales/vaciar` (pausa grabación), `GET /api/senales/calibracion` (Probabilidad Calibrada PAVA + Wilson 95%, muestra por ajustes y 1R grabados), `PUT /api/senales/calibracion/config-1r` y `POST /api/senales/laboratorio` (🧪 Laboratorio de filtros, solo lectura).
  - `radar.py`: `GET /api/radar/{marco}` (KPIs, Favoritos, Cuadro Detallado, resumen fijo del activo de 4️⃣ Gráfico que no depende de 👁️ Vistas, matrices de mapas de calor de estrategias e indicadores, caché de tickers y datos para registro rápido; con `prob_despues=true` responde en cuanto están los veredictos, con `prob_pendiente` si la Prob. Éxito y la «Entrada» aún se calculan, y la siguiente petición sin él trae la tabla entera; si además se pasan los activos a la vista (`visibles` o `primeros`) y el Cuadro no está calculado, responde solo con ellos y los favoritos, `parcial`: sin KPIs ni mapas de calor, sin grabar señales y sin guardarlo en caché; `obtenerRadarPorPasos` en la web, no en el modo básico ni, para lo parcial, con filtros u orden puestos) y `GET/PUT /api/cache-tickers` (memoria caché compartida en `.ticker_cache.json`).
  - `ws.py`: `WebSocket /ws/eventos` (empuja notificaciones nuevas, cambios en `datos_vivo.json` y cambios de salud del motor).

### `web/` (frontend React + TypeScript + Vite + Mantine oscuro + lightweight-charts)
- `web/vite.config.ts`: servidor de desarrollo en `127.0.0.1:5173` con proxy `/api` → `http://127.0.0.1:8600` y `/ws` → `ws://127.0.0.1:8600`.
- `web/src/api/`: tipos TypeScript (`tipos.ts`), cliente `fetch` tipado (`cliente.ts`) y hook WebSocket (`useEventosWs.ts`).
- `web/src/cache/`: memoria caché compartida de tickers (`TickerCache.tsx`: `TickerCacheProvider`, `BarraGuardarCache` con `Visibles`/`Primeros N`, `BotonCargarCache` `📋`, y `useTickerCache.ts`: `useTickerCache`, `usePrecargarCache`) con prueba Vitest (`TickerCache.test.tsx`).
- `web/src/sectores/`: 🏷️ selector «Por sector» (`SelectorSectores.tsx`, `sectores.ts`) de 🔔 Notificaciones, 📹 Registro de Señales, grabación retrospectiva, mapas de calor y 4️⃣ Gráfico; donde solo se mira, «Sin sector» es una opción más. `useSectorEnMenu.ts` añade «Sector» a los filtros y al orden de `MenuTabla` en las tablas sin esa columna (`GET /api/sectores?tickers=` da también los activos que ya no están en el Radar).
- `web/src/util/usePagina.ts`: página en la que estás de cada tabla paginada, recordada en la sesión del navegador (al recargar o actualizar sigues en ella; otra pestaña empieza por la 1). Solo vuelve a la 1 al cambiar filtros, orden o filas por página.
- `web/src/util/CampoNumero.tsx`: campo numérico de los ajustes (⚙️ Ajustes y configuración 1R de 5️⃣): borrado vuelve al valor que tenía al entrar en él. En 6️⃣ Posiciones, en cambio, un campo vacío cuenta como 0 (sin SL/TP).
- `web/src/marco/`: ⏱️ Marco Temporal Global en la cabecera (`MarcoGlobal.tsx`: `MarcoGlobalProvider`, `SelectorMarcoGlobal`; `useMarcoGlobal.ts`), que siguen Radar, Volumen, Gráfico y Calibración. La capa de carga dura lo que tarda la pestaña a la vista: `web/src/replay/cargaReplay.ts` (`pestanasQueEsperan`) dice qué lecturas pintan cada una; una lectura nueva lenta o de fondo se añade ahí para que no retenga la pantalla (prueba `cargaMarco.test.ts`).
- `web/src/EncabezadoGlobal.tsx` y `web/src/BarraReplay.tsx`: barra de estado global (motor, última descarga, `🔄 Actualizar Datos Ahora`), banners transversales (límite de pérdida diaria, alertas de posiciones abiertas, riesgo simultáneo) y barra interactiva de ⏪ Modo Replay (selector de marco, fecha/hora NY, `⏮️`/`⏭️`/salto y `⏹️ Salir a vivo`).
- `web/src/tablas/`: menú de filtros multicolumna y ordenamiento multinivel (`motorFiltros.ts`, `MenuTabla.tsx`, `useEstadoMenuTabla.ts`) sincronizado con `user_config.csv` (`tc_*`) e integrado en Cuadro Detallado, Portafolio, Volumen/Diagnóstico, Pre-Market, Señales, Posiciones Abiertas y las operaciones cerradas del Diario (con menú, la tabla no se ordena al pulsar la cabecera; `sinFiltro` quita del menú las columnas que la pantalla ya filtra encima, como Gap % y Vol. Pre en Pre-Market), con prueba Vitest (`MenuTabla.test.tsx`).
- `web/src/basico/`: 🌱 modo básico. **🎯 ¿Qué hago ahora?** (`QueHagoAhora.tsx`, `semaforo.ts`) enseña primero las operaciones abiertas (las que tienen la señal en contra, delante y con esa señal en su misma fila) y después las señales sin tomar por color y fuerza (`ordenarSenales`): 6 a la vista y el resto tras «Ver las otras N señales»; una operación nunca se pliega, con prueba Vitest (`QueHagoAhora.test.tsx`).
- `web/src/radar/`: pantalla **1️⃣ Radar y Decisión** (`formato.ts`, `AyudaMarkdown.tsx`, `TablaRadar.tsx`, `MapasCalor.tsx`, `PosicionRapida.tsx`, `RadarDecision.tsx`) con 🌅 Escáner Pre-Market (primera tabla, con columna `En_Radar` y envío de gappers al Radar), Favoritos editables, caché de tickers (`📋`), `MenuTabla`, registro rápido de posición, 📏 barrido propio de Favoritos y del Cuadro (`useBarridoTabla.ts`, `CeldaBarrido.tsx`, `barridoTabla.ts`: solo las filas a la vista; al pulsar una celda se abre en 4️⃣ Gráfico con `web/src/grafico/pedirBarrido.ts`) y mapas de calor con filtros/orden sincronizados y paginación persistente, y pruebas Vitest (`formato.test.ts`, `RadarDecision.test.tsx`).
- `web/src/portafolio/`: pantalla **2️⃣ Portafolio** (`formato.ts`, `Portafolio.tsx`) con `MenuTabla` y pruebas Vitest (`formato.test.ts`, `Portafolio.test.tsx`).
- `web/src/volumen/`: pantalla **3️⃣ Volumen e Indicadores** (`formato.ts`, `SeccionPreMarket.tsx`, `VolumenIndicadores.tsx`) con `MenuTabla` y pruebas Vitest (`VolumenIndicadores.test.tsx`, `SeccionPreMarket.test.tsx`).
- `web/src/grafico/`: pantalla **4️⃣ Gráfico y Estructura** con `lightweight-charts` (`formato.ts`, `GraficoVelas.tsx`, `GraficoEstructura.tsx`) incluyendo ventana Desde/Hasta sesión y hora, botones rápidos 1-clic (≤12 activos), lista personalizada persistida en `.ticker_cache.json`, Votos por vela, Confluencia (EMA), Espacio/1R ($) y avisos cerrables de quiebre/divergencia/desaceleración/HTF (siempre a la vista, los activos primero); los controles que se tocan poco van en «⚙️ Opciones» y la tabla resumen añade la fila de la vela fantasma, con pruebas Vitest (`formato.test.ts`, `GraficoEstructura.test.tsx`).
- `web/src/senales/`: pantalla **5️⃣ Señales y Calibración** (`formato.ts`, `PanelCalibracion.tsx`, `SenalesCalibracion.tsx`, `LaboratorioFiltros.tsx`) con KPIs, `MenuTabla`, Operada/Nota editables, borrado de seleccionadas y vaciado confirmado, CSV, Resumen por Setup, detalle de configuración y 🎯 Probabilidad Calibrada (curva SVG, selector de ajustes avanzados de muestra, configuración 1R colapsable, guía rápida y tabla de bins) y 🧪 Laboratorio de filtros, con prueba Vitest (`SenalesCalibracion.test.tsx`).
- `web/src/posiciones/`: pantalla **6️⃣ Posiciones y Diario** (`formato.ts`, `PosicionesDiario.tsx`, `EditorCondicionesCierre.tsx`, `GestionPosicionAbierta.tsx`, `RegistrarPosicion.tsx`, `PlanEntradaLinea.tsx`, `TarjetaParteEntrada.tsx`, `DiarioEdicion.tsx`) con `MenuTabla`, alertas con cierre/ignorar, KPIs, posiciones abiertas seleccionables con borrado confirmado, cierre masivo Flat EOD, gestión completa, registro real/ficticio y Diario.
- `web/src/ajustes/`: barra lateral **⚙️ Ajustes** (cajón izquierdo, que se abre con su pestaña vertical en el borde izquierdo) con ⚙️ Configuración (incl. autoguardado, copiar entre marcos y restablecer por defecto), 📡 Activos en Radar (`🔤 A–Z`, `↩️ Deshacer`, `🧹 Quitar sin datos`), 👁️ Vistas, 💼 Gestión de Riesgo, 🌐 Contexto Macro y Eventos, 🔧 Ajustes Avanzados, 🔔 Notificaciones por marco (con sonidos independientes y aviso de prueba), 🎯 Alertas de precio, 📹 Registro de Señales, ⏪ Modo Replay y Grabación Retrospectiva (`SeccionReplayRetro.tsx`) 🧩 Presets (Chunckies con vista previa, solapamiento, editar y deshacer) y 📦 Exportar e importar (`SeccionDatos.tsx`) (`campos.ts`, `BarraAjustes.tsx`, `SeccionVistas.tsx`, `SeccionMacro.tsx`, `SeccionAvanzados.tsx`, `SeccionNotificaciones.tsx`, `SeccionAlertas.tsx`, `SeccionGrabacion.tsx`, `SeccionReplayRetro.tsx`, `SeccionPresets.tsx`) y pruebas Vitest (`campos.test.ts`, `BarraAjustes.test.tsx`).
- `web/src/eventos/`: **pestaña vertical «Eventos»** en el borde derecho, encima de Notificaciones y solo en modo avanzado (`SidebarEventos.tsx`, `PanelEventos.tsx`): tabla de eventos programados de 🌐 Contexto Macro con guardado propio inmediato (textos al salir del campo); en ⚙️ Ajustes quedan solo las reglas. Un solo panel derecho abierto a la vez (`web/src/util/panelDerecho.ts`).
- `web/src/notificaciones/`: **pestaña vertical fija en el borde derecho** que despliega el sidebar de historial de notificaciones + **avisos flotantes (toasts) y tonos Web Audio** (`SidebarNotificaciones.tsx`, `PanelNotificaciones.tsx`, `ToastsNotificaciones.tsx`, `sonidos.ts`, `FiltrosNotificaciones.tsx`, `TarjetaNotificacion.tsx`, `CuerpoNotificacion.tsx`, `formato.ts`) y pruebas Vitest (`formato.test.ts`, `PanelNotificaciones.test.tsx`, `SidebarNotificaciones.test.tsx`).

### `tests/` (308 pruebas en 40 archivos `unittest.TestCase`)
- Pruebas originales (56): `test_desaceleracion.py` (17), `test_grabar_direccion.py` (5), `test_multiplicador_estructura.py` (9), `test_nuevas_features.py` (5), `test_posiciones.py` (11), `test_presets_y_reset.py` (1), `test_retro_horario_cache.py` (2), `test_sync_scheduler.py` (6). Auditoría de diciembre de 2026: `test_auditoria_qa.py` (14). Al retirar Streamlit se eliminaron las pruebas que solo cubrían su interfaz (`AppTest`, vistas y gráficos Plotly); las de lógica usan ahora `nucleo/` directamente.
- Pruebas de `nucleo/` (77): `test_vela_fantasma_dias.py` (8), `test_nucleo_config.py` (11), `test_nucleo_diario_metricas.py` (14), `test_nucleo_ntfy_senales.py` (10), `test_nucleo_ntfy_eventos.py` (8), `test_nucleo_historial.py` (6), `test_nucleo_motor_horario.py` (7), `test_nucleo_presets_posiciones.py` (8), `test_nucleo_prob_cierre.py` (5).
- Avisos y grabaciones por sector: `test_alcance_sector.py` (6).
- Exportar e importar: `test_api_datos.py` (32).
- Pruebas de `api/` (122): `test_api_barrido_activos.py` (5), `test_api_evaluacion_paralela.py` (6), `test_api_prob_exito.py` (5), `test_api_capital_cuenta.py` (13), `test_api_ajustes.py` (8), `test_api_ajustes_avanzados.py` (4), `test_api_ajustes_macro.py` (4), `test_api_ajustes_notificaciones.py` (3), `test_api_grafico.py` (6), `test_api_lectura.py` (9), `test_api_migracion_extra.py` (8), `test_api_notificaciones_escritura.py` (2), `test_api_paridad_streamlit.py` (11), `test_api_portafolio.py` (6), `test_api_posiciones_escritura.py` (8), `test_api_posiciones_vista.py` (4), `test_api_radar.py` (11), `test_api_senales.py` (5), `test_api_volumen.py` (3), `test_api_ws.py` (2).

---

## 2. Cómo arrancar la aplicación

### Modo normal (motor + React + API FastAPI)
- **macOS / Linux:** `./iniciar.sh` (o doble clic en `iniciar.command` en macOS).
- **Windows:** `iniciar.bat`.
- Abre **React + FastAPI** en `http://127.0.0.1:8600` (compilando `web/dist` automáticamente si falta y existe `npm`).
- Flags opcionales: `--sin-motor` (sin motor en segundo plano), `--sin-navegador` (no abre el navegador automáticamente).

### Arranque manual para pruebas / desarrollo
- **Puertos:** NUNCA usar el puerto `8510`, pertenece a otro proyecto.
- **Motor en segundo plano:**
  ```bash
  .venv/bin/python motor.py            # bucle continuo
  .venv/bin/python motor.py --una-vez  # un solo ciclo (usar TRADING_MOTOR_DIR temporal al probar)
  ```
- **API FastAPI (solo lectura, loopback `127.0.0.1:8600`):**
  ```bash
  .venv/bin/python -m uvicorn api.main:app --host 127.0.0.1 --port 8600
  ```
  En Windows:
  ```bat
  .venv\Scripts\python -m uvicorn api.main:app --host 127.0.0.1 --port 8600
  ```
  Documentación interactiva disponible en `http://127.0.0.1:8600/docs`. Nunca exponer en `0.0.0.0`.
- **Frontend React (`web/`, solo desarrollo en `127.0.0.1:5173`):**
  ```bash
  cd web
  npm install        # primera vez
  npm run dev        # abre http://127.0.0.1:5173 (requiere la API en 127.0.0.1:8600)
  npm run build      # compila producción en web/dist/
  npm run test       # pruebas Vitest + Testing Library
  npm run lint       # ESLint
  ```

---

## 3. Cómo ejecutar las pruebas (siempre aisladas)

Los archivos de `tests/` usan `unittest.TestCase` (sin necesidad de instalar `pytest` en `.venv`):

- **macOS / Linux:**
  ```bash
  TMP=$(mktemp -d)
  TRADING_CONFIG_CSV="$TMP/user_config.csv" \
  TRADING_SIGNALS_CSV="$TMP/senales.csv" \
  TRADING_MOTOR_DIR="$TMP/motor" \
  TRADING_NTFY_DIR="$TMP/ntfy" \
  TRADING_POSITIONS_JSON="$TMP/positions.json" \
  TRADING_PRESETS_JSON="$TMP/presets.json" \
  TRADING_TICKER_CACHE_JSON="$TMP/ticker_cache.json" \
  .venv/bin/python -m unittest discover -s tests
  rm -rf "$TMP"
  ```
  > Nota: **no** exportar `TRADING_DB_PATH` globalmente al correr toda la suite, porque `SignalHistoryManager.ruta_db()` prioriza `TRADING_DB_PATH` sobre el `TRADING_SIGNALS_CSV` temporal que parchea cada test individual.

- **Windows (PowerShell):**
  ```powershell
  .venv\Scripts\python -m unittest discover -s tests
  ```
  (definiendo previamente las variables `TRADING_*` hacia un directorio temporal).

---

## 4. Reglas obligatorias y archivos prohibidos

### Datos personales y archivos prohibidos
- **NUNCA** modificar, mover, borrar ni subir a git: `.streamlit/secrets.toml`, `*.db`, `*.csv` de datos, `user_config.csv`, `.ticker_cache.json`, `.ntfy_*`, `.notificaciones.db*`, `.motor/`, `user_positions.json`, `user_presets.json`.
- Las pruebas y scripts deben redirigir siempre toda escritura mediante variables de entorno:
  `TRADING_CONFIG_CSV`, `TRADING_DB_PATH`, `TRADING_SIGNALS_CSV`, `TRADING_MOTOR_DIR`, `TRADING_NTFY_DIR`, `TRADING_POSITIONS_JSON`, `TRADING_PRESETS_JSON`, `TRADING_TICKER_CACHE_JSON`.
- **NUNCA** enviar notificaciones reales a `ntfy` (ni siquiera de prueba).
- **NUNCA** detener procesos que no hayas iniciado tú (la app real y el motor pueden estar corriendo). No usar el puerto `8510`.

### Reglas de ingeniería y git
- Trabajar en rama dedicada (nunca commit directo en `main`, nunca `push` ni `merge` sin permiso).
- Commits pequeños e incrementales, **sin** `Co-Authored-By` ni atribución a IA.
- **Compatibilidad Windows:** usar `pathlib.Path`, evitar comandos exclusivos de macOS y rutas hardcodeadas con `/`.
- **Sin dependencias nuevas** sin aprobación previa.
- **Refactorización pura:** no cambiar comportamiento, textos visibles, claves de configuración, formatos de archivos guardados ni esquema SQLite; no borrar funciones, opciones ni pruebas.

---

## 5. Comportamientos críticos que deben permanecer intactos

- **Ajustes por marco temporal (`5m`, `15m`, `1h`, `4h`, `1D`, `1W`):** cada marco conserva sus propios ajustes de evaluación, stop y notificaciones; guardar con datos incompletos no debe vaciar ni sobreescribir otros marcos; aviso de «Cambios sin guardar» y botón «Descartar cambios».
- **Motor (`motor.py` + `nucleo/`):** evalúa y avisa únicamente dentro del horario elegido (regular `09:30–16:05 NY` o extendido `04:00–20:05 NY`, lunes a viernes) y reevalúa ~3 s después de cambiar cualquier ajuste de evaluación o notificaciones (`firma_eval` + `firma_notificaciones`).
- **Notificaciones:** sin duplicados, regla de los 20 minutos al volver a un marco, resumen de señales vigentes (al abrir, al cambiar ajustes o alcance, con los grupos `"Terminadas en esta vela"`, `"Ya no vigentes con estos ajustes"` y `"Siguen vigentes, pero ya no se avisan"`), resumen pendiente que sobrevive a recargas, modo silencioso fuera de horario, vela y `"desde…"` en cada aviso, copia móvil recortada al límite de ntfy (`3500` bytes) y copia web/SQLite completa.
- **Historial en SQLite (`.notificaciones.db`):** filtros por marco, tipo, activo y fecha NY; notificaciones largas colapsables (>8 líneas → 6 visibles + `"Ver N más"`).
- **Movimientos fuertes, desaceleración, posible divergencia y posiciones:** mismas condiciones, encabezados y avisos.
