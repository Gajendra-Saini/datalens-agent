FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml README.md catalog.yaml ./
COPY src/ src/
COPY scripts/ scripts/
COPY eval/ eval/

RUN pip install --no-cache-dir -e . && python scripts/make_db.py

EXPOSE 8000 8001
CMD ["uvicorn", "datalens.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
