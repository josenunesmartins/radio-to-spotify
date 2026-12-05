FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt requirements-audio.txt ./
RUN pip install --no-cache-dir -r requirements-audio.txt
COPY radio_to_spotify ./radio_to_spotify

RUN useradd --create-home --uid 1000 radio && mkdir -p /data && chown radio /data
USER radio

ENV R2S_DATA_DIR=/data \
    R2S_CONFIG=/config/config.yaml \
    PYTHONUNBUFFERED=1

ENTRYPOINT ["python", "-m", "radio_to_spotify"]
CMD ["run"]
