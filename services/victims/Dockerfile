FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers

# Chromium only: the other engines are never installed.
RUN pip install --no-cache-dir "playwright==1.49.1" \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 sim

WORKDIR /app
COPY services/victims/*.py /app/
USER sim
CMD ["python", "runner.py"]
