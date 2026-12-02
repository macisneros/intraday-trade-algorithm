FROM python:3.12-slim

# Evita archivos .pyc, fuerza salida inmediata y fija /app como raíz de importaciones
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    STREAMLIT_SERVER_PORT=8502 \
    STREAMLIT_SERVER_ADDRESS=0.0.0.0 \
    STREAMLIT_SERVER_HEADLESS=true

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

EXPOSE 8502

HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl --fail http://localhost:8502/_stcore/health || exit 1

# Ejecuta main.py dentro del contenedor en el puerto 8502
CMD ["streamlit", "run", "/app/main.py", "--server.port=8502", "--server.address=0.0.0.0"]