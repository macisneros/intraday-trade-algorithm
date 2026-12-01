# 📈 Day Trading MTF Command Center

Sistema algorítmico de análisis técnico multi-timeframe (**5m, 15m y 1h**) para **Day Trading** en acciones líquidas e índices de EE. UU. Combina descarga de velas en tiempo real desde `yfinance`, escáner de actividad institucional en apertura (RVOL / ORB), un motor de confluencia ortogonal ponderada (`[-8.00, +8.00]`), gestión de riesgo dinámica basada en ATR y un dashboard interactivo en **Streamlit** con persistencia de configuración.

---

## 🏗️ Arquitectura del Proyecto

```text
day-trading-algoritm/
├── main.py                 # Punto de entrada CLI (consola) y lanzador de UI (--ui)
├── config.py               # Parámetros por defecto (watchlist, riesgo, umbral, ruta CSV)
├── market_data.py          # Descarga 5m desde yfinance, resample a 15m/1h e indicadores base
├── scanner.py              # Ranking de actividad institucional en apertura (RVOL y ORB)
├── intraday_advisor.py     # Motor de confluencia (8 estrategias + 8 indicadores + flujo) y sizing ATR
├── user_config.csv         # Archivo autogenerado de persistencia de configuración del usuario
├── Dockerfile              # Imagen Python 3.12-slim expuesta en el puerto 8502
├── docker-compose.yml      # Orquestación con volumen persistente para user_config.csv
└── ui/
    ├── app.py              # Controlador principal del dashboard Streamlit (auto-refresh cada 5 min)
    ├── sidebar_view.py     # Barra lateral interactiva (pills de tickers, riesgo, guardado CSV)
    ├── state_manager.py    # Gestión de st.session_state y lectura/escritura de user_config.csv
    └── charts_view.py      # Matrices de calor y gráficos de velas multi-panel con Plotly
```

---

## 🧠 Metodología y Lógica del Modelo

### 1. Datos Multi-Timeframe (`market_data.py`)
* Descarga velas intradía de **5 minutos** (`09:30` – `15:59` hora de Nueva York `America/New_York`) e incluye automáticamente `SPY` como benchmark de mercado.
* Construye por remuestreo (*resample* alineado a la apertura `09:30 NY`) los marcos temporales de **15 minutos (`15m`)** y **1 hora (`1h`)**.
* Calcula **VWAP intradía** (reiniciado por sesión), **EMA 9 / EMA 21**, **ATR (14)**, **RSI (14)** de Wilder, **ADX (14)**, **CMF (20)**, **Bollinger Bands %B**, **TTM Squeeze Momentum**, **RVOL** y **SuperTrend (10, 3.0)**.

### 2. Escáner de Apertura (`scanner.py`)
* Evalúa el rango de apertura (**Opening Range: `09:30` – `09:44 NY`**) y calcula el volumen relativo en apertura (`RVOL_Apertura`), volumen relativo actual (`RVOL_Actual`), amplitud porcentual (`Rango_ORB_%`) y un `Score_Actividad = RVOL_Apertura * (1 + Rango_ORB_%)` para ordenar los activos con mayor participación institucional.

### 3. Sistema de Puntuación y Veredicto (`intraday_advisor.py`)
Cada activo recibe una puntuación ponderada estrictamente acotada al rango **`[-8.00, +8.00]`**:

$$\text{Score\_Total} = \text{clip}\Big(0.50 \cdot \text{Est\_Neto} + 0.30 \cdot \text{Ind\_Neto} + 0.20 \cdot (\text{Flujo\_Continuo} \times 8.0),\ -8.00,\ +8.00\Big)$$

* **8 Estrategias Ortogonales (`Est_Neto`, peso 50%):**
  1. `E1_ORB`: Ruptura confirmada del máximo/mínimo del Opening Range (`09:30 - 09:44 NY`).
  2. `E2_VWAP`: Aceptación direccional sobre/bajo VWAP alineada con `EMA_9` y `EMA_21`.
  3. `E3_ST`: Continuación de tendencia en `SuperTrend` respaldada por `EMA_9 > EMA_21`.
  4. `E4_SQZ`: Ruptura de compresión de volatilidad (`BB_Width`) con confirmación de impulso `RSI`.
  5. `E5_ADX`: Aceleración de fuerza direccional (`ADX > 20` y creciente).
  6. `E6_CMF`: Acumulación/distribución institucional (`CMF > ±0.06`) con ruptura de cierre previo.
  7. `E7_VOL`: Expansión de volumen intradía (`RVOL_Vela >= 1.25x`) con vela direccional.
  8. `E8_RS`: Fuerza o debilidad relativa sostenida (`Alpha_%` frente a `SPY` > `±0.25%`).
* **8 Indicadores Técnicos (`Ind_Neto`, peso 30%):** `I1_VWAP`, `I2_EMA`, `I3_ST`, `I4_ADX`, `I5_CMF`, `I6_RSI`, `I7_BB` e `I8_ALP`.
* **Flujo Institucional (`Flujo_Continuo`, peso 20%):** Combinación suavizada de `CMF` (60%) y `Alpha_%` frente a `SPY` (40%).
* **Regla de Decisión (3 Estados):**
  * `Score_Total >= Umbral` (por defecto `5.60`) → **`COMPRA`**
  * `Score_Total <= -Umbral` → **`VENTA`**
  * En caso contrario → **`ESPERAR / NEUTRAL`**

### 4. Gestión de Riesgo y Sizing ATR
Cuando se emite una señal accionable (`COMPRA` o `VENTA`), calcula automáticamente el tamaño de posición:
* **Distancia de Stop Loss:** $\max(\text{ATR}_{14} \times 1.5,\ \text{Precio} \times 0.002)$
* **Cantidad de Acciones:** $\lfloor (\text{Capital} \times \text{Riesgo\_\%}) / \text{Stop\_Dist} \rfloor$
* **Take Profit:** Calculado según el multiplicador `Ratio Beneficio / Riesgo` (por defecto `2.0R`).

---

## 🚀 Cómo Ejecutar el Proyecto

### Requisitos Previos
* **Python 3.12+** (o Docker / Docker Compose)
* Dependencias principales: `streamlit`, `yfinance`, `pandas`, `numpy`, `plotly`.

### Opción 1: Ejecución Local (Entorno Virtual)

1. **Crear y activar el entorno virtual:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate  # En Windows: .venv\Scripts\activate
   ```

2. **Instalar dependencias:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Ejecutar el Dashboard Web Interactivo (puerto por defecto `8501`):**
   ```bash
   python main.py --ui
   ```
   *(O directamente con Streamlit en un puerto específico: `streamlit run ui/app.py --server.port=8502`)*

4. **Ejecutar solo en Modo Consola (Tablas ASCII en terminal):**
   ```bash
   python main.py
   ```

---

### Opción 2: Ejecución con Docker (Puerto `8502`)

El proyecto incluye soporte para **Python 3.12-slim** y persistencia automática de `user_config.csv`:

1. **Asegurar el archivo de persistencia inicial y levantar el contenedor:**
   ```bash
   touch user_config.csv
   docker compose up -d --build
   ```

2. **Acceder a la interfaz web:**
   Abre tu navegador en **`http://localhost:8502`**.

3. **Ver logs o detener el contenedor:**
   ```bash
   docker logs -f day-trading-advisor
   docker compose down
   ```

---

## ⚙️ Uso de la Interfaz y Persistencia

* **Watchlist Dinámica:** Escribe uno o varios tickers separados por coma en la barra lateral (ej. `COIN, PLTR, SMCI`) y presiona **Enter** para agregarlos activos al radar. Haz clic sobre cualquier etiqueta roja para eliminarla.
* **Guardar Configuración:** Pulsa **💾 Guardar Configuración** en la barra lateral para almacenar tu watchlist, marco temporal, capital, riesgo %, ratio R:R, umbral de señal e historial en `user_config.csv`. Si el archivo no existe al iniciar, se cargan los valores por defecto de `config.py`.
* **Auto-refresco:** Con el interruptor activado, la interfaz actualiza velas y señales automáticamente cada **5 minutos** (`300s`).