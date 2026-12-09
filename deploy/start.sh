#!/bin/sh
# 复用此前部署的数据库及其数据卷，不重新初始化数据库。
set -eu
cd "$(dirname "$0")/.."
INFRA_DIR="${INFRA_DIR:-/root/deploy}"
docker compose -p deploy -f "$INFRA_DIR/docker-compose.yml" up -d
docker compose up -d --build
