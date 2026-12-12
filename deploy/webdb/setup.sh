#!/usr/bin/env bash
# First installation only. Use a root shell on the intended Debian Docker host.
set -euo pipefail
umask 077
fail() { printf '%s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 ]] || fail "Run as root on the Debian server."
cd -- "$(dirname -- "$0")"
[[ $(pwd -P) == /srv/webdb ]] || fail "Install the two files in /srv/webdb first."
[[ ! -e root-password && ! -L root-password ]] || fail "A password already exists. Stop and inspect this installation."
command -v openssl >/dev/null
docker version >/dev/null
docker compose version
docker network inspect web-tunnel >/dev/null
existing=$(docker ps -aq --filter label=com.docker.compose.project=websites-db)
[[ -z "$existing" ]] || fail "The websites-db project already has containers."
for net in imeji-db tracker-db reminder-db; do
    if docker network inspect "$net" >/dev/null 2>&1; then
        fail "Network $net already exists. Check its owner before continuing."
    fi
done
if docker volume inspect websites-mariadb-data >/dev/null 2>&1; then
    fail "The database volume already exists. Do not initialize over existing data."
fi

docker compose -f compose.yaml config --quiet
docker compose -f compose.yaml pull webdb
gid=$(docker run --rm --network none --entrypoint id mariadb:11.4 -g mysql)
[[ "$gid" =~ ^[0-9]+$ ]] || fail "Could not identify the MariaDB image's group."
chmod 700 /srv/webdb
( set -C; openssl rand -hex 32 > root-password )
chgrp "$gid" root-password
chmod 440 root-password
for net in imeji-db tracker-db reminder-db; do
    docker network create --internal "$net" >/dev/null
done
docker volume create websites-mariadb-data >/dev/null
docker compose -f compose.yaml up -d --wait --wait-timeout 180 webdb
docker compose -f compose.yaml ps
docker compose -f compose.yaml exec -T webdb sh -ec '
    MYSQL_PWD=$(cat /run/secrets/root_password)
    export MYSQL_PWD
    exec mariadb --protocol=socket -uroot -e "SELECT VERSION(), @@max_connections, @@innodb_buffer_pool_size;"
'
docker network inspect imeji-db tracker-db reminder-db --format '{{.Name}} internal={{.Internal}}'
docker inspect "$(docker compose -f compose.yaml ps -q webdb)" \
    --format 'Networks: {{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}} Port bindings: {{json .HostConfig.PortBindings}}'
echo "MariaDB is ready. No application accounts or data have been imported."
