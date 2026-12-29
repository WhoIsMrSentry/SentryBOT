# Built from the project's main folder: docker build -f services/remote_server/deploy/Dockerfile .
FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY services/remote_server/requirements.txt services/remote_server/
COPY modules/voice/speak/requirements.txt modules/voice/speak/
RUN pip install --no-cache-dir -r services/remote_server/requirements.txt
COPY . .
RUN useradd --create-home robot && mkdir -p data logs models && chown robot data logs models
USER robot
ENV PYTHONUNBUFFERED=1 SENTRYBOT_CONSOLE_MODE=plain
EXPOSE 8090
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8090/healthz', timeout=4)"]
CMD ["python", "-m", "services.remote_server"]
