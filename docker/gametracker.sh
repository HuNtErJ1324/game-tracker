#!/bin/sh
# The `gametracker` command inside the container (docker compose exec gametracker gametracker token), run as the
# same user as the server so nothing it writes in /data ends up owned by root.
cd /app && exec gametracker-entrypoint python -m gametracker "$@"
