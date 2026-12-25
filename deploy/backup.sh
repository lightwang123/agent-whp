#!/usr/bin/env bash
# agent-whp 数据备份：SQLite 在线备份（chat.db / checkpoints.db）+ uploads，打包并清理过期备份。
# 用法：bash deploy/backup.sh
# 定时（每天 03:30）：
#   30 3 * * * STACK_DIR=/opt/agent-whp /usr/bin/bash /opt/agent-whp/deploy/backup.sh >> /var/log/agent-whp-backup.log 2>&1
set -euo pipefail

STACK_DIR="${STACK_DIR:-/opt/agent-whp}"
BACKUP_DIR="${BACKUP_DIR:-$STACK_DIR/backups}"
IMAGE="${IMAGE:-ghcr.io/lightwang123/agent-whp:latest}"
VOLUME="${VOLUME:-agent-whp-data}"
KEEP_DAYS="${KEEP_DAYS:-14}"
STAMP="$(date +%Y%m%d-%H%M%S)"

mkdir -p "$BACKUP_DIR"
WORK_DIR="$(mktemp -d)"
chmod 0777 "$WORK_DIR"  # 容器内以非 root 的 appuser 运行，需要可写挂载目录
trap 'rm -rf "$WORK_DIR"' EXIT

# 注意：挂载为读写，SQLite（WAL 模式）只读打开时也需要访问 -shm/-wal 文件
docker run --rm -i \
  -v "${VOLUME}:/data" \
  -v "${WORK_DIR}:/backup" \
  --entrypoint python "$IMAGE" - <<'PY'
import os
import shutil
import sqlite3

out = "/backup"
for name in ("chat.db", "checkpoints.db"):
    src_path = f"/data/{name}"
    if not os.path.exists(src_path):
        continue
    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    dst = sqlite3.connect(os.path.join(out, name))
    src.backup(dst)
    dst.close()
    src.close()

uploads = "/data/uploads"
if os.path.isdir(uploads):
    shutil.copytree(uploads, os.path.join(out, "uploads"), dirs_exist_ok=True)

print("backup files:", sorted(os.listdir(out)))
PY

tar -czf "$BACKUP_DIR/agent-whp-$STAMP.tar.gz" -C "$WORK_DIR" .
find "$BACKUP_DIR" -maxdepth 1 -name 'agent-whp-*.tar.gz' -mtime +"$KEEP_DAYS" -delete
echo "backup saved: $BACKUP_DIR/agent-whp-$STAMP.tar.gz"
