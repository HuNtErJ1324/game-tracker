#!/bin/sh
# The containers start as root only to hand their data folders to PUID:PGID (on Linux, Docker creates a bind mount's
# missing folders as root, and the tracker couldn't write to them), then run as that user. Started as another user
# (`user:` in an override file), they just run.
set -e
if [ "$(id -u)" = 0 ]; then
  uid="${PUID:-1000}" gid="${PGID:-1000}"
  for d in /data /data/* /prime-home /workspace; do
    if [ -d "$d" ] && [ "$(stat -c %u "$d")" = 0 ]; then
      chown "$uid:$gid" "$d" 2>/dev/null || true  # a read-only mount stays as it is
    fi
  done
  if [ "${HOME:-/root}" = /root ]; then export HOME=/tmp; fi
  exec setpriv --reuid="$uid" --regid="$gid" --clear-groups -- "$@"
fi
exec "$@"
