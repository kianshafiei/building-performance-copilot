FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 appuser

COPY --chown=appuser:appuser bpc ./bpc
COPY --chown=appuser:appuser data ./data
COPY --chown=appuser:appuser docs ./docs
COPY --chown=appuser:appuser eval ./eval
COPY --chown=appuser:appuser tests ./tests
COPY --chown=appuser:appuser pyproject.toml app.py ./
USER appuser
EXPOSE 8000
CMD ["python", "-m", "http.server", "8000", "--bind", "0.0.0.0", "--directory", "docs"]
