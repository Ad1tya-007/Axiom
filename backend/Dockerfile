FROM python:3.12-slim

RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin axiom
WORKDIR /opt/axiom
COPY backend /opt/axiom/backend
RUN pip install --no-cache-dir /opt/axiom/backend \
    && mkdir -p /opt/axiom/backend/traces \
    && chown -R axiom:axiom /opt/axiom/backend/traces
USER axiom
ENV PYTHONUNBUFFERED=1
WORKDIR /opt/axiom/backend
CMD ["python", "-m", "app.worker"]
