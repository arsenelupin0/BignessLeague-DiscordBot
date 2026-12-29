FROM python:3.14.4-slim-trixie@sha256:2ca02f32b4d9d893863367ce07ec1972819f476dd38d8612f2a9cb6a41cbb727

WORKDIR /app

RUN python -m venv --without-pip /opt/venv

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

COPY site-packages/ /opt/venv/lib/python3.14/site-packages/
COPY src/ /app/src/
COPY --chmod=0644 verificar.py /app/verificar.py

RUN python -m pip check && \
    python -c 'import ssl; import aiohttp, discord; from zoneinfo import ZoneInfo; from PIL import _imaging; from google.oauth2 import service_account; ZoneInfo("Europe/Madrid")'

CMD ["python", "-m", "bigness_league_bot.main"]
