#!/usr/bin/env bash
# agent-whp 数据备份：PostgreSQL 全库逻辑备份（会话、消息、附件、LangGraph checkpoint），保留最近 KEEP_DAYS 天。
# 用法：bash deploy/backup.sh
# 定时（每天 03:30）：
#   30 3 * * * STACK_DIR=/opt/agent-whp /usr/bin/bash /opt/agent-whp/deploy/backup.sh >> /var/log/agent-whp-backup.log 2>&1
set -euo pipefail

STACK_DIR="${STACK_DIR:-/opt/agent-whp}"
BACKUP_DIR="${BACKUP_DIR:-$STACK_DIR/backups}"
KEEP_DAYS="${KEEP_DAYS:-14}"
STAMP="$(date +%Y%m%d-%H%M%S)"

COMPOSE=(docker compose -f "$STACK_DIR/docker-compose.yml")
if [ -f "$STACK_DIR/.env" ]; then
  COMPOSE+=(--env-file "$STACK_DIR/.env")
fi

mkdir -p "$BACKUP_DIR"
FILE="$BACKUP_DIR/agent-whp-$STAMP.sql.gz"

"${COMPOSE[@]}" exec -T postgres sh -c \
  'pg_dump --clean --if-exists -U "$POSTGRES_USER" -d "$POSTGRES_DB"' | gzip -9 > "$FILE"

find "$BACKUP_DIR" -maxdepth 1 -name 'agent-whp-*.sql.gz' -mtime +"$KEEP_DAYS" -delete
echo "backup saved: $FILE"
