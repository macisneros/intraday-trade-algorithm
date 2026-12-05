# 📈 Day Trading MTF Command Center

Aplicación de análisis intradía multi-timeframe (**`5m`**, **`15m`** y **`1h`**) desarrollada en **Python 3.12+** y **Streamlit** para **Day Trading** en acciones líquidas e índices de EE. UU. Combina descarga de velas en tiempo real desde `yfinance`, escáner de volumen relativo y apertura (**RVOL / ORB**), evaluación ortogonal de estrategias e indicadores, lectura de flujo institucional (`CMF` y `Alpha_%`), gestión de riesgo basada en `ATR`, control de contexto macroeconómico y eventos en vivo, y persistencia de configuración en `user_config.csv`.

---

## 🏗️ Arquitectura del Proyecto

```text
day-trading-algoritm/
├── main.py                 # Punto de entrada por consola (CLI) y lanzamiento de la UI (--ui)
├── config.py               # Valores por defecto (watchlist, capital, riesgo, umbral, pesos, filtros, macro)
├── market_data.py          # Descarga 5m desde yfinance, sesión regular/extendida, resample 15m/1h e indicadores
├── scanner.py              # Ranking de actividad intradía, RVOL de apertura/actual y amplitud ORB
├── intraday_advisor.py     # Motor de decisión, estrategias/indicadores, flujo, multiplicadores MTF/Macro y sizing ATR
├── user_config.csv         # Persistencia local de parámetros de la interfaz y tabla de eventos macro
├── Dockerfile              # Imagen basada en Python 3.12-slim expuesta en el puerto 8502
├── docker-compose.yml      # Orquestación con volumen persistente para user_config.csv
└── ui/
    ├── app.py              # Controlador Streamlit, caché de datos, fragmento en vivo y pestañas principales
    ├── sidebar_view.py     # Barra lateral interactiva, ajustes avanzados, contexto macro y guardado CSV
    ├── state_manager.py    # Gestión de st.session_state, alta/borrado de tickers y lectura/escritura CSV
    └── charts_view.py      # Matrices de calor de consenso/indicadores y gráficos de velas con Plotly
```

---

## 🧠 Metodología y Lógica del Modelo

### 1. Datos Multi-Timeframe (`market_data.py` — `YFinanceMultiTimeframeHandler`)
* Descarga velas intradía de **5 minutos (`5m`)** desde `yfinance` con opción de **sesión regular (`09:30–15:59 NY`)** o **horario extendido (`04:00–20:00 NY`)**, incluyendo `SPY` como referencia de mercado.
* Remuestrea automáticamente las velas a **`15m`** y **`1h`** en zona horaria `America/New_York` (con desplazamiento alineado a la apertura de las `09:30 NY` cuando aplica).
* Calcula indicadores técnicos clave en cada marco temporal: **`VWAP`**, **`EMA_9`**, **`EMA_21`**, **`ATR_14`**, **`RSI_14`**, **`BB_PctB`**, **`Squeeze_On`**, **`Squeeze_Mom`**, **`ADX_14`**, **`CMF_20`**, **`RVOL`** y **`SuperTrend`**.

### 2. Escáner de Actividad Intradía (`scanner.py` — `IntradayScanner`)
* Calcula la variación porcentual de la sesión (`Var_Dia_%`), el volumen relativo promedio de apertura (`09:30–09:44 NY`, `RVOL_Apertura`), el `RVOL` actual (`RVOL_Actual`), la amplitud porcentual del Opening Range (`Rango_ORB_%`) y el `Score_Actividad` para ordenar los activos según su dinamismo intradía.

### 3. Motor de Decisión (`intraday_advisor.py` — `MultiTimeframeIntradayAdvisor`)
* **Estrategias e indicadores ortogonales:** Evalúa las estrategias intradía (`E1_ORB`, `E2_VWAP`, `E3_ST`, `E4_SQZ`, `E5_VOL`, etc., agrupadas en `Est_Neto`) junto con los indicadores (`I1_EMA`, `I2_ADX`, `I3_RSI`, `I4_BB`, etc., agrupados en `Ind_Neto`), admitiendo filtros de combustible configurables (`RVOL` mínimo para señal y ruptura, y `Rango_ORB_%` mínimo).
* **Flujo institucional (`Flujo_Inst`):** Combina **`CMF_Val`** y **`Alpha_%`** (rendimiento intradía del activo frente a `SPY`).
* **Puntuación y multiplicadores:** Calcula `Score_Base` en la escala **`[-10.0, +10.0]`** (por defecto con pesos `0.50` estrategias, `0.30` indicadores y `0.20` flujo, o normalización personalizada), aplica **`Mult_MTF`** (`0.65x` a `1.20x` cuando `exigir_alineacion_mtf` está activo) y aplica **`Mult_Macro`**, recortando **`Score_Total`** al rango **`[-10.0, +10.0]`**.
* **Regla de veredicto:** Emite **`COMPRA`**, **`VENTA`** o **`ESPERAR`** (incluyendo estados como **`ESPERAR (EVENTO MACRO)`**, **`ESPERAR (SIN RVOL/ORB)`** o **`ESPERAR (CONTRA MTF)`** cuando corresponda).

### 4. Gestión de Riesgo y Sizing por `ATR`
Cuando se emite una señal accionable (`COMPRA` o `VENTA`), calcula automáticamente:
* **Tamaño de posición (`Acciones`):** Basado en `Capital`, `Riesgo Máximo por Trade (%)` y la distancia de riesgo derivada de `ATR_14`.
* **Stop Loss (`SL`) y Take Profit (`TP`):** Calculados con base en la volatilidad `ATR` y el multiplicador **`Ratio Beneficio / Riesgo`**.

---

## 🌐 Guía Completa: Cómo Usar la Sección «Contexto Macro y Eventos»

El bloque **🌐 Contexto Macro y Eventos** en la barra lateral (`ui/sidebar_view.py`) permite adaptar el comportamiento del motor (`intraday_advisor.py`) al entorno general del mercado, a datos macroeconómicos programados o a noticias puntuales sobre todo el radar o sobre tickers específicos.

### Regla fundamental: el sistema NO clasifica si una noticia es «buena» o «mala»
* El módulo **no lee titulares ni asigna automáticamente un signo alcista o bajista** según el tono de una noticia.
* Funciona como un mecanismo de **cautela, moderación (`Mult_Macro`) y/o bloqueo (`ESPERAR (EVENTO MACRO)`)**, dejando que sean el precio, el volumen, los indicadores y el flujo (`CMF` y `Alpha_%`) quienes muestren la dirección real.
* Si ocurre una noticia negativa para una empresa concreta y el mercado general está saludable, conviene **pausar o moderar ese ticker específico** en lugar de penalizar a todo el radar.

### Cómo se calcula `Score_Total` y qué hace cada control
1. Se calcula **`Score_Base`** (`-10.0` a `+10.0`) con estrategias, indicadores y flujo (`CMF` + `Alpha_%`).
2. Se aplica **`Mult_MTF`** (si `Exigir Alineación MTF` está activo).
3. Se calcula **`Mult_Macro`** considerando en orden:
   * Si hay **pausa inmediata por noticia** activa para el ticker, o
   * Si hay una **fila activa en la tabla de eventos** que aplique al ticker (ya sea por `Todo el día` o por caer dentro de la ventana horaria respecto a `Hora_NY` de la última vela), o
   * En su defecto, según **`Modo Macro`** y **`Sesgo Macro`**.
4. Se recorta **`Score_Total`** al rango **`[-10.0, +10.0]`**.
5. Si `Score_Total` supera el umbral y existe una señal candidata de `COMPRA` o `VENTA`, se comprueba si aplica bloqueo macro para emitir **`ESPERAR (EVENTO MACRO)`** con `Acciones = 0`.

* **Escena del Día (`escena_macro`):**
  * **Día normal:** modo `NORMAL`, sesgo `NEUTRAL`, sin bloqueo global; solo aplican las filas marcadas como `Activa` en la tabla.
  * **Mercado alcista (a favor de compras):** modo `RIESGO_ON` y sesgo `ALCISTA` (`1.10x` alineado / `0.85x` opuesto).
  * **Mercado defensivo / cautela:** modo `RIESGO_OFF` y sesgo `BAJISTA` (`0.65x` contra sesgo / `0.80x` neutral).
  * **Pausa por noticia / dato:** modo `EVENTO_PROXIMO` con bloqueo de entradas activo.
  * **Personalizado:** habilita los selectores manuales de **Modo Macro** (`NORMAL`, `EVENTO_PROXIMO`, `RIESGO_ON`, `RIESGO_OFF`) y **Sesgo Macro** (`NEUTRAL`, `ALCISTA`, `BAJISTA`), y permite ajustar el multiplicador en modos compatibles.
* **Pausar entradas ahora mismo (por noticia):** frena señales de inmediato sin crear una fila en la tabla.
  * **Todos los activos:** aplica la pausa a todo el radar.
  * **Tickers específicos:** aplica la pausa solo a los símbolos indicados separados por coma (ej. `NVDA, AMD, SMCI`).
* **Bloquear entradas en ventana de evento (`bloquear_evento_macro`):** convierte señales candidatas a `COMPRA` o `VENTA` en **`ESPERAR (EVENTO MACRO)`** (`Acciones = 0`) cuando hay evento activo o `EVENTO_PROXIMO`.
* **Multiplicador Evento / Restricción (`mult_evento_macro`) y Ventana Crítica Evento (± min) (`ventana_macro_min`):** definen el factor base (`0.25` a `1.20` en la UI) y el margen en minutos (`5` a `60`) antes y después de `Hora NY` para filas sin `Todo el día`.
* **Tabla editable de Eventos Macro (`eventos_macro`):**
  * **Hora NY:** hora de referencia en horario de Nueva York (`HH:MM`, ej. `08:30`).
  * **Evento:** nombre o etiqueta del evento o catalizador.
  * **Impacto (`ALTO`, `MEDIO`, `BAJO`):** escala tanto la ventana en minutos como la intensidad del multiplicador respecto a `mult_evento_macro`:
    * `ALTO`: ventana completa (`ventana_macro_min`) y multiplicador base (`mult_evento_macro`).
    * `MEDIO`: mitad de la ventana (`max(5, ventana_macro_min // 2)`) y ajuste suavizado (`1.0 + (base - 1.0) * 0.5`).
    * `BAJO`: un tercio de la ventana (`max(5, ventana_macro_min // 3)`) y ajuste suave (`1.0 + (base - 1.0) * 0.25`).
  * **Activos:** `TODOS` para todo el radar o tickers separados por coma (ej. `TSLA, AAPL`) para limitar el efecto solo a esos símbolos.
  * **Todo el día (`todo_el_dia`):** si está marcado (junto con `Activa`), el evento permanece vigente durante toda la sesión para los `Activos` indicados sin depender de `Hora NY` ni de `ventana_macro_min`.
  * **Activa (`activo`):** casilla que habilita o deshabilita la fila.
* **Resumen en vivo y botón `↩️ Restablecer Normal`:** muestra cuántas filas están activas, cuántas son `Todo el día` y qué restricción está vigente. El botón **↩️ Restablecer Normal** vuelve a **Día normal** y desactiva la pausa inmediata y el bloqueo de evento en un clic. Recuerda pulsar **💾 Guardar Configuración** para conservar los cambios en `user_config.csv`.

### Ejemplos prácticos de uso

* **Noticia puntual negativa en `NVDA` con mercado favorable:** deja **Escena del Día** en **Día normal**, marca **Pausar entradas ahora mismo (por noticia)**, selecciona **Tickers específicos** y escribe `NVDA`. El resto de tickers sigue operando con normalidad mientras `NVDA` queda pausado/moderado.
* **Catalizador que afecta a `TSLA` toda la jornada:** crea o edita una fila con `Hora NY = 09:30`, `Evento = Catalizador TSLA`, `Impacto = ALTO`, `Activos = TSLA`, `Todo el día = True` y `Activa = True`. Aplicará a `TSLA` durante toda la sesión aunque la última vela esté lejos de `09:30`.
* **Escalado del multiplicador por impacto (con multiplicador base `0.65`):**
  * `ALTO`: `0.65x`
  * `MEDIO`: `0.83x` (`1.0 + (0.65 - 1.0) * 0.5`)
  * `BAJO`: `0.91x` (`1.0 + (0.65 - 1.0) * 0.25`)

### Nota importante sobre la hora evaluada
La ventana horaria se compara contra `Hora_NY` de la **última vela disponible** del activo (no contra la hora del reloj del sistema), por lo que si la última vela está fuera del rango de minutos —por ejemplo en pre-mercado— el multiplicador no se activará salvo que la fila tenga marcada la opción **Todo el día**.

---

## 🖥️ Funcionamiento Detallado de la Interfaz Gráfica (`ui/`)

La interfaz web en **Streamlit** (`IntradayDashboardApp`) está diseñada para operar el análisis intradía en vivo, modificar parámetros sin reiniciar el servidor y mantener la continuidad visual entre actualizaciones.

### 1. Ciclo de Vida, Estado de Sesión y Persistencia (`state_manager.py` — `IntradayStateManager`)
* **Inicialización de `st.session_state`:** Al arrancar la app, lee `user_config.csv` (si existe y contiene datos válidos) o toma los valores por defecto de `config.py` (`cfg_inicial`), preparando las listas de tickers (`opciones_tickers` y `tickers_intradia`), el estado del input de texto y la tabla de eventos macro.
* **Alta rápida de tickers con `Enter` (`procesar_enter_ticker`):** El campo de texto en la barra lateral usa un callback `on_change` que separa entradas por coma o punto y coma, convierte a mayúsculas, limpia espacios, evita duplicados, añade los nuevos símbolos a `opciones_tickers` y `tickers_intradia`, y vacía la caja de texto automáticamente antes de redibujar.
* **Eliminación instantánea al hacer clic en etiquetas (`sincronizar_borrado_etiquetas`):** El selector de etiquetas (`st.pills` en modo múltiple) detecta cuando se desmarca o hace clic en una píldora para eliminarla de `opciones_tickers` y actualizar la lista activa sin requerir botones adicionales ni recargas manuales.
* **Guardado y carga en `user_config.csv`:** Al pulsar **💾 Guardar Configuración**, serializa todos los parámetros actuales de la sesión en `user_config.csv`, restaurándolos en el siguiente inicio.

### 2. Barra Lateral de Control (`sidebar_view.py` — `IntradaySidebarView`)
* **Marco Temporal Global y Sesión:** Permite alternar entre **`5m`**, **`15m`** y **`1h`**, activar o pausar el auto-refresco, elegir entre sesión regular o extendida y seleccionar el período histórico en `yfinance`.
* **Gestión de Watchlist y Riesgo:** Alta/baja de tickers, `Capital ($)`, `Riesgo Máximo por Trade (%)`, `Ratio Beneficio / Riesgo` y `Umbral de Veredicto`.
* **Ajustes Avanzados del Modelo:** Pesos personalizados de estrategias/indicadores/flujo, filtros de combustible (`RVOL` mínimo para señal y ruptura, y `Rango_ORB_%` mínimo) y exigencia de alineación multi-timeframe (`Mult_MTF`).
* **Contexto Macro y Eventos del Día:** Escenas predefinidas o modo personalizado, pausa inmediata por noticia (`Todos los activos` o `Tickers específicos`), bloqueo en ventana de evento, multiplicador, ventana en minutos, tabla editable con soporte de `Todo el día` y botón **↩️ Restablecer Normal**.
* **Acciones rápidas:** **🔄 Actualizar Datos Ahora** y **💾 Guardar Configuración**.

### 3. Caché, Fragmento en Vivo y Encabezado (`ui/app.py` — `IntradayDashboardApp`)
* **Caché con bloque temporal (`@st.cache_data`):** Agrupa las descargas y cálculos multi-timeframe por tupla de tickers, período y bloque de tiempo (`bloque_5m`).
* **Fragmento en vivo (`@st.fragment`):** Refresca los datos y los cuadros sin recargar toda la página ni resetear la pestaña activa o la selección del gráfico.
* **Barra de estado y 4 tarjetas KPI:** Muestra hora en `America/New_York`, última vela del marco activo, estado del auto-refresco y métricas de **Marco Temporal**, **Señales Accionables**, **Líder Actividad (RVOL)** y **Riesgo por Operación**.

### 4. Las Tres Pestañas del Tablero y Gráficos (`ui/app.py` y `charts_view.py`)
1. **Pestaña 1 — Tablero de Decisión:** Mapas de calor lado a lado de **consenso de estrategias** e **indicadores**, seguidos del **Cuadro Detallado de Ejecución y Sizing** formateado a 2 decimales y con resaltado de `Veredicto`.
2. **Pestaña 2 — Escáner RVOL & Diagnóstico:** Ranking de actividad intradía (`IntradayScanner`) y tabla de **Diagnóstico Numérico Puro** (`Hora_NY`, `Precio`, `Volumen`, `VWAP`, `EMA_9`, `EMA_21`, `SuperTrend`, `BB_%B`, `RSI_Val`, `ADX_Val`, `CMF_Val`, `Alpha_%`, `Ind_Neto`).
3. **Pestaña 3 — Gráfico de Velas:** Selector de activo, cálculo automático de `ORB High` y `ORB Low` (`09:30–09:44 NY`) y gráfico multi-panel en Plotly con velas, medias/VWAP/SuperTrend, volumen y `Squeeze Momentum`.

---

## 🚀 Instalación y Ejecución

### Requisitos Previos
* **Python 3.12+** (o Docker / Docker Compose)
* Dependencias principales: `streamlit`, `pandas`, `numpy`, `yfinance`, `plotly`

### Opción 1: Ejecución Local
1. Instala las dependencias en tu entorno:
   ```bash
   pip install streamlit pandas numpy yfinance plotly
   ```
2. Inicia la interfaz web de Streamlit:
   ```bash
   streamlit run app.py
   ```
   *(También puedes ejecutar `python main.py` para salida en consola o `python main.py --ui` para abrir la interfaz web).*

### Opción 2: Ejecución con Docker
1. Crea el archivo de persistencia si aún no existe y levanta el servicio:
   ```bash
   touch user_config.csv
   docker compose up -d --build
   ```
2. Abre la aplicación en tu navegador en **`http://localhost:8502`**.
3. Para ver logs o detener el servicio:
   ```bash
   docker logs -f day-trading-advisor
   docker compose down
   ```

---

## 💾 Persistencia y Configuración

Al pulsar **💾 Guardar Configuración** en la barra lateral, los ajustes actuales —watchlist, marco temporal, auto-refresco, capital, riesgo %, ratio R:R, umbral de veredicto, historial, sesión extendida, pesos, filtros de combustible, alineación MTF, parámetros macro y la tabla de eventos— se guardan en `user_config.csv` y se recargan automáticamente al iniciar la aplicación.