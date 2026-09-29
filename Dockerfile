FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends aapt && rm -rf /var/lib/apt/lists/*
COPY requirements.lock.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY platform_app ./platform_app
COPY migrations ./migrations
RUN useradd --uid 10001 --create-home quality && mkdir -p /app/data && chown quality:quality /app/data
USER quality
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "platform_app.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
