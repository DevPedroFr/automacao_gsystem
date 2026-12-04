#!/bin/sh
set -eu

users_file="${USERS_FILE_PATH:-/data/users.json}"
mkdir -p "$(dirname "$users_file")"

if [ ! -f "$users_file" ]; then
  if [ -f /app/users.json ]; then
    cp /app/users.json "$users_file"
  else
    printf '[]\n' > "$users_file"
  fi
fi

exec "$@"
