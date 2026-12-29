#!/bin/sh
# Pull the latest code from GitHub and redeploy. Safe to re-run.
#
#   ./update.sh
#
# Rebuilds the shared image, recreates the web + bot containers (so the bot
# reloads with the new code), and applies any new migrations. Your .env and
# docker-compose.override.yml are untracked, so a pull never touches them.
set -e
cd "$(dirname "$0")"

echo "==> pulling latest code"
git pull --ff-only

echo "==> rebuilding and restarting containers"
# web and bot are the same image. `up --build` built and exported it twice at once, ~100 s with the
# two CPU cores full while people were playing (2026-12-29): build it once, give it both names.
docker compose build web
web_image=$(docker compose config --format json | python3 -c 'import json,sys; c=json.load(sys.stdin); print(c["services"]["web"].get("image") or c["name"]+"-web")')
docker tag "$web_image" "${web_image%-web}-bot"
docker compose up -d --no-build

# The web container's entrypoint already runs migrations on startup, and the bot
# waits for them before serving. Running `migrate` here too used to race that
# startup migrate (both trying to CREATE a new table at once → IntegrityError), so
# we just wait for the entrypoint's migrate to settle, then show the final state.
echo "==> applying migrations (via the web container's entrypoint)"
sleep 8
docker compose exec -T web python manage.py migrate --noinput 2>&1 | tail -3 || true

# Every deploy leaves the previous image and its build layers behind; on this small shared
# disk they added up to several GB (the disk filled on 2026-10-09). Dangling images and
# build cache older than three days are safe to drop — they are only a rebuild speed-up.
echo "==> cleaning old images and build cache"
docker image prune -f >/dev/null 2>&1 || true
docker builder prune -f --filter until=72h >/dev/null 2>&1 || true

echo "==> done: now on $(git rev-parse --short HEAD)"
docker compose ps --format "  {{.Name}}: {{.Status}}"
