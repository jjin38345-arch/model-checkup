#!/usr/bin/env bash
# Upgrade Model Checkup from a source archive. The old container stays up during the build.
# BACKUP=1 is the default: stop the old service, make a consistent volume archive, then switch.
# Any switch/health/version failure is non-zero and triggers an old-image rollback when possible.
# Optional: BUILD_PROXY=http://host.docker.internal:7890 BACKUP=0 HEALTH_ATTEMPTS=40
# Isolated verification can override COMPOSE_PROJECT_NAME, MODELCHECKUP_CONTAINER, MODELCHECKUP_VOLUME and BENCH_PORT.
set -euo pipefail
umask 077  # 备份含明文测试报告，新生成文件默认仅当前用户可读

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="${1:-$(grep -m1 '^version' "$PROJECT/backend/pyproject.toml" | cut -d'"' -f2)}"
SRC_ZIP="$PROJECT/release/ModelCheckup-$VERSION-source.zip"
NEW_IMAGE="local/model-bench:$VERSION"
COMPOSE_PROJECT="${COMPOSE_PROJECT_NAME:-model-bench}"
CONTAINER="${MODELCHECKUP_CONTAINER:-${COMPOSE_PROJECT}-model-bench-1}"
VOLUME="${MODELCHECKUP_VOLUME:-${COMPOSE_PROJECT}_model_bench_data}"
PORT="${BENCH_PORT:-8789}"
BACKUP="${BACKUP:-1}"
HEALTH_ATTEMPTS="${HEALTH_ATTEMPTS:-40}"
STAMP="$(date +%Y%m%d-%H%M%S)"
STAGE=""
ROLLBACK_FILE=""
BACKUP_FILE=""
OLD_IMAGE=""

step() { printf '\n==> %s\n' "$1"; }
cleanup() {
  [ -z "$STAGE" ] || rm -rf -- "$STAGE"
  [ -z "$ROLLBACK_FILE" ] || rm -f -- "$ROLLBACK_FILE"
}
trap cleanup EXIT

wait_healthy() {
  local attempts="$1" status="starting"
  for _ in $(seq 1 "$attempts"); do
    status="$(docker inspect "$CONTAINER" --format '{{.State.Health.Status}}' 2>/dev/null || echo starting)"
    [ "$status" = "healthy" ] && return 0
    [ "$status" = "unhealthy" ] && break
    sleep 3
  done
  echo "容器健康状态：$status"
  return 1
}

rollback() {
  local reason="$1"
  [ -n "$OLD_IMAGE" ] || { echo "[失败] $reason；没有可恢复的旧镜像。"; return 1; }
  step "恢复旧镜像 $OLD_IMAGE（原因：$reason）"
  ROLLBACK_FILE="$(mktemp -p "$PROJECT/.tmp" .modelcheckup-rollback.XXXXXXXX.yml)"
  printf 'services:\n  model-bench:\n    image: "%s"\n' "$OLD_IMAGE" > "$ROLLBACK_FILE"
  (cd "$PROJECT" && docker compose -p "$COMPOSE_PROJECT" rm -sf model-bench) || true
  if ! (cd "$PROJECT" && docker compose -p "$COMPOSE_PROJECT" -f compose.yml -f "$ROLLBACK_FILE" up -d --no-build); then
    echo "[严重] 旧镜像容器启动失败；数据卷 $VOLUME 未删除，旧镜像 $OLD_IMAGE 仍保留。"
    return 1
  fi
  ACTUAL_IMAGE="$(docker inspect "$CONTAINER" --format '{{.Config.Image}}' 2>/dev/null || true)"
  if [ "$ACTUAL_IMAGE" != "$OLD_IMAGE" ]; then
    echo "[严重] 回滚后容器镜像为 ${ACTUAL_IMAGE:-未知}，不是预期的 $OLD_IMAGE；请人工检查。"
    return 1
  fi
  if ! wait_healthy 40; then
    echo "[严重] 旧镜像已启动但未恢复健康；数据卷 $VOLUME 未删除，请人工检查。"
    return 1
  fi
  echo "回滚完成：$OLD_IMAGE 已恢复健康。数据卷 $VOLUME 未删除。"
  return 0
}

fail_and_rollback() {
  local reason="$1"
  echo "[失败] $reason"
  if [ -n "$OLD_IMAGE" ]; then
    if rollback "$reason"; then
      echo "[失败] 本次升级未成功，已回滚；退出码为 1。"
      exit 1
    fi
    echo "[严重] 升级和自动回滚均未完成；退出码为 2。"
    exit 2
  fi
  (cd "$PROJECT" && docker compose -p "$COMPOSE_PROJECT" rm -sf model-bench) || true
  echo "[失败] 本次升级未成功；失败容器已移除，数据卷保留；退出码为 1。"
  exit 1
}

step "目标版本 $VERSION（Compose 项目 $COMPOSE_PROJECT）"
if ! docker info >/dev/null 2>&1; then
  echo "[失败] 无法连接 Docker；尚未修改容器或数据。"
  exit 1
fi
[[ "$HEALTH_ATTEMPTS" =~ ^[1-9][0-9]*$ ]] || { echo "HEALTH_ATTEMPTS 必须是正整数"; exit 1; }
[[ "$BACKUP" =~ ^[01]$ ]] || { echo "BACKUP 只能是 0 或 1"; exit 1; }
[ -f "$SRC_ZIP" ] || { echo "找不到源码包：$SRC_ZIP（先运行 scripts/make_source.py）"; exit 1; }
grep -q "image: $NEW_IMAGE" "$PROJECT/compose.yml" || { echo "项目 compose.yml 里的镜像名不是 $NEW_IMAGE，已中止"; exit 1; }
docker volume inspect "$VOLUME" >/dev/null || { echo "找不到数据卷 $VOLUME，已中止，避免创建空库"; exit 1; }
mkdir -p "$PROJECT/.tmp"
OLD_IMAGE="$(docker inspect "$CONTAINER" --format '{{.Config.Image}}' 2>/dev/null || true)"
echo "当前容器镜像：${OLD_IMAGE:-（未找到容器）}"
if [ "$OLD_IMAGE" = "$NEW_IMAGE" ]; then echo "已经是 $NEW_IMAGE，无需升级"; exit 0; fi
if [ -n "$OLD_IMAGE" ] && ! docker image inspect "$OLD_IMAGE" >/dev/null 2>&1; then
  echo "[失败] 旧容器引用的镜像 $OLD_IMAGE 已不存在，无法保证回滚；尚未停止容器。"
  exit 1
fi
OTHER_USERS="$(docker ps --filter volume="$VOLUME" --format '{{.Names}}' | grep -vxF -- "$CONTAINER" || true)"
[ -z "$OTHER_USERS" ] || { echo "数据卷仍被其他运行容器使用：$OTHER_USERS；已中止"; exit 1; }

if docker image inspect "$NEW_IMAGE" >/dev/null 2>&1; then
  step "已存在 $NEW_IMAGE，跳过构建"
else
  step "准备基础镜像"
  for base in $(grep -oP '^FROM\s+\K\S+' "$PROJECT/Dockerfile" | sort -u); do
    if docker image inspect "$base" >/dev/null 2>&1; then echo "已有 $base"; continue; fi
    ok=0
    for attempt in 1 2 3; do
      echo "拉取 $base（第 $attempt 次）"
      if docker pull "$base"; then ok=1; break; fi
      sleep 5
    done
    [ "$ok" -eq 1 ] || { echo "[失败] 无法拉取 $base；旧容器未停止，数据未改动。"; exit 1; }
  done

  step "构建 $NEW_IMAGE（旧容器保持运行）"
  STAGE="$(mktemp -d -p "$PROJECT/.tmp" .modelcheckup-build.XXXXXXXX)"
  python3 -m zipfile -e "$SRC_ZIP" "$STAGE"
  BUILD_ARGS=()
  if [ -n "${BUILD_PROXY:-}" ]; then
    echo "构建使用代理：$BUILD_PROXY"
    BUILD_ARGS=(--build-arg "HTTP_PROXY=$BUILD_PROXY" --build-arg "HTTPS_PROXY=$BUILD_PROXY" --build-arg "NO_PROXY=localhost,127.0.0.1")
  fi
  if ! (cd "$STAGE" && docker compose -p "modelcheckup-build-${STAMP}-$$" build "${BUILD_ARGS[@]}"); then
    echo "[失败] 构建未完成；旧容器保持运行，数据未改动。"
    exit 1
  fi
fi

docker image inspect "$NEW_IMAGE" >/dev/null 2>&1 || { echo "[失败] 新镜像 $NEW_IMAGE 不存在；旧容器尚未停止。"; exit 1; }

if [ -n "$OLD_IMAGE" ] && [ "$(docker inspect "$CONTAINER" --format '{{.State.Running}}' 2>/dev/null || echo false)" = "true" ]; then
  step "停止旧容器，保证备份与切换期间没有写入"
  docker stop "$CONTAINER" >/dev/null
fi

if [ "$BACKUP" = "1" ]; then
  mkdir -p "$PROJECT/backups"
  BACKUP_FILE="$PROJECT/backups/data-$STAMP.tgz"
  BACKUP_CONTAINER="modelcheckup-backup-${STAMP}-$$"
  BACKUP_IMAGE="${OLD_IMAGE:-$NEW_IMAGE}"
  step "一致性备份数据卷到 $BACKUP_FILE"
  if ! docker run --rm --name "$BACKUP_CONTAINER" --label modelcheckup.temporary=upgrade-backup --user 0 --entrypoint tar -v "$VOLUME":/data:ro "$BACKUP_IMAGE" czf - -C / data > "$BACKUP_FILE"; then
    rm -f -- "$BACKUP_FILE"
    fail_and_rollback "数据卷备份失败"
  fi
  if [ ! -s "$BACKUP_FILE" ] || ! gzip -t "$BACKUP_FILE" || ! tar -tzf "$BACKUP_FILE" | grep '^data/' >/dev/null; then
    rm -f -- "$BACKUP_FILE"
    fail_and_rollback "数据卷备份校验失败"
  fi
  chmod 600 -- "$BACKUP_FILE"  # 备份含明文测试报告，只让当前用户可读
  ls -lh "$BACKUP_FILE"
else
  step "已显式设置 BACKUP=0，跳过备份"
fi

step "启动 $VERSION（同一数据卷，旧镜像保留用于回滚）"
if ! (cd "$PROJECT" && docker compose -p "$COMPOSE_PROJECT" up -d --no-build); then
  fail_and_rollback "新容器启动失败"
fi

step "等待健康检查并核对版本"
if ! wait_healthy "$HEALTH_ATTEMPTS"; then
  fail_and_rollback "新容器健康检查未通过"
fi
(cd "$PROJECT" && docker compose -p "$COMPOSE_PROJECT" ps)
STATUS_JSON="$(curl -fsS --noproxy '*' "http://127.0.0.1:$PORT/api/status" || true)"
echo "$STATUS_JSON"
case "$STATUS_JSON" in
  *"\"version\":\"$VERSION\""*) ;;
  *) fail_and_rollback "状态接口未返回目标版本 $VERSION" ;;
esac

echo
echo "成功：已运行 $VERSION。打开 http://127.0.0.1:$PORT ，用原来的口令解锁。"
[ -z "$BACKUP_FILE" ] || echo "一致性备份：$BACKUP_FILE"
[ -z "$OLD_IMAGE" ] || echo "旧镜像 $OLD_IMAGE 仍保留；确认新版可用后再单独清理。"