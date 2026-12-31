# 📈 Warren Strategy — Mesa de Análisis Multi-Timeframe (Day Trading & Swing Trading)

Plataforma interactiva de análisis técnico multi-timeframe (**`5m`**, **`15m`**, **`1h`**, **`4h`**, **`1D`** y **`1W`**) desarrollada en **Python 3.12+** con una API local **FastAPI** y una interfaz web **React + TypeScript**. Combina descarga de velas desde `yfinance`, escáner de volumen relativo por franja horaria (**Time-of-Day RVOL**), motor de **confluencia ponderada (`[-10.0, +10.0]`)**, detector de **régimen de mercado**, setups de **Pullback / Squeeze / Ruptura**, **niveles clave institucionales con espacio libre al objetivo**, **gestión de riesgo con 6 métodos de Stop Loss**, control de **contexto macro/noticias** y alertas móviles vía **`ntfy`**.

> **Uso de referencia rápida:** Este documento funciona como manual completo de la plataforma — fórmulas, umbrales, significados de cada columna, veredictos, filtros y comandos de ejecución.

---

## 📑 Índice

1. [Arquitectura del Proyecto](#1-arquitectura-del-proyecto)
2. [Datos Multi-Timeframe e Indicadores Técnicos](#2-datos-multi-timeframe-e-indicadores-técnicos)
3. [Motor de Confluencia (`[-10.0, +10.0]`)](#3-motor-de-confluencia--100-100)
4. [Filtros de Calidad y Compuertas del Veredicto](#4-filtros-de-calidad-y-compuertas-del-veredicto)
5. [Diccionario de Veredictos](#5-diccionario-de-veredictos)
6. [Gestión de Riesgo, Sizing y los 6 Métodos de Stop Loss](#6-gestión-de-riesgo-sizing-y-los-6-métodos-de-stop-loss)
7. [Contexto Macro y Eventos Económicos](#7-contexto-macro-y-eventos-económicos)
8. [Guía de la Interfaz Gráfica (`web/`)](#8-guía-de-la-interfaz-gráfica-web)
9. [Notificaciones `ntfy` y Alertas de Precio](#9-notificaciones-ntfy-y-alertas-de-precio)
10. [Valores por Defecto (`config.py`)](#10-valores-por-defecto-configpy)
11. [Instalación, Ejecución y Persistencia](#11-instalación-ejecución-y-persistencia)

---

## 1. Arquitectura del Proyecto

```text
intraday-trade-algorithm/
├── iniciar.sh                      # Arranque recomendado: motor en segundo plano + interfaz (Ctrl+C detiene ambos)
├── iniciar.bat                     # Lo mismo para Windows (cmd / PowerShell)
├── motor.py                        # Motor en segundo plano: descarga por vela, grabación en vivo, ntfy y cola de trabajos
├── main.py                         # Entrada CLI (análisis en consola, sin navegador)
├── config.py                       # Valores por defecto del sistema (watchlist, riesgo, SL, filtros y macro)
├── market_data.py                  # Descarga 5m/1d/1wk en yfinance, remuestreo 15m/1h/4h e indicadores técnicos
├── scanner.py                      # Escáner de actividad intradía (RVOL de apertura, RVOL actual, ORB y score)
├── intraday_advisor.py             # Motor central de confluencia, filtros de calidad, sizing y veredicto
├── stop_loss_calculator.py         # Calculadora unificada de los 6 métodos de Stop Loss, Acciones, TP y Riesgo_$
├── sl_live_sync.py                 # Parámetros de riesgo/SL desde la configuración guardada y recálculo de filas
├── signal_history.py               # Grabación de señales en SQLite (exporta CSV), barrido retrospectivo y seguimiento
├── sync_scheduler.py               # Bloques de sincronización alineados al cierre de vela y ventana de mercado
├── replay_engine.py                # Motor de Modo Replay (viaje en el tiempo) sin sesgo futuro en los 6 marcos
├── user_config.csv                 # Persistencia local de todos los ajustes del usuario (no versionado)
├── senales_historial.db            # Historial de señales grabadas en SQLite (no versionado)
├── senales_historial.csv           # Copia exportada del historial en cada guardado (no versionado)
├── .motor/                         # Latido del motor, velas/Cuadro publicados, cola de trabajos y motor.log (no versionado)
├── requirements.txt                # Dependencias Python
├── Dockerfile                      # Imagen en 2 etapas: compila web/ (Node) + Python 3.12-slim con motor y API en 8600
├── docker-compose.yml              # Orquestación Docker: user_config.csv + volumen ./datos (historial, motor…)
├── nucleo/                         # Lógica de negocio sin interfaz, compartida por el motor y la API
│   ├── motor_estado.py             # Latido del motor, configuración compartida con la UI y velas/Cuadro publicados
│   ├── ciclo_vivo.py               # Ciclo en vivo: descargar → evaluar → grabar → notificar
│   └── cola_trabajos.py            # Cola de trabajos en SQLite (grabaciones retrospectivas encargadas al motor)
├── advisor/
│   ├── calibracion_probabilidad.py # Calibración de Prob. Éxito (isotónica + Wilson) por +R, método, activo y dirección
│   ├── indicadores_estrategias.py  # Evaluación de 6 estrategias (E1..E6), 4 indicadores (I1..I4), régimen y velas
│   └── contexto_evaluador.py       # Niveles clave, espacio libre al TP, alineación MTF, filtro 1D y eventos macro
├── api/                            # API local FastAPI (127.0.0.1:8600): lectura y escrituras seguras solo desde este equipo
│   ├── main.py                     # Aplicación FastAPI y servicio de la web compilada (web/dist)
│   └── rutas/                      # Radar, Portafolio, Volumen, Gráfico, Señales, Posiciones, Ajustes, Replay, WebSocket…
└── web/                            # Interfaz React + TypeScript + Vite (Mantine oscuro + lightweight-charts)
    └── src/                        # Pantallas 1️⃣–6️⃣, barra de ⚙️ Ajustes, notificaciones y modo básico
```

---

## 2. Datos Multi-Timeframe e Indicadores Técnicos

### Descarga y construcción de marcos (`market_data.py`)
* **Base intradía (`5m`):** se descarga de `yfinance` (siempre incluyendo `SPY` como benchmark de mercado) en periodos `5d`, `10d` (descarga `1mo` y recorta las últimas 10 sesiones hábiles), `1mo` o `60d`.
* **Horario de sesión:**
  * **Sesión regular (por defecto):** `09:30–15:59 America/New_York`.
  * **Horario extendido (Pre/Post):** `04:00–20:00 America/New_York`.
* **Remuestreo automático:**
  * `15m` y `1h`: remuestreados desde `5m` alineados a la apertura de las `09:30 NY` (`offset="30min"`).
  * `4h`: remuestreado desde `1h` alineado a la apertura regular (`offset="9h30min"`, generando bloques `09:30` y `13:30 NY`).
  * `1D` (`2y`) y `1W` (`5y`, o remuestreado `W-FRI` desde `1D` si falta): fechas localizadas directamente en `America/New_York` para mantener su calendario exacto.
* **Estilos de marco:**
  * **Day Trading:** `5m`, `15m`, `1h`.
  * **Swing Trading:** `4h`, `1D`, `1W`.

### Catálogo de Indicadores Calculados

| Indicador | Columna(s) | Cómo se calcula | Uso principal |
|---|---|---|---|
| **VWAP y Bandas ±2σ** | `VWAP`, `VWAP_Std`, `VWAP_Upper_2`, `VWAP_Lower_2` | En `5m/15m/1h`: VWAP acumulado reiniciado cada día + desviación estándar ponderada por volumen. En `4h/1D/1W`: VWAP móvil de 20 velas (`Ref Vol (20)`). | Tendencia institucional (`E2_VWAP`, `E3_ST`, `MTF`), Pullbacks (`E6_PB`) y Anti-*chasing*. |
| **Extensión sobre VWAP** | `Ext_ATR`, `Ext_Sigma` | `Ext_ATR = (Close - VWAP) / ATR_14`; `Ext_Sigma = (Close - VWAP) / VWAP_Std`. | Mide qué tan lejos/estirado está el precio del valor justo (filtro anti-*chasing*). |
| **Medias Exponenciales** | `EMA_9`, `EMA_21` | EMAs de 9 y 21 periodos sobre `Close`. | Dirección rápida (`I1_EMA`, `E2_VWAP`, `E6_PB`, filtro `1D` y `MTF`). |
| **ATR (Volatilidad)** | `ATR_14`, `ATR` | True Range suavizado tipo Wilder (`alpha = 1/14`). | Stop Loss (`ATR + Piso mínimo`), cálculo de `Ext_ATR` y bandas Keltner. |
| **RSI (14)** | `RSI_14` (`RSI_Val`) | Wilder RSI de 14 periodos (`100.0` en rachas alcistas sin pérdidas, `50.0` si `gain == loss == 0`). | Momentum en `I3_RSI`. |
| **Bollinger Bands** | `BB_PctB` (`BB_%B`), `BB_Width` | SMA 20 ± 2σ. `%B` ubica el cierre entre banda inferior (`0.0`) y superior (`1.0`). | Posición relativa (`I4_BB`) y expansión de volatilidad (`E4_SQZ`). |
| **TTM Squeeze** | `Squeeze_On`, `Squeeze_Mom` | `Squeeze_On = True` cuando Bollinger entra dentro de Keltner (`EMA20 ± 1.5 × ATR14`). `Squeeze_Mom = Close - promedio(Donchian20_Mid, EMA20)`. | Detección de compresiones y liberaciones explosivas (`E4_SQZ` + panel 3 del gráfico). |
| **ADX + Movimiento Direccional** | `ADX_14` (`ADX_Val`), `Plus_DI`, `Minus_DI` | Wilder ADX, `+DI` y `-DI` de 14 periodos. | Fuerza y dirección real de tendencia en `I2_ADX` (descorrelacionado de `EMA_9/21`). |
| **Chaikin Money Flow** | `CMF_20` (`CMF_Val`) | Flujo de dinero ponderado por volumen en ventana de 20 velas (`[-1, +1]`). | Componente del bloque **Flujo Institucional** (60%). |
| **RVOL (Volumen Relativo)** | `RVOL` (`RVOL_Vela`) | **En `5m/15m/1h` (Time-of-Day RVOL):** compara cada vela contra el promedio de esa **misma franja `HH:MM` en sesiones anteriores** (excluyendo la vela actual). **En `4h/1D/1W`:** media móvil de velas previas (`20` en `4h/1D`, `12` en `1W`). | Escáner de actividad, confirmación de rupturas/pullbacks y filtros de combustible. |
| **SuperTrend** | `SuperTrend`, `SuperTrend_Dir` (`ST_Dir`) | Bandas `HL2 ± 3 × ATR10` con ratcheting estricto (la banda trailing nunca retrocede mientras dura la tendencia). | Estrategia `E3_ST`, Pullbacks `E6_PB` y dirección `MTF`. |
| **Choppiness Index (14)** | `CHOP_14` | `100 × log10(sum(TR, 14) / (Max14 - Min14)) / log10(14)` en `[0, 100]`. Alto (`≥ 61.8`) = lateral/chop; bajo (`≤ 38.2`) = tendencia limpia. | Clasificación de **`Régimen`**. |
| **Efficiency Ratio (10)** | `ER_10` | `|Close - Close[-10]| / sum(|diff(Close)|, 10)` en `[0, 1]`. Mide avance neto frente a ruido. | Clasificación de **`Régimen`**. |

#### Guía rápida para leer el RVOL por franja horaria (a cualquier hora del día)
* **`< 0.8x`:** volumen flojo para esa hora (mayor riesgo de ruptura falsa).
* **`0.9x – 1.2x`:** ritmo normal para esa hora (incluyendo la apertura `09:30–10:00`).
* **`≥ 1.5x`:** interés institucional claramente por encima de lo habitual para esa hora.
* **`≥ 2.0x`:** activo claramente *en juego* (prioridad del día).

---

## 3. Motor de Confluencia (`[-10.0, +10.0]`)

El puntaje final (**`Confluencia`** / `Score_Total`) combina tres bloques independientes, normalizados a la escala `[-10.0, +10.0]`, y luego modulados por entorno (`MTF` y `Macro`).

### Bloque 1 — Las 6 Estrategias (`Est_Neto`, peso por defecto: `50%`)
Cada estrategia vota **`LONG` (`+1`)**, **`NEUTRAL` (`0`)** o **`SHORT` (`-1`)**:

| Código | Estrategia | Regla `LONG (+1)` (simétrica para `SHORT (-1)`) | Adaptación Swing (`4h/1D/1W`) |
|---|---|---|---|
| **`E1_ORB`** | Ruptura de Rango | En intradía: `Close > ORB High` (`09:30–09:44 NY`), con RVOL/ORB mínimos (si activos) y vela limpia (sin rechazo superior dominante). | Ruptura de canal Donchian: `Close > máximo de hasta 20 velas previas`. |
| **`E2_VWAP`** | Tendencia VWAP + EMAs | `Close > VWAP`, vela verde (`Close ≥ Open`) y `EMA_9 ≥ EMA_21`. | Usa `Ref Vol (20)` en lugar de VWAP diario. |
| **`E3_ST`** | SuperTrend + VWAP | `SuperTrend == ALCISTA (+1)` y `Close > VWAP`. | Usa `Ref Vol (20)`. |
| **`E4_SQZ`** | Liberación TTM Squeeze | Compresión reciente (`Squeeze_On` en últimas 5 velas) que se libera (`Squeeze_On == False`) **o** expansión de `BB_Width > prev × 1.05` saliendo de compresión, con `Squeeze_Mom > 0` y acelerando (`Mom > Mom_prev`), más vela limpia y RVOL si activo. | Misma lógica sobre el marco activo. |
| **`E5_VOL`** | Impulso Direccional | `Close > Open`, `Close > Close_prev`, cuerpo mínimo (`≥ 20%` del rango) y vela limpia (más RVOL si activo). | Misma lógica. |
| **`E6_PB`** | Pullback Saludable | Tendencia intacta (`EMA_9 > EMA_21`, `ST_Dir == 1`, `Close > VWAP`), sin sobreextensión (`0 ≤ Ext_ATR ≤ 1.8`), mínimo reciente tocó la zona `VWAP`/`EMA_9`/`EMA_21` tras retroceso, y vela actual verde firme cerrando sobre `max(VWAP, EMA_9)` en el `40%` superior (`pos_cierre ≥ 0.60`, mecha sup. `≤ 35%`). | Misma lógica sobre `Ref Vol (20)` / `EMA_9` / `EMA_21`. |

* **Etiqueta `Setup` (informativa, no bloquea):** indica la jugada predominante en este orden de prioridad: **`PULLBACK`** (`E6_PB`) → **`SQUEEZE`** (`E4_SQZ`) → **`RUPTURA`** (`E1_ORB`) → **`TENDENCIA`** (resto) → **`-`**.
* **Escala del bloque:** `Est_Escala_10 = clip((Est_Neto / 5.0) × 10.0, -10.0, +10.0)`. *(Como `Breakout/Squeeze` y `Pullback` son complementarios, ambos permiten alcanzar `+8.0` a `+10.0`.)*

### Bloque 2 — Los 4 Indicadores (`Ind_Neto`, peso por defecto: `30%`)
Cada indicador vota **`ALCISTA` (`+1`)**, **`NEUTRAL` (`0`)** o **`BAJISTA` (`-1`)**:

| Código | Indicador | Regla `ALCISTA (+1)` | Regla `BAJISTA (-1)` |
|---|---|---|---|
| **`I1_EMA`** | Cruce de EMAs | `EMA_9 > EMA_21` | `EMA_9 < EMA_21` |
| **`I2_ADX`** | Fuerza + Dirección (`+DI/-DI`) | (`ADX ≥ 25` o `ADX ≥ 20` subiendo) y `Plus_DI - Minus_DI ≥ 2.0` | (`ADX ≥ 25` o `ADX ≥ 20` subiendo) y `Minus_DI - Plus_DI ≥ 2.0` |
| **`I3_RSI`** | Momentum RSI | `RSI_14 > 55` | `RSI_14 < 45` |
| **`I4_BB`** | Posición Bollinger | `BB_%B > 0.60` | `BB_%B < 0.40` |

* **Escala del bloque:** `Ind_Escala_10 = clip((Ind_Neto / 4.0) × 10.0, -10.0, +10.0)`.

### Bloque 3 — Flujo Institucional (`Flujo_Inst`, peso por defecto: `20%`)
Combina flujo de volumen propio y fuerza relativa frente al mercado (`SPY`):
* `Comp_CMF = clip(CMF_20 / 0.12, -1.0, +1.0)` (peso **60%**).
* `Comp_Alpha = clip(Alpha_% / 0.60, -1.0, +1.0)` (peso **40%**), donde `Alpha_% = (Retorno_Activo - Retorno_SPY) × 100` (en `SPY` usa su propio retorno).
* `Flujo_Continuo = 0.60 × Comp_CMF + 0.40 × Comp_Alpha`.
* Etiqueta discreta `Flujo_Inst`: `+1` si `≥ 0.25`, `-1` si `≤ -0.25`, `0` en otro caso.

### Fórmula final de `Confluencia` (`Score_Total`)
1. **`Score_Base`** = `clip(w_est × Est_Escala_10 + w_ind × Ind_Escala_10 + w_flujo × (Flujo_Continuo × 10), -10.0, +10.0)`.
   * Si *Ponderación personalizada* está activa, los pesos se normalizan automáticamente para sumar `1.00`.
2. **`Mult_MTF` (`factor_mtf`):** solo se aplica si *Exigir alineación MTF* está activo (`1.00` si está desactivado):
   * `1.20x` todos los marcos elegidos a favor (0 en contra).
   * `1.10x` mayoría parcial a favor y 0 en contra.
   * `0.85x` algún marco en contra (pero no mayoría).
   * `0.65x` mayoría de marcos en contra.
3. **`Mult_Macro`:** factor del contexto macroeconómico o evento activo (rango `0.20x` a `1.25x`).
4. **`Mult_Estructura` (checks seleccionables `Régimen` y `Setup`):**
   * **Ambos activos (`Régimen × Setup`):**
     * `TENDENCIA`: `1.05x` (`PULLBACK` / `SQUEEZE` / `RUPTURA`) · `1.00x` (`TENDENCIA`) · `0.95x` (`-`).
     * `TRANSICIÓN`: `0.95x` (`PULLBACK` / `SQUEEZE`) · `0.92x` (`RUPTURA`) · `0.90x` (`TENDENCIA`) · `0.85x` (`-`).
     * `LATERAL`: `0.95x` (`SQUEEZE` alineado) · `0.75x` (`PULLBACK`) · `0.70x` (`RUPTURA` / `TENDENCIA` / `-`).
   * **Solo `Régimen`:** `TENDENCIA = 1.00x` · `TRANSICIÓN = 0.90x` · `LATERAL = 0.70x` (`0.95x` en `SQUEEZE` alineado).
   * **Solo `Setup`:** `PULLBACK / SQUEEZE / RUPTURA = 1.05x` · `TENDENCIA = 1.00x` · `- = 0.95x`.
5. **`Mult_Entrada` (checks seleccionables `RVOL` y `Extensión + Espacio`, acotado en `[0.65x, 1.08x]`):**
   * **`Mult_RVOL`:** `1.00x` en `[1.00, 1.30]`, rampa hasta `1.08x` en `≥ 2.20x`, descuento suave `< 1.00x` hasta `0.85x` en `RUPTURA`/`SQUEEZE` o `0.92x` en `PULLBACK`/`TENDENCIA` (en `1D`/`1W` no penaliza `< 1.0x` por volumen parcial de vela abierta).
   * **`Mult_Ext`:** `1.00x` hasta el `60%` de `max_ext_vwap_atr` (`1.50 ATR`), rampa lineal `1.00x → 0.85x` hasta el `100%`, piso `0.80x` en sobreextensión.
   * **`Mult_Espacio` (adaptativo según *Gestión de Riesgo*):** con riesgo activo usa `% libre al TP` (`100%+ = 1.00x`, umbral `= 0.88x`, `0% = 0.80x`); sin riesgo activo usa `múltiplos de ATR` (`libre = 1.00x`, umbral `= 0.88x`, `0 ATR = 0.80x`).
6. **`Sesgo`:** variación porcentual combinada `(factor_mtf × Mult_Macro × Mult_Estructura × Mult_Entrada - 1) × 100` antes del recorte.
7. **`Confluencia` (`Score_Total`)** = `clip(Score_Base × factor_mtf × Mult_Macro × Mult_Estructura × Mult_Entrada, -10.0, +10.0)`.

Una señal pasa a ser **candidata** a `COMPRA` si `Confluencia ≥ Umbral` (por defecto `7.0`) o a `VENTA` si `Confluencia ≤ -Umbral` (`-7.0`).

---

## 4. Filtros de Calidad y Compuertas del Veredicto

Estos filtros **no alteran el puntaje de `Confluencia`** (excepto Calidad de Vela que también limpia `E1`/`E4`/`E5`); actúan como compuertas antes de aprobar una orden accionable, en este orden de prioridad:

1. **Bloqueo Macro / Pausa por Noticia:** si hay pausa inmediata activa para el ticker o *Pausar señales cerca de eventos programados* dentro de la ventana de un evento (`ESPERAR (EVENTO MACRO)`).
2. **Filtros de Combustible y Ruptura** *(opcional, desactivado por defecto)*: exige `RVOL ≥ rvol_min_senal` y (en intradía) `Rango_ORB_% ≥ rango_orb_min_pct` (`ESPERAR (SIN RVOL/ORB)`).
3. **Alineación Multi-Timeframe (MTF):**
   * Cada marco vota `LONG` o `SHORT` por **consenso 2 de 3** entre `EMA_9 vs EMA_21`, `Close vs VWAP` *(o `Ref Vol (20)` en `4h/1D/1W`)* y `SuperTrend`, anulando a `NEUTRAL` si ese marco está en chop lateral extremo (`CHOP_14 ≥ 61.8` y `ADX < 18`).
   * Distingue claramente **`0/N NEUTRAL`** (sin tendencia) de **`XL/YS MIXTO`** (conflicto real entre marcos).
   * Soporta modo **`Automático`** (evalúa los marcos superiores al marco activo: `5m → 15m/1h`, `15m → 1h/4h`, `1h → 4h/1D`, `4h → 1D/1W`, `1D → 1W`) o **`Manual`**, ponderando con más peso a los marcos mayores (`5m=1.0` hasta `1W=2.5`).
   * Si la señal era candidata pero no cumple la regla (`100% alineados` o `Mayoría (>50%)` ponderada) o el castigo MTF la baja del umbral, muestra explícitamente **`ESPERAR (CONTRA MTF)`**.
4. **Búsqueda Direccional en `1D`** *(opcional)*:
   * Usa el mismo criterio unificado de dirección clara del MTF sobre el gráfico diario (`1D`).
   * En **`Solo compras`**: bloquea toda `VENTA` y exige `1D` alcista claro para aprobar `COMPRA`; en **`Solo ventas`**, lo inverso; en **`A favor de 1D`**, permite `COMPRA` si el `1D` del activo es alcista, `VENTA` si es bajista y bloquea ambas si está lateral/neutral — marcando siempre **`ESPERAR (FILTRO 1D)`**.
5. **Régimen de Mercado (`TENDENCIA` / `TRANSICIÓN` / `LATERAL`):**
   * **`LATERAL`:** `CHOP_14 ≥ 61.8` o (`CHOP_14 ≥ 55.0`, `ADX < 18` y `ER_10 < 0.25`).
   * **`TENDENCIA`:** (`CHOP_14 ≤ 45.0` y `ADX ≥ 20`) o (`ADX ≥ 25` y `ER_10 ≥ 0.35`).
   * **`TRANSICIÓN`:** cualquier caso intermedio.
   * Si **`Bloquear rupturas en mercado lateral`** está activo y `Régimen == LATERAL`, frena la señal con `ESPERAR (MERCADO LATERAL)` — **salvo** si `E4_SQZ` acaba de liberar un *TTM Squeeze* en la dirección de la señal.
6. **Filtro Anti-*Chasing* (Extensión sobre VWAP):**
   * Si está activo (por defecto `2.50× ATR`), bloquea `COMPRA` si `Ext_ATR > max_ext_vwap_atr` o (`VWAP_Std > 0`, `Ext_Sigma > 2.2` y `Ext_ATR > 1.5`), y simétricamente para `VENTA` (`ESPERAR (EXTENDIDO)`).
7. **Calidad de Vela (Anti-Rechazo):**
   * Bloquea `COMPRA` si la vela actual deja mecha superior `> 55%` del rango o cierra en el `35%` inferior (`Cierre_Vela_% < 35%`); simétrico para `VENTA` (`ESPERAR (RECHAZO VELA)`).
8. **Niveles Clave y Espacio Libre hacia el `TP`:**
   * Niveles detectados automáticamente:
     * **Intradía (`5m/15m/1h`):** `Máx. ayer`, `Mín. ayer`, `Cierre ayer`, más `Máx. Pre` y `Mín. Pre` si hay velas `04:00–09:29 NY`.
     * **Swing (`4h/1D`):** `Máx. semana` y `Mín. semana` (semana anterior).
     * **Swing (`1W`):** `Máx. 12 sem.` y `Mín. 12 sem.`.
   * Mide el obstáculo más cercano **delante** del precio en la dirección del sesgo (si el nivel ya se rompió, queda atrás y no estorba) como porcentaje del recorrido hasta el `TP`:
     * **`Libre` (verde):** sin obstáculos antes del `100%` del `TP`.
     * **`Choca al X% (Nivel)`:** indica exactamente en qué porcentaje del camino al `TP` está la pared (naranja si es menor a tu mínimo configurado; neutro si es mayor pero `< 100%`, útil para toma de parciales o *breakeven*).
   * Si **`Exigir espacio libre a niveles clave`** está activo y el porcentaje libre es menor al slider **`Espacio mínimo libre hacia el TP (%)`** (por defecto **`50%`**), frena la orden con `ESPERAR (CERCA <NIVEL>)`.

---

## 5. Diccionario de Veredictos

| Veredicto | Color | Significado | Qué hacer |
|---|---|---|---|
| **`COMPRA`** | 🟢 Verde | Confluencia `≥ +Umbral` y pasó todos los filtros activos + sizing válido (`Acciones ≥ 1`). | Setup válido al alza; revisar `Acciones`, `SL`, `TP` y `Espacio`. |
| **`VENTA`** | 🔴 Rojo | Confluencia `≤ -Umbral` y pasó todos los filtros activos + sizing válido (`Acciones ≥ 1`). | Setup válido a la baja; revisar `Acciones`, `SL`, `TP` y `Espacio`. |
| **`ESPERAR (EXTENDIDO)`** | 🟠 Ámbar | Señal fuerte, pero el precio ya se alejó demasiado del VWAP. | No perseguir; poner alerta de precio cerca de `VWAP` o `EMA_9` y esperar pullback. |
| **`ESPERAR (MERCADO LATERAL)`** | 🟠 Ámbar | Señal fuerte, pero el activo está en rango lateral (`CHOP` alto) sin *Squeeze* disparado. | Esperar a que salga del rango o dispare `E4_SQZ`. |
| **`ESPERAR (RECHAZO VELA)`** | 🟠 Ámbar | Señal fuerte, pero la vela actual dejó mecha de rechazo dominante o cierre débil. | Esperar la siguiente vela para confirmar si absorbe el rechazo o gira. |
| **`ESPERAR (CERCA MÁX. AYER)`** *(u otro nivel)* | 🟠 Ámbar | Señal fuerte, pero hay una pared clave demasiado cerca antes de alcanzar tu `%` mínimo hacia el `TP`. | Esperar a que rompa ese nivel y pase a `Libre` (puedes fijar una alerta de precio justo más allá del nivel). |
| **`ESPERAR (EVENTO MACRO)`** | ⬛ Gris | Frenado por pausa de noticia o ventana de evento macro. | Esperar a que pase la volatilidad del dato. |
| **`ESPERAR (SIN RVOL/ORB)`** | ⬛ Gris | Volumen relativo o rango ORB insuficientes (cuando el filtro de combustible está activo). | Esperar entrada de volumen real. |
| **`ESPERAR (CONTRA MTF)`** | ⬛ Gris | Los marcos seleccionados en MTF no respaldan la dirección de la señal (o el castigo MTF la dejó bajo el umbral). | Esperar alineación multi-timeframe. |
| **`ESPERAR (FILTRO 1D)`** | ⬛ Gris | Señal bloqueada por **Búsqueda direccional en 1D** (dirección opuesta o `1D` sin tendencia clara). | Esperar confirmación en gráfico diario (`1D`). |
| **`ESPERAR / NEUTRAL`** / **`NEUTRAL`** | ⬛ Gris | Puntaje por debajo del umbral o `Acciones = 0` por capital/riesgo insuficiente. | Sin operación. |

---

## 6. Gestión de Riesgo, Sizing y los 6 Métodos de Stop Loss

Centralizado en [stop_loss_calculator.py](stop_loss_calculator.py) y sincronizado en vivo con [sl_live_sync.py](sl_live_sync.py).

### Fórmulas de ejecución
* **Interruptor `Activar gestión de riesgo`:** activado por defecto. Si se desactiva para hacer solo análisis técnico, se deshabilitan los controles del bloque, se ocultan las columnas de riesgo, el KPI `Riesgo por Operación` muestra `-` (sin aviso simultáneo), ninguna señal se cancela por capital y **`Espacio`** se evalúa en múltiplos de **`ATR`** (`Libre`, `X.X ATR (Nivel)` o `Cerca: X.X ATR (Nivel)`) sin depender de un TP ficticio.
* **Distancia total al SL:** `stop_dist = dist_base + delta_seguridad`.
* **Presupuesto de riesgo:** `riesgo_presupuesto = Capital × (Riesgo_% / 100)`.
* **Tope de exposición por operación:** `tope_inversion = Capital × (Exposicion_Max_% / 100)` (rango `10%–100%`, solo efectivo, por defecto `50%`).
* **Criptos y divisas:** se vigilan y avisan también de noche, en festivos y, las criptos, en fin de semana. Las criptos se compran a trozos; las divisas, en lotes (`1 lote = 100.000`, mínimo `0.01`), con la ganancia en dólares y reteniendo solo el margen según «Apalancamiento en divisas» (`1:30` por defecto). Las divisas no entran en Portafolio.
* **Acciones:** `min(floor(riesgo_presupuesto / stop_dist), floor(tope_inversion / Precio))` — respeta simultáneamente tu riesgo máximo y tu tope de inversión por operación. Con **`Permitir acciones fraccionadas`** activado calcula cantidades decimales (redondeo hacia abajo a 2 decimales si `≥ 1` acción o 4 decimales si `< 1`) para aprovechar el tope al máximo incluso en acciones caras.
* **`Inversión $`:** capital real requerido para esa operación (`Acciones × Precio`).
* **Stop Loss (`SL`) y Take Profit (`TP`):**
  * `COMPRA`: `SL = Precio - stop_dist`, `TP = Precio + stop_dist × R:R`.
  * `VENTA`: `SL = Precio + stop_dist`, `TP = Precio - stop_dist × R:R`.
* **`Riesgo $` (`Riesgo_$`):** es el **riesgo real** de esa posición (`Acciones × |Precio - SL|`), no solo el presupuesto teórico.
* **Resumen inmediato y alertas de riesgo:**
  * En la barra lateral muestra en vivo `Riesgo: $X · Objetivo (R:R): $Y · Tope/op: $Z`, avisa si el riesgo por operación supera `2.0%` y también si `Riesgo (%) ≥ Exposición (%)`.
  * En el KPI **Riesgo por Operación** muestra el riesgo simultáneo total de todas las señales activas (`N activas · $Total (X.XX% cta)`) y despliega un aviso cuando hay `≥ 3` señales activas o el riesgo simultáneo supera `2.0%` de la cuenta.

### Los 6 Métodos de Stop Loss
Todos los métodos admiten **Delta de Seguridad SL** adicional (en `%` del precio o monto fijo `$`), y todos los métodos dinámicos admiten **Piso Mínimo SL** en `%` o `$`:

| Método | Fórmula de distancia base (`dist_base`) | Parámetros |
|---|---|---|
| **`ATR + Piso mínimo`** *(defecto; alias compatible `ATR + Piso %`)* | `max(ATR × mult_atr_sl, piso_abs)` | `Multiplicador ATR` (`0.25–6.00`), `Piso Mínimo SL` (`%` o `$`) |
| **`Porcentaje fijo del precio`** | `Precio × (sl_pct_fijo / 100)` | `Distancia Fija SL (%)` (`0.05–10.00`) |
| **`Estructura reciente`** | `Precio - Low_min(lookback)` en `COMPRA`; `High_max(lookback) - Precio` en `VENTA`, con piso mínimo y fallback a ATR si el nivel quedó invertido | `Lookback` (`5–100` velas), `Piso Mínimo SL` (`%` o `$`) |
| **`Rango ORB`** | `(ORB_High - ORB_Low) × mult_rango_sl` (fallback a rango de últimas 15 velas o ATR) con piso mínimo | `Multiplicador Rango ORB` (`0.25–4.00`), `Piso Mínimo SL` (`%` o `$`) |
| **`Bandas de volatilidad`** | Distancia a banda inferior (`media20 - 2σ`) en `COMPRA` o superior (`media20 + 2σ`) en `VENTA`, con fallback a ATR si el precio ya rompió la banda, más piso mínimo | `Piso Mínimo SL` (`%` o `$`) |
| **`Rango de velas / canal`** | `max(promedio(High - Low en lookback) × mult_rango_sl, piso_abs)` | `Lookback` (`5–100` velas), `Multiplicador de Rango` (`0.25–4.00`), `Piso Mínimo SL` (`%` o `$`) |

---

## 7. Contexto Macro y Eventos Económicos

El bloque **🌐 Contexto Macro y Eventos** modula el puntaje (`Mult_Macro`) y puede bloquear entradas ante catalizadores sin intentar "adivinar" si una noticia es alcista o bajista. Incluye el interruptor **`Activar contexto macro`** (activado por defecto; si se apaga, fija `Mult_Macro = 1.00`, deshabilita el bloque y oculta la columna `Contexto`) y muestra un aviso automático en el tablero cuando hay pausa activa o un evento en curso / a `≤ 30 min`.

### Prioridad de evaluación de `Mult_Macro`
1. **Pausa inmediata por noticia:** si está marcada y aplica al ticker (`Todos los activos` o `Solo activos indicados`), aplica `mult_evento_macro` y bloquea señales candidatas (`ESPERAR (EVENTO MACRO)`).
2. **Tabla editable de Eventos Macro:** evalúa todas las filas con `Activa = True` que apliquen al ticker (`TODOS` o símbolos separados por coma), ya sea por `Todo el día` o por caer dentro de `± ventana` respecto a la hora de referencia. Si coinciden varios eventos, **prioriza siempre el impacto más severo (`ALTO` > `MEDIO` > `BAJO`)**.
   * **`ALTO`:** ventana completa (`ventana_macro_min`), factor `base = mult_evento_macro` (`0.20–1.00`).
   * **`MEDIO`:** `max(5, ventana // 2)`, factor `1.0 + (base - 1.0) × 0.5`.
   * **`BAJO`:** `max(5, ventana // 3)`, factor `1.0 + (base - 1.0) × 0.25`.
   * **Hora de referencia:** última vela NY en `5m`, `15m`, `1h` y `4h`; hora actual del reloj NY en `1D` y `1W`.
3. **Modo y Sesgo Macro** (cuando no hay pausa ni evento en ventana):
   * `NORMAL`: `1.05x` a favor del sesgo / `0.90x` en contra / `1.00x` neutral.
   * `RIESGO_ON`: `1.10x` a favor / `0.85x` en contra / `1.00x` neutral.
   * `RIESGO_OFF`: `0.90x` a favor / `0.65x` en contra / `0.80x` neutral.
   * `EVENTO_PROXIMO`: aplica `mult_evento_macro` (y bloquea si *Pausar señales cerca de eventos programados* está activo).

* **Escenas rápidas:** *Día normal*, *Mercado alcista*, *Mercado defensivo*, *Pausa por noticia / dato* y *Personalizado* (solo en *Personalizado* se despliegan los selectores manuales de *Entorno del día* y *Dirección macro preferida* en español). El botón **`🔄 Restablecer Normal`** devuelve todo a estado normal en un clic.

---

## 8. Guía de la Interfaz Gráfica (`web/`)

### Barra lateral (*Sidebar*)
* **⚙️ Configuración:** selector de marco global (`5m` a `1W`), toggle de auto-refresco cada 5 minutos, toggle de horario extendido (`04:00–20:00 NY`) y selector de historial (`5d`, `10d`, `1mo`, `60d`).
* **📡 Activos en Radar:** expander colapsable (título fijo para no cerrarse al editar), caja + botón `➕` con **validación real contra Yahoo Finance** antes de agregar (rechaza símbolos inválidos o deslistados; los pares valen como los escribas: `btcusd` pasa a `BTC-USD` y `EUR/USD` a `EURUSD=X`), caché incremental por ticker (quitar o re-agregar un símbolo no vuelve a descargar el resto), limpieza en 1 clic (`🧹 Quitar sin datos`), ordenamiento **`🔤 A–Z`**, botón **`↩️ Deshacer`** (incluso tras borrado múltiple) y etiquetas con **`×`** para evitar borrados accidentales.
* **💼 Gestión de Riesgo:** interruptor **`Activar gestión de riesgo`** (requerido para ver las columnas de «💼 Operación»), Capital (`$500`–`$5,000,000`), Riesgo por operación (`0.1%`–`15.0%`, con aviso visual si supera `2%`), Ratio `R:R` (`0.5`–`10.0`), **Exposición Máx. por Operación** (`10%`–`100%`, solo efectivo, con aviso si `Riesgo ≥ Exposición`), resumen inmediato en dólares (`Riesgo · Objetivo · Tope/op`), checkbox **`Permitir acciones fraccionadas`**, selector de método SL, Piso (`%`/`$`) y Delta (`%`/`$`).
* **🌐 Contexto Macro y Eventos:** interruptor **`Activar contexto macro`** (requerido para ver la columna `Contexto`), selector de escena del mercado (despliega entorno y dirección manual solo en *Personalizado*), pausa rápida por noticia con selector de tickers solo si eliges *Solo activos indicados*, tabla dinámica de eventos con **`Activa`** en la primera columna, sliders habilitados solo cuando aplican y aviso automático en el tablero para pausas o eventos en curso / `≤ 30 min`.
* **🔧 Ajustes Avanzados:**
  * Filtro de mapas de calor por activo (*Todos*, *Solo favoritos*, *Activos en específico*) y por **subconjuntos exactos de estados** (`LONG / ALCISTA`, `NEUTRAL`, `SHORT / BAJISTA`).
  * Umbral personalizado de confluencia (`±2.0` a `±10.0`; si está desactivado usa `7.0` internamente).
  * Filtros de combustible (`RVOL` señal, `RVOL` ruptura, `Rango ORB %`).
  * Filtro anti-*chasing* (`Máx. extensión sobre VWAP (× ATR)`).
  * `Bloquear rupturas en mercado lateral` y `Exigir calidad de vela`.
  * `Exigir espacio libre a niveles clave` (`Espacio mínimo libre hacia el TP (%)` con Gestión de Riesgo activa, o `Espacio mínimo libre (× ATR)` cuando está desactivada) y `Solo calcular Espacio cuando hay veredicto` (muestra `-` en filas `ESPERAR / NEUTRAL`).
  * Consenso MTF: modo **`Automático`** (marcos superiores al marco activo) o **`Manual`**, ponderación jerárquica de marcos mayores y regla `100% alineados` vs `Mayoría (>50%)`.
  * Ponderación personalizada de Estrategias / Indicadores / Flujo.
  * Búsqueda direccional en `1D` (`Solo compras` / `Solo ventas` / `A favor de 1D`).
  * Desaceleración de tendencia (`Sensible` / `Balanceada` / `Alta precisión`) y extensión opcional **`Cierre automático de DESACELERANDO`** por nivel de `Confluencia ≤ X` (`0–10`), por `Impulso ≤ Y%` (`0–100%` de impulso restante), o al cumplirse **la primera** de ambas condiciones.
* **🔔 Notificaciones:** alcances, tipo de señal y topic activo visible al final de la sección.
* **🎯 Alertas:** muestra el precio actual del ticker, creación manual (`>=`/`<=`) y **⚡ Alerta rápida a nivel clave** (1 clic sobre `Máx./Mín./Cierre ayer`, `Pre-market`, `Semana`, `VWAP`, `EMA 9` o `EMA 21` con dirección automática).
* **📹 Grabar señales:** dos grabaciones, cada una con sus activos y su dirección.
  * **`🔴 Grabar señales en vivo`** (apagado por defecto para no ensuciar el historial mientras pruebas parámetros).
  * **📼 Del pasado:** graba las señales que habrían salido en un rango de velas (desde, y hasta una fecha o el presente), en uno o varios marcos a la vez. Corre **en segundo plano**, con barra de avance y botón **`⏹️ Cancelar`**; lo ya grabado se conserva. Con el motor activo la procesa el motor y sigue aunque cierres o recargues la ventana. No se duplican señales: una por ticker, día, marco y dirección.
* **`💼 Cuenta`** (selector de la cabecera): varias cuentas en la misma app, cada una con sus posiciones, Diario, capital, portafolios, Radar, ajustes, Chunckies, alertas, señales, notificaciones e historial de la IA. «Principal» son tus datos de siempre; las demás se guardan en `cuentas/`. Al cambiar, la app vuelve a arrancar en unos segundos con los datos de la otra. Todas se siguen vigilando y sus avisos llegan al móvil con el nombre de la cuenta (los del navegador se ven al abrirla). Solo comparten los datos de mercado y la clave y el tope de la IA.
* **`⏪ Replay`** (botón de la cabecera, modo avanzado): permite regresar a cualquier fecha/hora disponible (`5m/15m/1h/4h` hasta `60d`, `1D` hasta `2y`, `1W` hasta `5y`) recortando todos los marcos sin fuga futura (reconstruyendo velas parciales de `15m/1h/4h/1D/1W`), con botones **`⏮️`**, **`⏭️`**, salto rápido (**`+1h` / `+1d` / `+1s` / `+1m`**) y **`⏹️ Salir a vivo`**. Pausa automáticamente `ntfy`, la grabación en vivo y el auto-refresco. En su barra:
  * **`🧪 Operaciones ficticias`:** para practicar entradas y salidas vela a vela.
  * **`📼 Grabar señales al avanzar`:** guarda las de cada vela por la que pasas, con los activos y la dirección de «Del pasado». Si retrocedes **antes del inicio** de la grabación, esas velas no se graban. Al salir se graban en segundo plano las que falten hasta la fecha que pongas o hasta el presente.
* **🧩 Chunckies:** guarda pedazos de configuración eligiendo únicamente las secciones del sidebar que deseas capturar (persistidos en `user_presets.json`), permite **aplicar uno o varios Chunckies a la vez** en orden (cada uno modifica solo sus bloques sin alterar el resto del sidebar), avisa si hay solapamientos e incluye **`↩️ Deshacer último cambio`**.
* **Botones de acción:** **`🔄 Actualizar Datos Ahora`** (limpia caché una sola vez sin invalidar interacciones posteriores), **`💾 Guardar Configuración`** (escribe en `user_config.csv`) y **`↩️ Restablecer por Defecto`** (vuelve toda la barra lateral a los valores iniciales de fábrica sin borrar tus Chunckies guardados, tus posiciones ni el historial, con deshacer en 1 clic).

### Las 6 Pestañas Principales
1. **1️⃣ Tablero de Decisión:**
   * **5 tarjetas KPI superiores:** Marco Temporal, Compras Accionables, Ventas Accionables, Líder Actividad (RVOL) y Riesgo por Operación (con detalle y aviso de riesgo simultáneo cuando hay señales activas).
   * **Mapas de calor lado a lado:** Matriz de Votos de Estrategias (`E1_ORB` a `E6_PB`) y Matriz de Salud de Indicadores (`I1_EMA` a `I4_BB`).
   * **⭐ Favoritos** y **Cuadro Detallado de Ejecución y Sizing**, que se pliegan pulsando su título. **`👁️ Columnas`** (junto a `🎛️ Filtros y orden`) elige cuáles se ven en las dos, por grupo o una a una. Orden de columnas:
     `Ticker | Est_Neto | Ind_Neto | Flujo_Inst | Sesgo | MTF Corto | MTF Largo | Contexto | RVOL | Rango_ORB_% | ATR | Régimen | Setup | Dist. VWAP | Espacio | Impulso | Acciones | Inversión $ | SL | TP | Riesgo $ | Confluencia | Veredicto`.
2. **2️⃣ Portafolio:**
   * Arma un **portafolio diversificado por sectores** con los activos del radar que tienen veredicto: en cada sector entran los de mayor **Confluencia** (máximo de 1 a 5 por sector). Nunca rellena con activos sin veredicto ni abre posiciones.
   * Controles: **Dirección** (*Solo compras*, *Solo ventas* o *Compras y ventas*), **Marco del veredicto** (el global o cualquier otro, evaluado aparte con la misma configuración), **Máx. por sector** e **Incluir índices** (SPY, QQQ…).
   * Menú de orden y filtro como el de las demás tablas (sin la columna Veredicto), guardable en Chunckies.
   * Muestra cantidad, `SL`, `TP` y `Riesgo $` de tu Gestión de Riesgo, el riesgo total y su reparto, y avisa de sectores que concentran más del 40% del riesgo, de poca diversificación o de capital insuficiente.
   * El sector sale de Yahoo (guardado en `.ticker_cache.json`; los ETF conocidos se clasifican a mano). **📡 Tu radar por sectores** muestra qué sectores faltan y permite añadir ejemplos (ETF sectorial y dos acciones grandes) al radar.
3. **3️⃣ Escáner RVOL & Diagnóstico:**
   * **Escáner de Actividad (`scanner.py`):** ordena los activos por `Score_Actividad = RVOL_Apertura × (1 + Rango_ORB_%)`, mostrando `Var_Dia_%`, `RVOL_Apertura`, `RVOL_Actual` y `Rango_ORB_%`.
   * **Escáner Pre-Market:** con **Tickers precargados (caché)** activo, la memoria caché rellena *Tickers adicionales*, **escanea automáticamente** y aplica la regla de tabla `Ticker contiene <caché>` (si ya había una regla `Ticker contiene…`, la reemplaza en vez de duplicarla).
   * **Diagnóstico Numérico Puro:** tabla técnica con `Régimen`, `Espacio`, `Precio`, `Volumen`, `VWAP`, `ATR`, `Dist. VWAP`, `EMA_9`, `EMA_21`, `SuperTrend`, `BB_%B`, `RSI_Val`, `ADX_Val`, `+DI`, `-DI`, `CHOP`, `ER`, `Cierre Vela %`, `CMF_Val`, `Alpha_%` e `Ind_Neto`.
4. **4️⃣ Gráfico de Velas:**
   * Panel 1: Velas, `VWAP` (o `Ref Vol (20)`), bandas **`VWAP +2σ / -2σ`** (intradía), `EMA 9`, `EMA 21`, `SuperTrend (+/-)`, líneas **`ORB High / Low`** (izquierda) y **niveles clave** (`Máx. ayer`, `Mín. ayer`, `Cierre ayer`, `Máx./Mín. Pre` o `Máx./Mín. semana`, derecha).
   * Panel 2: Volumen coloreado por vela.
   * Panel 3: **TTM Squeeze Momentum** + puntos de estado **`Squeeze On/Off`** sobre la línea cero (rojo = comprimido, verde = liberado).
   * El panel inferior se elige en **`Gráfico inferior`**: Volumen, TTM Squeeze, Votos por vela, Confluencia (EMA), **`RVOL`**, **`Fuerza frente al SPY`** (el `Alpha_%` de cada vela), **`Tu operación`** (lo que ganas o pierdes desde que entraste, tu máximo y cuánto has devuelto), **`¿Vale la pena?`** (lo que queda hasta el próximo freno frente a lo que hay hasta tu Stop) o **`ATR (14)`** del marco (el mismo `ATR` del Stop), con cuánto de su ATR diario lleva recorrido la sesión (de 5m a 4h).
5. **5️⃣ Historial de Señales:**
   * Muestra las señales grabadas cuando **`🔴 Grabar señales`** estuvo encendido (sin campos de gestión de capital: `Fecha`, `Hora NY`, `Ticker`, `Marco`, `Veredicto`, `Precio Señal`, `Confluencia`, `Setup`, `Régimen`, `Espacio`, `RVOL`, **`Contexto Macro`** y **`Ajustes Avanzados`**).
   * Guarda además un *snapshot* completo de la configuración avanzada y del contexto macro activo en cada señal (inspeccionable desde **`🔎 Detalle de configuración grabada por señal`** y exportable en el CSV).
   * Evalúa automáticamente contra las velas posteriores el **`Precio Actual`**, **`Var %`** (en dirección de la señal), **`Máx. a favor %`**, **`Máx. en contra %`** y **`Estado`** (`A favor` / `En contra` / `Plano` / `Reciente`).
   * Incluye filtros, edición instantánea de **`Operada`** y **`Nota`**, borrado selectivo o total con confirmación y tabla de **Resumen por Setup**.
   * **Calibración de Prob. Éxito:** curva de calibración con selectores alineados de *Ajustes Avanzados*, *Activo*, **Veredicto** (*Ambos* / *Compra* / *Venta*) y *Configuración de 1R grabada*. El botón discreto **`ℹ️ Cómo leer la gráfica`** explica la curva (punto de equilibrio `1/(1+R)`, expectativa `p·R − (1−p)`, curva plana y tramos con poca muestra). La muestra de velas se calcula en segundo plano.
   * **Prob. Éxito por dirección:** en las tablas, la probabilidad se busca según el signo de la **Confluencia**: `> +1.5` usa la curva de compras, `< −1.5` la de ventas y entre `−1.5` y `+1.5` la de *Ambos*.
6. **6️⃣ Posiciones:**
   * **Seguimiento real de posiciones abiertas** (registrables en 1 clic desde **`1️⃣ Tablero de Decisión`**, desde el radar o de forma manual con fecha/hora NY) persistidas en `user_positions.json` (aisladas de *Chunckies* y *Restablecer por Defecto*).
   * **Barrido completo de velas post-entrada:** evalúa el `High`/`Low` de **todas** las velas posteriores a la entrada (`5m`, con respaldo `1D` para swing) para detectar toques de **`SL`** o **`TP`** incluso si el precio rebotó después, estuviste en **Modo Replay** o cerraste el navegador. Nunca cierra silenciosamente: avisa con hora exacta y extremo alcanzado, permitiendo **confirmar el cierre con precio real del bróker** o **ignorar el toque** (avanzando el cursor de vigilancia solo a velas futuras).
   * **Gestión activa y diario:** métricas de `PnL $/%/R`, riesgo abierto real, MFE/MAE, **Mover SL a Breakeven** en 1 clic (conservando el `R` original), líneas de `Entrada`/`SL`/`TP` en **`4️⃣ Gráfico de Velas`**, alertas `ntfy` dedicadas (`SL`, `TP`, `+1R`, desaceleración), descarga en segundo plano de posiciones fuera del radar y diario de operaciones cerradas con **filtro configurable por fechas** (*Todo*, *Hoy*, *Últimos 2/7/30 días* o *Rango personalizado Desde → Hasta*), **Ganancia Neta (Ganancias − Pérdidas)**, **Win Rate**, **`R` neto/promedio**, **Profit Factor** y **Resumen por Setup**.

---

## 9. Notificaciones `ntfy` y Alertas de Precio

* **Configuración del canal:** lee el topic desde `user_config.csv` (`ntfy_tema`) o desde `.streamlit/secrets.toml` (`NTFY_TOPIC`), y lo muestra al final de **🔔 Notificaciones**. El checkbox **`Activar notificaciones`** enciende o apaga globalmente tanto alertas de señales como alertas de precio.
* **Notificaciones de señales (`🔔 Notificaciones`):**
  * Alcances: *General*, *Solo favoritos* o *Activos específicos* (cajas excluyentes para *Solo COMPRA*, *Solo VENTA* y *Ambas*).
  * Evita duplicados por `(marco, ticker)` guardando estado en `.ntfy_historial.json` (solo notifica al cambiar el veredicto hacia `COMPRA`/`VENTA`).
* **Alertas de precio 1x (`🎯 Alertas`):**
  * Muestra el precio actual del ticker y permite crear alertas manualmente (`>=` / `<=`) o en **1 clic desde niveles clave** (`Máx./Mín./Cierre ayer`, `Pre-market`, `Semana`, `VWAP`, `EMA 9`, `EMA 21`), validando que el precio actual no cumpla ya la condición.
  * Se disparan una sola vez con prioridad alta, pasan de **Activas** a **Disparadas**, permiten edición, pausa temporal y reactivación (`↺`), y persisten en `user_config.csv` y `.ntfy_alertas_precio_historial.json`.

* **Con el motor en segundo plano activo:** las notificaciones `ntfy` de **señales** las envía el motor (aunque cierres el navegador) usando la última configuración guardada por la interfaz y su propio historial anti-duplicados en `.motor/`. La interfaz sigue enviando las alertas de precio, las de posiciones y las notificaciones del navegador. Sin motor, todo lo envía la interfaz como siempre.

> **Seguridad:** no subas `.streamlit/secrets.toml` a repositorios públicos (cualquier persona que conozca tu `NTFY_TOPIC` en `ntfy.sh` puede leer o publicar en ese canal).

### 🤖 Analizar con IA (Claude Opus 5.6)

La pestaña «IA» del borde derecho guarda los análisis de Claude y cómo acabó cada uno. Se piden con «🤖 Analizar con IA» en el Gráfico, en una posición abierta o en el Diario, o con «➕ Analizar una entrada» en esa pestaña; no compra, no vende ni cambia ajustes, y viene apagada.

- **Cada persona gasta de su cuenta:** en ⚙️ Ajustes de ese panel pone su propia clave de la [Consola de Claude](https://platform.claude.com/) (cuenta aparte de claude.ai). Se guarda solo en ese equipo, no se vuelve a mostrar ni se exporta.
- **Comparar varios activos:** «🤖 Analizar con IA», sobre Favoritos y el Cuadro del Radar, deja marcar los que quieras, de uno a todos, y dice qué entrada se sostiene mejor, o que ninguna.
- **Registrar una orden desde una imagen:** en «➕ Registrar Nueva Posición», «📷 Desde una imagen de tu orden» lee la captura de tu bróker con Claude Haiku 5.5 (menos de $0.01) y crea la posición directamente. Lo que falte y las restricciones de siempre (riesgo, límite diario, fuera de mercado, activo ya abierto) se preguntan en un pop-up. La imagen se envía entera, así que recorta tu número de cuenta; la app no la guarda.
- **Gasto:** unos $0.03 por análisis y por comparación, según cuántos marques, unos $0.05 con 5 y $0.20 con 60, con un tope al mes ($5 por defecto) que se cuenta por cada clave.
- **Qué se envía:** señales, niveles, velas, eventos, cómo van el mercado (SPY, QQQ, VIX) y su sector, los titulares de Yahoo de las últimas 24 horas, qué otras posiciones tienes abiertas (solo activo y dirección) y tus resultados en %. Nunca el capital, las acciones, el dinero ganado ni tu nombre, salvo lo que se vea en la imagen de una orden que mandes leer.

---

## 10. Valores por Defecto (`config.py`)

| Parámetro | Valor por defecto | Descripción |
|---|---|---|
| `WATCHLIST` | `NVDA, TSLA, AMD, AAPL, MSFT, META, AMZN, QQQ, SPY` | Activos iniciales |
| `PERIODO_HISTORIAL` | `"10d"` | Sesiones de historial intradía `5m` |
| `INCLUIR_HORARIO_EXTENDIDO` | `False` | Solo sesión regular (`09:30–15:59 NY`) |
| `GESTION_RIESGO_ACTIVA` | `True` | Activa/desactiva el cálculo de sizing/SL/TP y la vista `Gestión de riesgo` |
| `CAPITAL_CUENTA` | `25000.0` | Capital base (`$`) |
| `RIESGO_POR_TRADE` | `0.005` (`0.5%`) | Riesgo máximo por operación (`$125` sobre `$25k`) |
| `RATIO_BENEFICIO_RIESGO` | `2.0` | Objetivo `2:1` |
| `EXPOSICION_MAX_TRADE_PCT` | `50.0` | Porcentaje máximo del efectivo a invertir en una sola operación (`10%–100%`) |
| `PERMITIR_ACCIONES_FRACCIONADAS` | `False` | Permite calcular acciones con decimales (`2` decimales si `≥ 1`, `4` si `< 1`) |
| `UMBRAL_VEREDICTO` | `7.0` | Confluencia mínima (`±7.0`) para señal |
| `METODO_SL` | `"ATR + Piso mínimo"` | Fórmula inicial de Stop Loss |
| `MULT_ATR_SL` / `PISO_SL_PCT` / `TIPO_PISO_SL` | `1.50` / `0.20` / `"%"` | Parámetros ATR y piso |
| `DELTA_SL_PCT` / `TIPO_DELTA_SL` | `0.10` / `"%"` | Colchón adicional de seguridad al SL |
| `FILTRO_ANTI_CHASING` / `MAX_EXT_VWAP_ATR` | `True` / `2.50` | Bloqueo por sobreextensión sobre VWAP |
| `FILTRO_REGIMEN_CHOP` | `True` | Bloqueo de rupturas en mercado `LATERAL` |
| `MOD_CONFLUENCIA_REGIMEN` / `_SETUP` / `_RVOL` / `_EXT_ESPACIO` | `True` | Moduladores seleccionables de `Confluencia` y `Sesgo` (Régimen, Setup, RVOL y Extensión + Espacio) |
| `FILTRO_CALIDAD_VELA` | `True` | Filtro anti-rechazo por anatomía de vela |
| `FILTRO_ESPACIO_NIVELES` / `ESPACIO_MIN_TP_PCT` | `True` / `50.0%` | Espacio mínimo libre hacia el `TP` antes de un nivel clave |
| `EXIGIR_ALINEACION_MTF` / `MARCOS_CONSENSO_MTF` | `True` / `["5m", "15m", "1h"]` | Consenso MTF (`100%` estricto) |
| `PESO_ESTRATEGIAS` / `PESO_INDICADORES` / `PESO_FLUJO` | `0.50` / `0.30` / `0.20` | Ponderación estándar del score |
| `BUSQUEDA_DIRECCIONAL_1D` / `MODO_BUSQUEDA_1D` | `False` / `"Solo compras"` | Filtro direccional diario |
| `CONTEXTO_MACRO_ACTIVO` | `True` | Activa/desactiva ajustes y bloqueos macro junto con la vista `Contexto` |
| `MODO_MACRO` / `SESGO_MACRO` / `MULT_EVENTO_MACRO` | `"NORMAL"` / `"NEUTRAL"` / `0.65` | Contexto macroeconómico base |
| `GRABAR_SENALES` | `False` | Grabación de señales en vivo en `senales_historial.db` (apagada por defecto) |

---

## 11. Instalación, Ejecución y Persistencia

### Opción 1: Ejecución Local (macOS / Linux)
```bash
# 1. Crear y activar entorno virtual (si aún no existe)
python3 -m venv .venv
source .venv/bin/activate

# 2. Instalar dependencias
pip install -r requirements.txt

# 3. Iniciar (recomendado): motor en segundo plano + interfaz web
./iniciar.sh              # Ctrl+C detiene ambos
```

**En Windows** (`cmd` o PowerShell), desde la carpeta del proyecto:

```bat
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
iniciar.bat        :: en PowerShell: .\iniciar.bat
```

`iniciar.bat` abre el motor en una ventana minimizada ("Warren motor") y la interfaz en la terminal. Al cerrar la interfaz con Ctrl+C, responde **N** a "¿Desea terminar el trabajo por lotes?" para que también cierre el motor (si respondes S, cierra la ventana "Warren motor" a mano). `iniciar.bat --sin-motor` abre solo la interfaz.

> **Nota:** la interfaz Streamlit anterior se retiró y `python main.py --ui` ya no existe. La interfaz es ahora la app web React servida por la API en `http://127.0.0.1:8600`.

```bash
./iniciar.sh --sin-motor               # solo la interfaz (API + web), sin motor
./iniciar.sh --sin-navegador           # no abre el navegador automáticamente
```

> La primera vez, abre la interfaz al menos una vez: el motor usa la configuración que ella guarda (activos, marco, ajustes, ntfy). Si cambias ajustes en Modo Replay, el motor sigue con la última configuración en vivo.

**Motor en segundo plano (`motor.py`).** Corre aparte de la interfaz y, en cada cierre de vela de 5m:
descarga las velas una sola vez, evalúa con la última configuración que dejó la interfaz, graba las
señales en vivo y envía las notificaciones ntfy de señales (aunque cierres el navegador). Además
procesa la cola de grabaciones retrospectivas. La interfaz lee del disco las velas y el Cuadro que
publica el motor (si coinciden vela, configuración y activos) en lugar de volver a descargarlos.
Sin motor, la interfaz hace todo por su cuenta, igual que antes. Registro: `.motor/motor.log`.
Solo descarga en ventana de mercado (lunes a viernes, 04:00–20:05 NY). Cuando está activo, el sidebar
muestra **«🛰️ Motor en segundo plano activo»**.

```bash
python motor.py            # solo el motor (bucle continuo)
python motor.py --una-vez  # un ciclo, para probar
```

**Archivos de datos.** El historial de señales vive en `senales_historial.db` (SQLite); al primer
arranque se migra solo desde `senales_historial.csv` (con respaldo `*.respaldo_migracion_*`), y el
CSV se sigue exportando en cada guardado. El estado del motor y la cola de trabajos están en `.motor/`.

Alternativas locales:
```bash
# Solo la API + interfaz web (siempre en 127.0.0.1)
python -m uvicorn api.main:app --host 127.0.0.1 --port 8600

# Ejecutar análisis en consola (sin navegador)
python main.py
```

### Opción 2: Ejecución con Docker Compose
```bash
# 1. Crear archivo de configuración si no existe (para el montaje del volumen)
touch user_config.csv

# 2. Construir (incluye compilar la web React) y levantar en el puerto 8600
docker compose up -d --build
```
* Abre **`http://127.0.0.1:8600`** en tu navegador.
* El puerto se publica **solo en `127.0.0.1`** del equipo: la API no tiene contraseña, así que no queda accesible desde la red. No lo cambies a `8600:8600`.
* El contenedor arranca con **`./iniciar.sh`**: motor en segundo plano + API/React (dentro del contenedor la API escucha en `0.0.0.0` mediante `WARREN_API_HOST`; fuera de Docker siempre es `127.0.0.1`). `docker compose down` detiene ambos limpiamente.
* **Datos persistentes en `./datos/`** (volumen): historial SQLite (`senales_historial.db` + CSV exportado), posiciones, Chunckies, caché de tickers, historiales `ntfy` y estado del motor (`./datos/.motor/`, con su registro `motor.log`). `user_config.csv` se sigue montando aparte.
* El contenedor tiene su propio historial, separado del de la ejecución local. Para usar el mismo, copia tu `senales_historial.csv` (o `senales_historial.db`) a `./datos/` antes de levantarlo: el CSV se migra solo la primera vez.
* Para levantar solo la interfaz, sin motor: `docker compose run --service-ports intraday-advisor bash /app/iniciar.sh --sin-motor --sin-navegador --permitir-reposo`.
* Ver logs: `docker logs -f day-trading-advisor` · Detener: `docker compose down`.

### Persistencia (`user_config.csv` y `senales_historial.db`)
Al pulsar **`💾 Guardar Configuración`** en la barra lateral, todos tus parámetros —watchlist, favoritos, columnas del Radar, marco, capital, riesgo `%`, `R:R`, exposición máxima `%`, acciones fraccionadas, método y unidades (`%`/`$`) de Stop Loss, filtros de Fase 1/2/3, consenso MTF, pesos, filtro `1D`, eventos macro, reglas `ntfy`, alertas de precio y estado del switch `Grabar señales`— se guardan en `user_config.csv` (o `TRADING_CONFIG_CSV`). El historial de señales grabadas se guarda aparte en la base SQLite `senales_historial.db` (junto al CSV, o `TRADING_DB_PATH`). La primera vez se migra solo desde `senales_historial.csv` (o `TRADING_SIGNALS_CSV`) dejando un respaldo `senales_historial.csv.respaldo_migracion_<fecha>`, y en cada guardado se sigue exportando el CSV para abrirlo en una hoja de cálculo o volver atrás. El motor y la interfaz pueden escribir a la vez sin pisarse.
