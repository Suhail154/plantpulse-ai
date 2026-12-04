FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY alembic.ini .
COPY migrations ./migrations
COPY app ./app
COPY edge ./edge
RUN addgroup --system plantpulse && adduser --system --ingroup plantpulse plantpulse \
    && mkdir -p /var/lib/plantpulse/knowledge \
    && chown -R plantpulse:plantpulse /app /var/lib/plantpulse
USER plantpulse
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
