# ── Etapa 1: compila la interfaz React (web/dist) ─────────────────────────────
FROM node:22-slim AS web

WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# ── Etapa 2: motor + API FastAPI que sirve la web compilada ──────────────────
FROM python:3.12-slim

# Evita archivos .pyc, fuerza salida inmediata y fija /app como raíz de importaciones.
# WARREN_API_HOST=0.0.0.0 solo dentro del contenedor (si no, el puerto publicado no llegaría a la API).
# docker-compose.yml publica el puerto únicamente en 127.0.0.1 del equipo: la app no queda expuesta a la red.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    WARREN_API_HOST=0.0.0.0

# Datos persistentes (historial SQLite, posiciones, Chunckies, caché, ntfy y estado del motor)
# en /app/datos, montado como volumen en docker-compose.yml
ENV TRADING_SIGNALS_CSV=/app/datos/senales_historial.csv \
    TRADING_POSITIONS_JSON=/app/datos/user_positions.json \
    TRADING_PRESETS_JSON=/app/datos/user_presets.json \
    TRADING_TICKER_CACHE_JSON=/app/datos/.ticker_cache.json \
    TRADING_NTFY_DIR=/app/datos \
    TRADING_MOTOR_DIR=/app/datos/.motor

WORKDIR /app

# Dependencias del sistema mínimas para compilación y healthcheck
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Instala dependencias de Python primero para aprovechar la caché de capas
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Copia el código del proyecto y la web compilada en la etapa 1
COPY . .
COPY --from=web /web/dist ./web/dist
RUN mkdir -p /app/datos/.motor

EXPOSE 8600

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
    CMD curl --fail http://127.0.0.1:8600/api/salud || exit 1

# Arranca el motor en segundo plano (motor.py) + la API/React en el puerto 8600.
# Para solo la interfaz: añade "--sin-motor" a los argumentos.
CMD ["bash", "/app/iniciar.sh", "--sin-navegador", "--permitir-reposo"]
