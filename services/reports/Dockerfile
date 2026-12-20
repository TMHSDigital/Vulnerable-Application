FROM python:3.13-alpine3.21@sha256:e77011e08668411a8db356ec6bae7d39cdb0ff531db49bf1de9d5a64d8f75a6a

RUN adduser -D -H -u 10001 reports
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && find /usr/local/lib/python3.13 -name '__pycache__' -prune -exec rm -rf {} +
COPY gunicorn.conf.py .
COPY reports ./reports

USER reports
EXPOSE 5000
CMD ["gunicorn", "-c", "gunicorn.conf.py", "reports:create_app()"]
