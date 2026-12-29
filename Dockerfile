# Single image, two entrypoints: the same code runs the Telegram bot and the web
# panel, so they can never drift out of sync on the VPS. docker-compose picks
# which one a container becomes via its `command`.
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# psycopg[binary] ships its own libpq, so no build-essential/libpq-dev here.
# `curl` is for the compose healthcheck; fonts ensure stars, bullets, and symbols render.
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl fonts-dejavu-core fonts-freefont-ttf \
 && rm -rf /var/lib/apt/lists/*

# requirements first so a code change doesn't invalidate the dependency layer
COPY requirements.txt .
RUN pip install -r requirements.txt

# The files belong to the app user from the moment they are copied. A `chown -R /app` at the end
# stored every picture a second time in another layer (+180 MB) and made each deploy slow.
RUN useradd --create-home --uid 10001 kaiju && chown kaiju:kaiju /app
COPY --chown=kaiju:kaiju . .
USER kaiju

# Collected here at build time so the web container starts serving immediately;
# whitenoise reads from this directory.
ENV DJANGO_STATIC_ROOT=/app/staticfiles
RUN DJANGO_SECRET_KEY=build-only DJANGO_DEBUG=false \
    python manage.py collectstatic --noinput

# Backups and the Mini App's small pictures are written here; compose mounts named volumes
# over them so they outlive the container.
RUN mkdir -p /app/backups /app/assets/images/cache/thumbs
USER root

# Entrypoint is prepared HERE, as root, before we drop privileges — a Windows
# checkout can give the script CRLF endings (so the shebang becomes "/bin/sh\r" →
# "no such file or directory") and can drop the exec bit (→ "permission denied").
# `sed -i` writes its temp file in the target's directory, so it must run while
# we can still write to /: doing this after `USER kaiju` fails with exit 4.
COPY docker/entrypoint.sh /entrypoint.sh
RUN sed -i 's/\r$//' /entrypoint.sh && chmod +x /entrypoint.sh

# Non-root: the app only writes inside /app.
USER kaiju

ENTRYPOINT ["/entrypoint.sh"]
CMD ["web"]
