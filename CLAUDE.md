# CLAUDE.md — Warren Strategy

Mapa técnico, guía de operación y reglas de desarrollo de **Warren Strategy**, plataforma de análisis de trading multi-timeframe (`5m`, `15m`, `1h`, `4h`, `1D`, `1W`) en **Python 3.12 + Streamlit 1.67**, compatible con **macOS y Windows** y en preparación para una futura migración a **FastAPI + React**.

---

## 1. Mapa del proyecto

### Raíz (`/`)
| Archivo | Responsabilidad |
|---|---|
| `iniciar.sh` / `iniciar.bat` / `iniciar.command` | Lanzadores recomendados (Linux/Mac/Windows): inician `motor.py` y la app React + FastAPI (`http://127.0.0.1:8600`), abriendo el navegador; al cerrar detienen ambos procesos. |
| `motor.py` | Proceso independiente en segundo plano: latido periódico, ciclo en vivo cada cierre de vela dentro de horario NY (regular o extendido), reevaluación ~3 s tras cambios de ajustes/notificaciones y procesamiento de la cola de trabajos retrospectivos. |
| `main.py` | Entrada CLI (modo consola) y lanzador `--ui` (solo Streamlit, sin motor). |
| `config.py` | Valores por defecto del sistema (watchlist, riesgo, 6 métodos SL, filtros, desaceleración, divergencia, macro, sincronización). |
| `market_data.py` | Descarga `5m`/`1d`/`1wk` con `yfinance`, remuestreo alineado a `09:30 NY` (`15m`, `1h`, `4h`) y cálculo de indicadores técnicos. |
| `scanner.py` | Escáner de actividad institucional (RVOL por franja horaria, apertura, ORB y Pre-Market). |
| `intraday_advisor.py` | Motor central `MultiTimeframeIntradayAdvisor`: confluencia ponderada `[-10, +10]`, filtros de calidad, sizing y veredictos. |
| `stop_loss_calculator.py` | Calculadora unificada de los 6 métodos de Stop Loss, cantidad de acciones, TP y riesgo USD. |
| `sl_live_sync.py` | Lectura en vivo de parámetros de riesgo/SL desde `st.session_state`/params y recálculo de filas de ejecución. |
| `signal_history.py` | Historial de señales en SQLite (`senales_historial.db` + copia CSV), grabación en vivo, barrido retrospectivo y seguimiento. |
| `sync_scheduler.py` | Reloj de sincronización alineado al cierre de vela en `America/New_York` y ventana de mercado (regular `09:30–16:05` / extendido `04:00–20:05`, L–V). |
| `replay_engine.py` | Motor de Modo Replay (viaje en el tiempo sin sesgo futuro en los 6 marcos). |
| `positions_manager.py` | Gestión y persistencia de posiciones reales y ficticias (`user_positions.json`), evaluación de SL/TP/+1R/condiciones de cierre y resumen de diario. |
| `escritura_atomica.py` | Escritura atómica mediante archivo temporal + `os.replace` (segura frente a cortes y concurrencia). |
| `notifications.py` | Cliente `ntfy` legado (respaldo CLI). |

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
  - `nucleo/movimientos_fuertes.py`: cálculo y deduplicación por episodio de subidas/caídas fuertes en 5m–1W.
  - `nucleo/historial_notificaciones.py`: base SQLite `.notificaciones.db`, fusión de canales, clasificación, extracción de activos/marcos y filtros.
  - `nucleo/ntfy_transporte.py`: transporte HTTP síncrono/asíncrono, circuit breaker, locks de red y RFC 2047.
  - `nucleo/ntfy_estado.py`: persistencia atómica de los 5 JSON, caché en dict inyectable, fusión disco→memoria y regla de los 20 minutos.
  - `nucleo/ntfy_formato.py`: formateo de velas/`desde…`, recorte móvil (3.500 bytes), orden por importancia y reglas de alcance/tipo.
  - `nucleo/ntfy_senales.py`: procesamiento de señales del Cuadro, desaceleración, quiebre, agrupación cerca del límite y resúmenes de vigentes.
  - `nucleo/ntfy_eventos.py`: alertas de precio, divergencia, movimientos fuertes, posiciones abiertas y cierres automáticos.
  - `nucleo/notificador_ntfy.py`: orquestador `NtfyNotifierBase` sin Streamlit (usado directamente por el motor con sesión en dict y extendido por `ui/notifications_ntfy.py`).
- **Posiciones y coordinación (sin Streamlit):**
  - `nucleo/contexto_macro.py`: 🌐 Contexto Macro y Eventos desde la API (lectura normalizada, validación; la escena fija entorno y dirección salvo en «Personalizado»).
  - `nucleo/ajustes_avanzados.py`: 🔧 Ajustes Avanzados por marco sin Streamlit (límites de cada control, valores efectivos y «_guardado» como los entrega la barra lateral, y guardado en `config_por_marco`, `eval_por_marco` con su `estado_ui` y el primer nivel si es el marco a la vista).
  - `nucleo/ajustes_notificaciones.py`: 🔔 Notificaciones desde la API sin Streamlit (generales y por marco en `ntfy_por_marco`, recomputación de `ntfy_mov_marcos`, sin exponer `ntfy_tema`).
  - `nucleo/ajustes_alertas.py`: 🎯 Alertas de precio desde la API sin Streamlit (último precio y niveles rápidos desde `datos_vivo.pkl`, creación/edición/reactivación/borrado con `olvidar_alerta_precio`).
  - `nucleo/ajustes_presets.py`: lectura, guardado, composición/aplicación y borrado de presets parciales («Chunckies») desde la API sin exponer ni sobrescribir secretos (`ntfy_tema`).
  - `nucleo/grafico_calculos.py`: cálculo puro de Votos por vela, Confluencia (EMA) y avisos cerrables (quiebre de impulso, posible divergencia 5m, desaceleración y niveles HTF) persistidos en `.ticker_cache.json`.
  - `nucleo/premarket_datos.py`: descarga y ejecución del Escáner Pre-Market de Gappers (04:00–09:29 NY) sin Streamlit.
  - `nucleo/config_escritura.py`: validación y guardado de ajustes desde la API (General, Activos en Radar, 👁️ Vistas, 💼 Gestión de Riesgo, 🌐 Contexto Macro, stop/R:R, 🔧 Ajustes Avanzados, 🔔 Notificaciones por marco, interruptores de 🎯 Alertas, 📹 Registro de Señales y estados de menú de tablas `tc_*`): actualiza `user_config.csv`, la foto del motor y la marca `config_externa.json` para que Streamlit recargue sin pisar el cambio.
  - `nucleo/senales_detalle.py`: Resumen por Setup y textos del detalle de configuración grabada (Contexto Macro y Ajustes Avanzados) de la pestaña 5️⃣, compartidos por Streamlit y la API.
  - `nucleo/portafolio_sectores.py`: portafolio diversificado por sectores de la pestaña 2️⃣ (sectores con caché, selección por Confluencia, avisos); `ui/portafolio_sectores.py` es su fachada.
  - `nucleo/ticker_cache_disco.py`: lectura/escritura atómica de `.ticker_cache.json` sin Streamlit (re-exportada por `ui/ticker_cache.py`).
  - `nucleo/calendario_resultados.py`: 📅 próximas presentaciones de resultados (earnings) desde yfinance en segundo plano, con caché diaria en `<carpeta del motor>/resultados_empresas.json` (columna «Resultados» del Cuadro, aviso en las tarjetas del básico y motivo de cautela de la entrada; la descarga solo se habilita en la app real, nunca en pruebas).
  - `nucleo/entrada_escalonada.py`: sugerencia de entrada completa o escalonada (1, 2 o 3 partes) según los motivos de cautela de la señal, sin cambiar Stop ni total de acciones (columna «Entrada» del Cuadro y bloque «🪜 Cómo entrar» del modo básico).
  - `nucleo/cuadro_ejecucion.py`: tabla «Cuadro Detallado de Ejecución y Sizing», ayudas de columnas, etiquetas de Prob. Éxito/Espacio y KPIs superiores de la pestaña 1 (compartido por Streamlit y la API).
  - `nucleo/posiciones_logica.py`: formateadores, cálculo de tamaño de posición desde monto, estados de abiertas y estilos CSS de celdas.
  - `nucleo/posiciones_vista.py`: filas de «📌 Posiciones Abiertas» y del Diario de cerradas, texto y acciones sugeridas de alertas de salida (`detalle_alerta_salida`), etiquetas de selectores y `extraer_plan_ticker_desde_tablero`, compartidos por Streamlit y la API.
  - `nucleo/firmas_eval.py`: `CLAVES_IGNORAR_EVAL`, clasificación de marcos swing, formateo puro de barra de estado y recorte incremental de Replay.
  - `nucleo/coordinacion_motor.py`: armado de foto de config para el motor y política de canales UI vs motor (`espejo_movil`, `posiciones_al_movil`, `solo_conciliar`).
- **Motor en segundo plano y datos de mercado:**
  - `nucleo/market_service.py`: lógica pura de `MarketDataService` (recorte de sesión regular, referencia de precio, evaluación de tableros/posiciones, lectura del paquete publicado por el motor y descargas en fondo), sin dependencia de Streamlit.
  - `nucleo/retro_background.py`: ejecución de grabaciones retrospectivas en segundo plano o delegadas al motor vía cola de trabajos, sin dependencia de Streamlit.
  - `nucleo/motor_estado.py`: latido del motor, foto de configuración compartida (`config_interfaz.pkl`), velas/tableros publicados (`datos_vivo.pkl`), rutas compartidas de historial móvil y marca `config_externa.json` (ajustes guardados desde la app React).
  - `nucleo/cola_trabajos.py`: cola persistente en SQLite (`.motor/cola_trabajos.db`) para encargos de la interfaz al motor (grabaciones retrospectivas).
  - `nucleo/ciclo_vivo.py`: ciclo en vivo sin interfaz (descargar velas → evaluar marcos vigilados → grabar señales → enviar notificaciones `ntfy`). Cero imports de `ui/` ni `streamlit`.

### `api/` (API local FastAPI, sin `ui/` ni `streamlit`; escrituras locales seguras con `_exigir_origen_local`)
- `api/main.py`: aplicación FastAPI (`crear_app`, CORS acotado a `127.0.0.1`/`localhost`) pensada para escuchar únicamente en `127.0.0.1:8600`.
- `api/esquemas.py`: modelos Pydantic v2 de respuesta.
- `api/seguridad.py`: redacción recursiva de secretos (`ntfy_tema`, `NTFY_TOPIC`, tokens/claves) y saneamiento JSON (`NaN`/`Inf`/`Timestamp`).
- `api/lectura_segura.py`: lectura tolerante a concurrencia (reintentos breves, caché por id de `datos_vivo.pkl`, sin escribir archivos).
- `api/rutas/`:
  - `salud.py`: `GET /api/salud` (latido, salud del motor y metadatos de `datos_vivo`), `GET /api/estado-global` (banners transversales de límite diario, alertas de posiciones, riesgo simultáneo, tickers sin datos y estado de Replay) y `POST /api/refrescar` (descarga y publicación manual inmediata sin enviar `ntfy`).
  - `config.py`: `GET /api/config` y `GET /api/config/marcos/{marco}` (sin secretos).
  - `grafico.py`: `GET /api/grafico/{ticker}/{marco}` (pestaña 4️⃣: velas e indicadores publicados, ventana Desde/Hasta sesión y hora, ORB, niveles clave, 🧱 niveles 1D·1W·1M, perfil de volumen, líneas de posiciones abiertas, Votos por vela, Confluencia EMA, Espacio/1R y avisos cerrables; horas NY como UTC para lightweight-charts), `POST /api/grafico/avisos/cerrar` y `GET/PUT /api/grafico/lista-personalizada`.
  - `volumen.py`: `GET /api/volumen/{marco}` (pestaña 3️⃣: escáner de volumen y flujo institucional unido por Ticker con el Diagnóstico numérico del marco) y `POST /api/volumen/premarket` (🌅 Escáner Pre-Market de Gappers con marca `En_Radar`).
  - `mercado.py`: `GET /api/cuadro/{marco}` y `GET /api/velas/{ticker}/{marco}` (lee `datos_vivo.pkl` publicado por el motor, sin recalcular ni descargar).
  - `notificaciones.py`: `GET /api/notificaciones` (filtros por marco, tipo, activo, fecha NY, `desde_id` y paginación sobre `.notificaciones.db`) y escrituras locales seguras `POST /api/notificaciones/vistas` y `POST /api/notificaciones/borrar` (por `ids`, `hasta_id` o `filtro`).
  - `portafolio.py`: `GET /api/portafolio` (pestaña 2️⃣: dirección, marco, máx. por sector e índices; usa el mismo Cuadro que el Radar, sin descargar velas).
  - `posiciones.py`: `GET /api/posiciones`, `GET /api/posiciones/vista` (pestaña 6️⃣: alertas con acciones sugeridas, KPIs, abiertas evaluadas con detalle/trailing, EOD, parámetros/horario/límite diario, Diario y Resumen por Setup), `GET /api/posiciones/plan-radar`, `GET /api/posiciones/calcular-tamano`, `GET /api/posiciones/diario.csv`, y escrituras locales seguras (403 fuera de localhost, 415 sin JSON, bajo `PositionManager.bloqueo_posiciones()`): `POST /api/posiciones`, `POST /api/posiciones/{id}/cerrar`, `POST /api/posiciones/{id}/ignorar-alerta`, `PATCH /api/posiciones/{id}`, `POST /api/posiciones/{id}/breakeven`, `POST /api/posiciones/{id}/trailing-sl`, `POST /api/posiciones/cerrar-eod`, `POST /api/posiciones/abiertas/eliminar`, `PATCH /api/posiciones/cerradas/{id}`, `POST /api/posiciones/cerradas/eliminar` y `PUT /api/posiciones/plantilla-condiciones` (⭐ guardar / 🚫 desactivar la plantilla por defecto de condiciones de cierre, también en la foto del motor).
  - `presets.py`: `GET /api/presets` (sin secretos), `POST /api/presets` (guardar/actualizar Chunckie desde config actual), `POST /api/presets/aplicar` (componer y aplicar Chunckies con respaldo previo), `POST /api/presets/deshacer` y `DELETE /api/presets/{nombre}`.
  - `ajustes.py`: `PUT /api/ajustes` (guarda ajustes compartidos, vistas, filtros de mapas de calor, `tc_*` de tablas, stop/R:R, avanzados y notificaciones por marco; 422 con errores por campo, 403 fuera de `localhost`/`127.0.0.1`, 415 sin JSON), `POST /api/ajustes/copiar-marco`, `POST /api/ajustes/restablecer` (conservando siempre `ntfy_tema`; la foto del motor recibe los Ajustes Avanzados efectivos y su `estado_ui`), `PUT /api/ajustes/ntfy-tema` (✏️ topic de ntfy solo escritura, nunca se devuelve), `PUT /api/ajustes/marco` (⏱️ Marco Temporal Global: lo guarda y carga al primer nivel los ajustes propios de ese marco), `GET /api/ajustes/macro`, `GET /api/ajustes/avanzados/{marco}`, `GET /api/ajustes/notificaciones/{marco}`, `GET/POST/PATCH/DELETE /api/ajustes/alertas` (+ `/reactivar`) y `POST /api/ajustes/validar-tickers`.
  - `replay.py`: `GET/PUT /api/replay/estado` (⏪ Modo Replay, navegación por fecha/hora NY y backtesting ficticio con recorte sin fuga futura compartido por Radar, Portafolio, Volumen, Gráfico y Posiciones), `POST /api/replay/retro/iniciar`, `POST /api/replay/retro/cancelar` y `POST /api/replay/retro/descartar-resultado` (📼 Grabación retrospectiva en segundo plano o delegada al motor).
  - `senales.py`: `GET /api/senales` (historial con seguimiento actual, sin persistir), `GET /api/senales/{id}/detalle`, `PATCH /api/senales/{id}` (Operada/Nota), `POST /api/senales/csv`, `POST /api/senales/eliminar`, `POST /api/senales/vaciar` (pausa grabación), `GET /api/senales/calibracion` (Probabilidad Calibrada PAVA + Wilson 95%, muestra por ajustes y 1R grabados) y `PUT /api/senales/calibracion/config-1r`.
  - `radar.py`: `GET /api/radar/{marco}` (KPIs, Favoritos, Cuadro Detallado, resumen fijo del activo de 4️⃣ Gráfico que no depende de 👁️ Vistas, matrices de mapas de calor de estrategias e indicadores, caché de tickers y datos para registro rápido) y `GET/PUT /api/cache-tickers` (memoria caché compartida en `.ticker_cache.json`).
  - `ws.py`: `WebSocket /ws/eventos` (empuja notificaciones nuevas, cambios en `datos_vivo.json` y cambios de salud del motor).

### `web/` (frontend React + TypeScript + Vite + Mantine oscuro + lightweight-charts)
- `web/vite.config.ts`: servidor de desarrollo en `127.0.0.1:5173` con proxy `/api` → `http://127.0.0.1:8600` y `/ws` → `ws://127.0.0.1:8600`.
- `web/src/api/`: tipos TypeScript (`tipos.ts`), cliente `fetch` tipado (`cliente.ts`) y hook WebSocket (`useEventosWs.ts`).
- `web/src/cache/`: memoria caché compartida de tickers (`TickerCache.tsx`: `TickerCacheProvider`, `BarraGuardarCache` con `Visibles`/`Primeros N`, `BotonCargarCache` `📋`, y `useTickerCache.ts`: `useTickerCache`, `usePrecargarCache`) con prueba Vitest (`TickerCache.test.tsx`).
- `web/src/marco/`: ⏱️ Marco Temporal Global en la cabecera (`MarcoGlobal.tsx`: `MarcoGlobalProvider`, `SelectorMarcoGlobal`; `useMarcoGlobal.ts`), que siguen Radar, Volumen, Gráfico y Calibración, como el selector de ⚙️ Configuración en Streamlit.
- `web/src/EncabezadoGlobal.tsx` y `web/src/BarraReplay.tsx`: barra de estado global (motor, última descarga, `🔄 Actualizar Datos Ahora`), banners transversales (límite de pérdida diaria, alertas de posiciones abiertas, riesgo simultáneo) y barra interactiva de ⏪ Modo Replay (selector de marco, fecha/hora NY, `⏮️`/`⏭️`/salto y `⏹️ Salir a vivo`).
- `web/src/tablas/`: menú de filtros multicolumna y ordenamiento multinivel (`motorFiltros.ts`, `MenuTabla.tsx`, `useEstadoMenuTabla.ts`) sincronizado con `user_config.csv` (`tc_*`) e integrado en Cuadro Detallado, Portafolio, Volumen/Diagnóstico, Pre-Market, Señales y Posiciones Abiertas, con prueba Vitest (`MenuTabla.test.tsx`).
- `web/src/radar/`: pantalla **1️⃣ Radar y Decisión** (`formato.ts`, `AyudaMarkdown.tsx`, `TablaRadar.tsx`, `MapasCalor.tsx`, `PosicionRapida.tsx`, `RadarDecision.tsx`) con 🌅 Escáner Pre-Market (primera tabla, con columna `En_Radar` y envío de gappers al Radar), Favoritos editables, caché de tickers (`📋`), `MenuTabla`, registro rápido de posición y mapas de calor con filtros/orden sincronizados y paginación persistente, y pruebas Vitest (`formato.test.ts`, `RadarDecision.test.tsx`).
- `web/src/portafolio/`: pantalla **2️⃣ Portafolio** (`formato.ts`, `Portafolio.tsx`) con `MenuTabla` y pruebas Vitest (`formato.test.ts`, `Portafolio.test.tsx`).
- `web/src/volumen/`: pantalla **3️⃣ Volumen e Indicadores** (`formato.ts`, `SeccionPreMarket.tsx`, `VolumenIndicadores.tsx`) con `MenuTabla` y prueba Vitest (`VolumenIndicadores.test.tsx`).
- `web/src/grafico/`: pantalla **4️⃣ Gráfico y Estructura** con `lightweight-charts` (`formato.ts`, `GraficoVelas.tsx`, `GraficoEstructura.tsx`) incluyendo ventana Desde/Hasta sesión y hora, botones rápidos 1-clic (≤12 activos), lista personalizada persistida en `.ticker_cache.json`, Votos por vela, Confluencia (EMA), Espacio/1R ($) y avisos cerrables de quiebre/divergencia/desaceleración/HTF, con pruebas Vitest (`formato.test.ts`, `GraficoEstructura.test.tsx`).
- `web/src/senales/`: pantalla **5️⃣ Señales y Calibración** (`formato.ts`, `PanelCalibracion.tsx`, `SenalesCalibracion.tsx`) con KPIs, `MenuTabla`, Operada/Nota editables, borrado de seleccionadas y vaciado confirmado, CSV, Resumen por Setup, detalle de configuración y 🎯 Probabilidad Calibrada (curva SVG, selector de ajustes avanzados de muestra, configuración 1R colapsable, guía rápida y tabla de bins), con prueba Vitest (`SenalesCalibracion.test.tsx`).
- `web/src/posiciones/`: pantalla **6️⃣ Posiciones y Diario** (`formato.ts`, `PosicionesDiario.tsx`, `EditorCondicionesCierre.tsx`, `GestionPosicionAbierta.tsx`, `RegistrarPosicion.tsx`, `DiarioEdicion.tsx`) con `MenuTabla`, alertas con cierre/ignorar, KPIs, posiciones abiertas seleccionables con borrado confirmado, cierre masivo Flat EOD, gestión completa, registro real/ficticio y Diario.
- `web/src/ajustes/`: barra lateral **⚙️ Ajustes** (cajón izquierdo) con ⚙️ Configuración (incl. autoguardado, copiar entre marcos y restablecer por defecto), 📡 Activos en Radar (`🔤 A–Z`, `↩️ Deshacer`, `🧹 Quitar sin datos`), 👁️ Vistas, 💼 Gestión de Riesgo, 🌐 Contexto Macro y Eventos, 🔧 Ajustes Avanzados, 🔔 Notificaciones por marco (con sonidos independientes y aviso de prueba), 🎯 Alertas de precio, 📹 Registro de Señales, ⏪ Modo Replay y Grabación Retrospectiva (`SeccionReplayRetro.tsx`) y 🧩 Presets (Chunckies con vista previa, solapamiento, editar y deshacer) (`campos.ts`, `BarraAjustes.tsx`, `SeccionVistas.tsx`, `SeccionMacro.tsx`, `SeccionAvanzados.tsx`, `SeccionNotificaciones.tsx`, `SeccionAlertas.tsx`, `SeccionGrabacion.tsx`, `SeccionReplayRetro.tsx`, `SeccionPresets.tsx`) y pruebas Vitest (`campos.test.ts`, `BarraAjustes.test.tsx`).
- `web/src/notificaciones/`: **pestaña vertical fija en el borde derecho** que despliega el sidebar de historial de notificaciones + **avisos flotantes (toasts) y tonos Web Audio** (`SidebarNotificaciones.tsx`, `PanelNotificaciones.tsx`, `ToastsNotificaciones.tsx`, `sonidos.ts`, `FiltrosNotificaciones.tsx`, `TarjetaNotificacion.tsx`, `CuerpoNotificacion.tsx`, `formato.ts`) y pruebas Vitest (`formato.test.ts`, `PanelNotificaciones.test.tsx`, `SidebarNotificaciones.test.tsx`).

### `ui/` (interfaz Streamlit y adaptadores delgados)
- **Orquestador principal:**
  - `ui/app.py`: controlador principal Streamlit, guarda `sys.path`, recarga automática (`_ORDEN_RECARGA`) y `@st.fragment` en vivo.
  - `ui/app_styles_js.py`, `ui/app_kpis_banners.py`, `ui/app_notificaciones.py`, `ui/app_replay_retro.py`: estilos/JS de pestaña, KPIs superiores, coordinación de notificaciones/motor y grabación Replay/en vivo.
- **Estado y configuración en sesión:**
  - `ui/state_manager.py`: fachada compatible de `IntradayStateManager` sobre `nucleo/config_*` y `ui/state_*`.
  - `ui/state_sync.py` y `ui/state_tickers_condiciones.py`: sincronización con `st.session_state`, editores vivos de condiciones y callbacks del radar.
  - `ui/config_por_marco.py` y `ui/cambios_pendientes.py`: puente de sesión por marco temporal y aviso de cambios sin guardar / «Descartar cambios».
  - `ui/presets_manager.py` (fachada de `nucleo/presets_manager.py`) y `ui/sidebar_presets.py`.
- **Notificaciones en interfaz:**
  - `ui/notifications_ntfy.py`: adaptador delgado `NtfyNotifier` sobre `nucleo/notificador_ntfy.py` conectado a `st.session_state` y `BrowserNotifier`.
  - `ui/alcances_avisos.py`, `ui/movimientos_fuertes.py`, `ui/historial_notificaciones.py`: fachadas compatibles que re-exportan desde `nucleo/`.
  - `ui/panel_notificaciones.py` y `ui/browser_notifications.py`: drawer lateral de historial y notificaciones nativas/toasts/Web Audio del navegador.
- **Pestaña Posiciones (dividida por sub-vista):**
  - `ui/tab_posiciones_view.py`: fachada compatible `TabPosicionesView` que orquesta las sub-vistas.
  - `ui/posiciones_widgets.py`, `ui/posiciones_abiertas_view.py`, `ui/posiciones_gestion_view.py`, `ui/posiciones_alta_view.py`, `ui/posiciones_diario_view.py`.
- **Otras pestañas, barra lateral y servicios UI:**
  - `ui/market_service.py`, `ui/ticker_cache.py`, `ui/retro_background.py`, `ui/replay_prefetch.py`, `ui/tareas_fondo.py`.
  - `ui/sidebar_view.py`, `ui/sidebar_general.py`, `ui/sidebar_riesgo_macro.py`, `ui/sidebar_alertas_ntfy.py`, `ui/sidebar_helpers.py`.
  - `ui/tab_decision_view.py`, `ui/tab_portafolio_view.py`, `ui/portafolio_sectores.py`, `ui/tab_escaner_velas_view.py`, `ui/tab_historial_view.py`, `ui/charts_view.py`, `ui/table_controls.py`, `ui/autoajuste_tablas.py`.

### `tests/` (155 pruebas en 16 archivos `unittest.TestCase`)
- Pruebas originales (95): `test_desaceleracion.py` (19), `test_grabar_direccion.py` (5), `test_multiplicador_estructura.py` (10), `test_nuevas_features.py` (11), `test_posiciones.py` (33), `test_presets_y_reset.py` (6), `test_retro_horario_cache.py` (4), `test_sync_scheduler.py` (7).
- Pruebas de `nucleo/` (50): `test_nucleo_config.py` (11), `test_nucleo_ntfy_senales.py` (10), `test_nucleo_ntfy_eventos.py` (8), `test_nucleo_historial.py` (6), `test_nucleo_motor_horario.py` (7), `test_nucleo_presets_posiciones.py` (8).
- Pruebas de `api/`: `test_api_lectura.py`, `test_api_ws.py`, `test_api_radar.py` (6), `test_api_ajustes.py` (8), `test_api_portafolio.py` (6), `test_api_grafico.py` (3), `test_api_volumen.py` (3), `test_api_senales.py` (5), `test_api_posiciones_vista.py` (4), `test_api_posiciones_escritura.py` (7), `test_api_ajustes_avanzados.py` (4), `test_api_ajustes_macro.py` (4), `test_api_paridad_streamlit.py` (7).

---

## 2. Cómo arrancar la aplicación

### Modo normal (motor + React + API FastAPI)
- **macOS / Linux:** `./iniciar.sh` (o doble clic en `iniciar.command` en macOS).
- **Windows:** `iniciar.bat`.
- Abre **React + FastAPI** en `http://127.0.0.1:8600` (compilando `web/dist` automáticamente si falta y existe `npm`, y sin levantar Streamlit).
- Flags opcionales: `--sin-motor` (sin motor en segundo plano), `--sin-navegador` (no abre el navegador automáticamente).
- *(La interfaz Streamlit anterior sigue disponible manualmente con `.venv/bin/python -m streamlit run ui/app.py` si la necesitas.)*

### Arranque manual para pruebas / desarrollo
- **Interfaz en puerto alternativo** (NUNCA usar el puerto `8510`, pertenece a otro proyecto):
  ```bash
  .venv/bin/python -m streamlit run ui/app.py --server.port 8534 --server.headless true
  ```
  En Windows:
  ```bat
  .venv\Scripts\python -m streamlit run ui\app.py --server.port 8534 --server.headless true
  ```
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

Los 8 archivos de `tests/` usan `unittest.TestCase` (sin necesidad de instalar `pytest` en `.venv`):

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
- **Recarga en caliente:** cualquier módulo nuevo añadido en `nucleo/` o `ui/` debe registrarse en orden de dependencias dentro de `_ORDEN_RECARGA` en `ui/app.py`.

---

## 5. Comportamientos críticos que deben permanecer intactos

- **Ajustes por marco temporal (`5m`, `15m`, `1h`, `4h`, `1D`, `1W`):** cada marco conserva sus propios ajustes de evaluación, stop y notificaciones; guardar con datos incompletos no debe vaciar ni sobreescribir otros marcos; aviso de «Cambios sin guardar» y botón «Descartar cambios».
- **Motor (`motor.py` + `nucleo/`):** evalúa y avisa únicamente dentro del horario elegido (regular `09:30–16:05 NY` o extendido `04:00–20:05 NY`, lunes a viernes) y reevalúa ~3 s después de cambiar cualquier ajuste de evaluación o notificaciones (`firma_eval` + `firma_notificaciones`).
- **Notificaciones:** sin duplicados, regla de los 20 minutos al volver a un marco, resumen de señales vigentes (al abrir, al cambiar ajustes o alcance, con los grupos `"Terminadas en esta vela"`, `"Ya no vigentes con estos ajustes"` y `"Siguen vigentes, pero ya no se avisan"`), resumen pendiente que sobrevive a recargas, modo silencioso fuera de horario, vela y `"desde…"` en cada aviso, copia móvil recortada al límite de ntfy (`3500` bytes) y copia web/SQLite completa.
- **Historial en SQLite (`.notificaciones.db`):** filtros por marco, tipo, activo y fecha NY; notificaciones largas colapsables (>8 líneas → 6 visibles + `"Ver N más"`).
- **Movimientos fuertes, desaceleración, posible divergencia y posiciones:** mismas condiciones, encabezados y avisos.
