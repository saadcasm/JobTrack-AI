FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

RUN groupadd --system --gid 10001 jobtrack \
    && useradd --system --uid 10001 --gid jobtrack --create-home jobtrack \
    && install -d -o jobtrack -g jobtrack /data \
    && install -o jobtrack -g jobtrack /dev/null /data/.jobtrack-volume

COPY app.py ./
COPY .streamlit/config.toml .streamlit/config.toml
COPY jobtrack/ jobtrack/
COPY demo/applications.json demo/seed.py demo/

USER jobtrack
EXPOSE 8000 8501
CMD ["python", "-m", "uvicorn", "jobtrack.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]
