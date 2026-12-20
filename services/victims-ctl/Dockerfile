FROM python:3.12-alpine@sha256:3ed2b2d6f92e4b4fce1ae0ea0e6759f05799626387ec288962e947565ab7d3dc

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN adduser -D -u 1000 sim
COPY services/victims-ctl/ctl.py /app/ctl.py
USER sim
WORKDIR /app
CMD ["python", "ctl.py"]
