# ---- Etapa base ----
FROM python:3.11-slim

# Evita archivos .pyc y activa salida sin buffer (logs en tiempo real en Cloud Run)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Instalar dependencias primero (capa cacheada mientras requirements no cambie)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copiar código de la aplicación
COPY . .

# Cloud Run inyecta la variable PORT; gunicorn escucha en ella (8080 por defecto)
EXPOSE 8080

# 1 proceso con 8 hilos (worker gthread): casi todo lo que hace la app es ESPERAR (Claude, Gemini, Firestore, Storage),
# así que los hilos atienden varias peticiones a la vez sin duplicar la memoria de los SDK como haría un segundo
# proceso (512 MiB), y sin pagar más: Cloud Run factura la instancia, no los hilos. Un hilo bloqueado en Claude ya no
# frena al resto (con 1 hilo, una sola llamada lenta dejaba en cola a todos los demás, incluido el /precalentar).
# `exec` deja a gunicorn como proceso principal para que reciba el SIGTERM de Cloud Run y cierre ordenadamente.
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-8080} --workers 1 --threads 8 --timeout 120 app:app"]
