FROM python:3.12-slim
WORKDIR /app
COPY requirements.lock .
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 fonts-noto-cjk \
    && pip install --no-cache-dir -r requirements.lock \
    && python -m playwright install --with-deps chromium --only-shell \
    && rm -rf /var/lib/apt/lists/*
COPY . .
CMD ["uvicorn", "app.bootstrap.app:app", "--host", "0.0.0.0", "--port", "8000"]
