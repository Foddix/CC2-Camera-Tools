FROM python:3.12-slim-bookworm

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg openssh-client ca-certificates && rm -rf /var/lib/apt/lists/*

RUN groupadd -g 1000 worker && useradd -m -u 1000 -g 1000 -s /bin/sh worker

WORKDIR /app

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

COPY --chown=worker:worker worker.py /app/worker.py

USER worker

CMD ["python3", "/app/worker.py"]
