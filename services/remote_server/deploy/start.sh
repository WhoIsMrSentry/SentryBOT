#!/usr/bin/env bash
# One command on a rented computer with Docker and an NVIDIA card:
#   ./start.sh robot.example.com     the name points to this computer; the way to it is encrypted
#   ./start.sh                       only reachable here, or through a VPN with SENTRYBOT_SERVER_PUBLISH=<VPN address>:8090
# It can be run again at any time: the key stays, the program and the models are brought up to date.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
ROOT="$(cd ../../.. && pwd)"

touch .env && chmod 600 .env
keep() { grep -q "^$1=" .env || echo "$1=$2" >> .env; }
keep SENTRYBOT_SERVER_TOKEN "$(head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=')"
keep SENTRYBOT_SERVER_MODELS "nemotron-3.5-bolt:e4b"
if [ -n "${1:-}" ]; then
  sed -i '/^SENTRYBOT_SERVER_DOMAIN=/d' .env
  echo "SENTRYBOT_SERVER_DOMAIN=$1" >> .env
fi
set -a; . ./.env; set +a

mkdir -p "$ROOT/models/ema-lightning" "$ROOT/data/piper_models"
with=(); [ -n "${SENTRYBOT_SERVER_DOMAIN:-}" ] && with=(--profile https)
docker compose build server
docker run --rm --user "$(id -u):$(id -g)" -v "$ROOT/models/ema-lightning:/app/models/ema-lightning" \
  sentrybot-server python scripts/setup/install_ema_model.py
docker compose "${with[@]}" up -d
for model in $SENTRYBOT_SERVER_MODELS; do
  docker compose exec ollama ollama pull "$model"
done

echo
echo "Ready. These lines belong into the .env of the robot:"
echo "SENTRYBOT_SERVER_URL=${SENTRYBOT_SERVER_DOMAIN:+https://$SENTRYBOT_SERVER_DOMAIN}"
[ -n "${SENTRYBOT_SERVER_DOMAIN:-}" ] || echo "  (no name was given: write http://<VPN address>:8090 there)"
echo "SENTRYBOT_SERVER_TOKEN=$SENTRYBOT_SERVER_TOKEN"
