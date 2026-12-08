FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
COPY requirements.lock.txt .
RUN pip install --no-cache-dir -r requirements.lock.txt
RUN addgroup --system mediflow && adduser --system --ingroup mediflow mediflow && mkdir /models && chown mediflow:mediflow /models
COPY --chown=mediflow:mediflow . .
USER mediflow
ENV MODEL_DIR=/models
EXPOSE 8000
CMD ["sh", "-c", "if [ \"$BOOTSTRAP_IN_BACKGROUND\" != true ]; then python -m scripts.bootstrap || exit $?; fi; exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
