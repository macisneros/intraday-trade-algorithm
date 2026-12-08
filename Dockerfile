FROM python:3.12-slim

# Evita archivos .pyc, fuerza salida inmediata y fija /app como raíz de importaciones
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    STREAMLIT_SERVER_PORT=8502 \
    STREAMLIT_SERVER_ADDRESS=0.0.0.0 \
    STREAMLIT_SERVER_HEADLESS=true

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

# Copia el código del proyecto
COPY . .
RUN mkdir -p /app/datos/.motor

EXPOSE 8502

HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl --fail http://localhost:8502/_stcore/health || exit 1

# Arranca el motor en segundo plano (motor.py) + la interfaz en el puerto 8502.
# Para solo la interfaz: añade "--sin-motor" a los argumentos.
CMD ["bash", "/app/iniciar.sh", "--server.port=8502", "--server.address=0.0.0.0"]