# Streamlit dashboard image.
#
# Deliberately separate from the Airflow image: the dashboard needs three
# packages, the pipeline needs a crawler and a warehouse client. Sharing one
# image would mean a 4 GB pull just to look at a chart.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY dashboard/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

COPY dashboard/app.py ./dashboard/app.py

EXPOSE 8501

# Streamlit serves /_stcore/health -> "ok". No curl in slim, so ask Python.
HEALTHCHECK --interval=30s --timeout=5s --start-period=25s --retries=3 \
    CMD python -c "import urllib.request as u, sys; \
sys.exit(0 if u.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=4).read().strip() == b'ok' else 1)"

# Binds 0.0.0.0 inside the container on purpose; the published port in
# docker-compose.yml is pinned to 127.0.0.1, so the host exposes nothing.
CMD ["streamlit", "run", "dashboard/app.py", \
     "--server.address=0.0.0.0", \
     "--server.port=8501", \
     "--server.headless=true", \
     "--browser.gatherUsageStats=false"]
