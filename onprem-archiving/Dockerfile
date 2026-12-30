FROM python:3.12.8-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY archiver ./archiver
COPY web ./web
COPY tests ./tests
EXPOSE 8080
CMD ["uvicorn", "archiver.api:app", "--host", "0.0.0.0", "--port", "8080"]
