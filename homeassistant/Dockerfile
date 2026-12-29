# Built on the Home Assistant machine itself, from the folder that tools/ha-app.py puts together. The base is dragoman's own: pinned by digest, for amd64 and aarch64.
FROM python:3.13.18-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STATE_DIR=/data/state

COPY agent/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --no-compile --require-hashes --only-binary=:all: -r /tmp/requirements.txt \
    && pip uninstall -y -q pip \
    && rm /tmp/requirements.txt \
    && useradd -u 1000 -M -d /nonexistent -s /usr/sbin/nologin dragoman

WORKDIR /app
COPY --chmod=0644 agent/*.py run.py ./
RUN python -m compileall -q /app /usr/local/lib/python3.13/site-packages

# run.py starts as root, because Home Assistant's /data belongs to root, and gives that up before the agent starts.
HEALTHCHECK --interval=30s --timeout=10s --start-period=120s --retries=3 CMD ["python", "healthcheck.py"]
CMD ["python", "run.py"]

ARG BUILD_VERSION=dev
ARG BUILD_ARCH=amd64
LABEL io.hass.version="${BUILD_VERSION}" \
      io.hass.type="app" \
      io.hass.arch="${BUILD_ARCH}"
