FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app
WORKDIR /app

COPY referee/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && rm /tmp/requirements.txt

COPY pyproject.toml /app/pyproject.toml
COPY lab/ /app/lab/
COPY answers/schema/ /app/answers/schema/
COPY referee/ /app/referee/

RUN useradd --system --uid 10001 --no-create-home referee
USER referee

EXPOSE 8000
CMD ["uvicorn", "--factory", "referee.app:create_app", "--host", "0.0.0.0", "--port", "8000"]
