FROM python:3.12.11-slim-bookworm
WORKDIR /app
ENV PYTHONPATH=/app PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
COPY minicic ./minicic
COPY dados ./dados
COPY migrations ./migrations
COPY alembic.ini ./
COPY scripts ./scripts
USER 1000:1000
CMD ["uvicorn", "minicic.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
