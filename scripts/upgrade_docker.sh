#!/usr/bin/env bash
# 仅升级已存在的 Compose 服务。构建期间不停服；失败退出 1，恢复未通过核验退出 2。
# 可选：BUILD_PROXY、BACKUP=0、HEALTH_ATTEMPTS=40；隔离验证可设置 COMPOSE_PROJECT_NAME、
# MODELCHECKUP_CONTAINER、MODELCHECKUP_VOLUME 和 BENCH_PORT。永不自动解包覆盖数据卷。
set -euo pipefail
umask 077  # 备份含明文测试报告

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
cd "$PROJECT"
VERSION="${1:-$(grep -m1 '^version' "$PROJECT/backend/pyproject.toml" | cut -d'"' -f2)}"
SRC_ZIP="$PROJECT/release/ModelCheckup-$VERSION-source.zip"
NEW_IMAGE="local/model-bench:$VERSION"
COMPOSE_PROJECT="${COMPOSE_PROJECT_NAME:-model-bench}"
CONTAINER="${MODELCHECKUP_CONTAINER:-${COMPOSE_PROJECT}-model-bench-1}"
VOLUME="${MODELCHECKUP_VOLUME:-${COMPOSE_PROJECT}_model_bench_data}"
BACKUP="${BACKUP:-1}"
HEALTH_ATTEMPTS="${HEALTH_ATTEMPTS:-40}"
STAMP="$(date +%Y%m%d-%H%M%S)"
STAGE=""
BACKUP_FILE=""
BACKUP_VALID=0
PHASE="preflight"
PORT=""

step() { printf '\n==> %s\n' "$1"; }
fail() { echo "[失败] $1" >&2; exit 1; }
inspect_service() { timeout -k 3s 8s docker inspect "$CONTAINER" --format "$1"; }
mapped_port() { timeout -k 3s 8s docker port "$CONTAINER" 8789/tcp; }
volume_name() { inspect_service '{{range .Mounts}}{{if eq .Destination "/app/data"}}{{.Name}}{{end}}{{end}}'; }

# 升级和回滚都指向已核实的 external 卷；即使卷意外丢失也禁止 Compose 新建空卷。
compose_for() {
  local image="$1"
  shift
  CHECKUP_IMAGE="$image" CHECKUP_CONTAINER="$CONTAINER" CHECKUP_VOLUME="$VOLUME" \
    timeout -k 5s 180s docker compose -p "$COMPOSE_PROJECT" -f "$PROJECT/compose.yml" -f "$STAGE/upgrade.yml" "$@"
}

verify_service() {
  local image="$1" expected_id="$2" attempts="$3" expected_port="$4" status="starting" binding version="${1##*:}"
  local n
  for ((n=1; n<=attempts; n++)); do
    status="$(inspect_service '{{.State.Health.Status}}' 2>/dev/null || echo starting)"
    [ "$status" = "healthy" ] && break
    [ "$status" = "unhealthy" ] && break
    if (( n < attempts )); then sleep 3; fi
  done
  [ "$status" = "healthy" ] || { echo "容器健康状态：$status"; return 1; }
  [ "$(inspect_service '{{.Config.Image}}')" = "$image" ] && [ "$(inspect_service '{{.Image}}')" = "$expected_id" ] || {
    echo "镜像与预期不一致：$image"; return 1;
  }
  [ "$(volume_name)" = "$VOLUME" ] || { echo "数据卷与预期不一致：$VOLUME"; return 1; }
  binding="$(mapped_port)" || return 1
  [[ "$binding" =~ ^127\.0\.0\.1:([1-9][0-9]{0,4})$ ]] || { echo "无法确认本机实际映射端口"; return 1; }
  PORT="${BASH_REMATCH[1]}"
  [ "$PORT" = "$expected_port" ] || { echo "实际端口 $PORT 不符合预期端口 $expected_port"; return 1; }
  if ! curl -fsS --connect-timeout 2 --max-time 5 --noproxy '*' "http://127.0.0.1:$PORT/api/status" |
    python3 -B -c 'import json,sys; sys.exit(json.load(sys.stdin).get("version") != sys.argv[1])' "$version"; then
    echo "状态接口未返回预期版本 $version"; return 1
  fi
  echo "已核验：$image，卷 $VOLUME，端口 $PORT，状态 healthy。"
}

restore() {
  step "恢复旧服务 $OLD_IMAGE，不覆盖数据卷或备份"
  if [ "$PHASE" = "switch" ]; then
    BENCH_PORT="$OLD_PORT" compose_for "$OLD_IMAGE" up -d --no-build --pull never --no-deps --force-recreate model-bench || return 1
  elif [ "$(inspect_service '{{.State.Running}}')" != "true" ]; then
    # 备份、权限或停止命令失败时，仍是原容器，不删除重建。
    timeout -k 5s 90s docker start "$CONTAINER" >/dev/null || return 1
  fi
  verify_service "$OLD_IMAGE" "$OLD_ID" 40 "$OLD_PORT"
}

finish() {
  local rc=$?
  trap - EXIT
  trap '' INT TERM HUP
  set +e
  if [ "$rc" != 0 ] && [[ "$PHASE" = stopped || "$PHASE" = switch ]]; then
    if restore; then
      echo "本次升级未成功，已恢复并核验旧服务。" >&2
      rc=1
    else
      echo "[严重] 旧服务未能通过恢复核验；请人工检查 $CONTAINER，数据卷 $VOLUME 和旧镜像 $OLD_IMAGE 均未主动删除。" >&2
      rc=2
    fi
  fi
  if [ -n "$BACKUP_FILE" ] && [ "$BACKUP_VALID" = 0 ]; then rm -f -- "$BACKUP_FILE"; fi
  if [[ "$STAGE" = "$PROJECT/.tmp/.modelcheckup-upgrade."* ]]; then rm -rf -- "$STAGE"; fi
  exit "$rc"
}
trap finish EXIT
trap 'exit 1' INT TERM HUP

step "目标版本 $VERSION（Compose 项目 $COMPOSE_PROJECT）"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "版本号不正确"
[[ "$HEALTH_ATTEMPTS" =~ ^[1-9][0-9]{0,2}$ ]] || fail "HEALTH_ATTEMPTS 必须是 1–999 的整数"
[[ "$BACKUP" =~ ^[01]$ ]] || fail "BACKUP 只能是 0 或 1"
[ -f "$SRC_ZIP" ] || fail "找不到源码包：$SRC_ZIP（先运行 scripts/make_source.py）"
# Windows 工作区可能为 CRLF；只接受完整镜像行，避免误匹配相邻版本。
grep -Fqx -e "    image: $NEW_IMAGE" -e "    image: $NEW_IMAGE"$'\r' "$PROJECT/compose.yml" || fail "项目 compose.yml 里的镜像名不是 $NEW_IMAGE"
for tool in timeout curl python3 docker gzip tar sha256sum; do command -v "$tool" >/dev/null || fail "缺少 $tool"; done
docker info >/dev/null 2>&1 || fail "无法连接 Docker；尚未修改容器或数据。"
docker volume inspect "$VOLUME" >/dev/null || fail "找不到数据卷 $VOLUME，已中止，避免创建空库"
OLD_IMAGE="$(inspect_service '{{.Config.Image}}')" || fail "找不到旧容器，无法确保恢复。"
[[ "$OLD_IMAGE" =~ ^local/model-bench:[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "无法确认当前服务镜像及版本。"
[ "$(inspect_service '{{index .Config.Labels "com.docker.compose.project"}}')" = "$COMPOSE_PROJECT" ] || fail "当前容器不属于目标 Compose 项目"
[ "$(inspect_service '{{index .Config.Labels "com.docker.compose.service"}}')" = model-bench ] || fail "当前容器不是 model-bench 服务"
[ "$(volume_name)" = "$VOLUME" ] || fail "旧容器并未挂载指定数据卷 $VOLUME"
OLD_ID="$(inspect_service '{{.Image}}')"
[ -n "$OLD_ID" ] && [ "$(docker image inspect "$OLD_IMAGE" --format '{{.Id}}')" = "$OLD_ID" ] || fail "旧镜像丢失或标签已更改，无法保证回滚"
echo "当前容器镜像：$OLD_IMAGE"
SOURCE_SHA="$(sha256sum -- "$SRC_ZIP")"
SOURCE_SHA="${SOURCE_SHA%% *}"
[[ "$SOURCE_SHA" =~ ^[0-9a-f]{64}$ ]] || fail "无法读取源码包摘要"
source_label() { docker image inspect "$NEW_IMAGE" --format '{{index .Config.Labels "org.modelcheckup.source-sha256"}}'; }
if [ "$OLD_IMAGE" = "$NEW_IMAGE" ]; then
  [ "$(source_label)" = "$SOURCE_SHA" ] || fail "同版本镜像来源与源码包不一致，请使用新版本号；原服务未更改。"
  echo "已经是 $NEW_IMAGE，源码包摘要相同，无需升级"
  exit 0
fi
[ ! -L "$PROJECT/.tmp" ] || fail "临时目录不能是符号链接"
mkdir -p "$PROJECT/.tmp"
export TMPDIR="$PROJECT/.tmp"
STAGE="$(mktemp -d -p "$TMPDIR" .modelcheckup-upgrade.XXXXXXXX)"
printf '%s\n' 'services:' '  model-bench:' '    image: "${CHECKUP_IMAGE}"' '    container_name: "${CHECKUP_CONTAINER}"' \
  'volumes:' '  model_bench_data:' '    external: true' '    name: "${CHECKUP_VOLUME}"' > "$STAGE/upgrade.yml"
compose_for "$NEW_IMAGE" config --quiet || fail "升级配置无效"

if [ "$(source_label 2>/dev/null || true)" = "$SOURCE_SHA" ]; then
  step "已核对 $NEW_IMAGE 的源码包 SHA-256，复用同一构建"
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
  mkdir "$STAGE/source"
  python3 -B -m zipfile -e "$SRC_ZIP" "$STAGE/source"
  if [ "$(sha256sum -- "$SRC_ZIP" | cut -d" " -f1)" != "$SOURCE_SHA" ]; then fail "构建前源码包已变更"; fi
  BUILD_ARGS=(--build-arg "CHECKUP_SOURCE_SHA256=$SOURCE_SHA")
  if [ -n "${BUILD_PROXY:-}" ]; then
    echo "构建使用已配置的代理"
    BUILD_ARGS+=(--build-arg "HTTP_PROXY=$BUILD_PROXY" --build-arg "HTTPS_PROXY=$BUILD_PROXY" --build-arg "NO_PROXY=localhost,127.0.0.1")
  fi
  if ! (cd "$STAGE/source" && docker compose -p "modelcheckup-build-${STAMP}-$$" build "${BUILD_ARGS[@]}"); then
    echo "[失败] 构建未完成；旧容器保持运行，数据未改动。"
    exit 1
  fi
fi

[ "$(source_label)" = "$SOURCE_SHA" ] || fail "镜像与当前源码包摘要不一致，停止升级"
NEW_ID="$(docker image inspect "$NEW_IMAGE" --format '{{.Id}}')"
[ -n "$NEW_ID" ] || fail "找不到新镜像 $NEW_IMAGE"
[ "$(inspect_service '{{.Image}}')" = "$OLD_ID" ] && [ "$(volume_name)" = "$VOLUME" ] || fail "构建期间原服务发生了变化"
VOLUME_USERS="$(docker ps --filter volume="$VOLUME" --format '{{.Names}}')"
[[ -z "$VOLUME_USERS" || "$VOLUME_USERS" = "$CONTAINER" ]] || fail "数据卷正被其他容器使用"
RUNNING="$(inspect_service '{{.State.Running}}')"
if [ "$RUNNING" = true ]; then
  OLD_BINDING="$(mapped_port)"
else
  OLD_BINDING="$(inspect_service '{{range (index .HostConfig.PortBindings "8789/tcp")}}{{.HostIp}}:{{.HostPort}}{{end}}')"
fi
[[ "$OLD_BINDING" =~ ^127\.0\.0\.1:([1-9][0-9]{0,4})$ ]] || fail "无法确认原服务的本机映射端口"
OLD_PORT="${BASH_REMATCH[1]}"
# 未显式指定端口时继承旧服务实际端口，不能回落到 Compose 默认值。
# .env 交给 Compose 展开，不 source 用户文件，也不向终端输出任何其他环境变量。
NEW_PORT="${BENCH_PORT:-}"
if [ -z "$NEW_PORT" ] && [ -f "$PROJECT/.env" ] &&
   grep -Eq '^[[:space:]]*(export[[:space:]]+)?BENCH_PORT[[:space:]]*=' "$PROJECT/.env"; then
  NEW_PORT="$(unset BENCH_PORT; compose_for "$NEW_IMAGE" config --format json |
    python3 -B -c 'import json,sys; print(json.load(sys.stdin)["services"]["model-bench"]["environment"]["BENCH_PUBLIC_PORT"])')"
fi
NEW_PORT="${NEW_PORT:-$OLD_PORT}"
[[ "$NEW_PORT" =~ ^[1-9][0-9]{0,4}$ ]] && (( NEW_PORT <= 65535 )) || fail "升级目标端口无效"
BENCH_PORT="$NEW_PORT" compose_for "$NEW_IMAGE" config --quiet || fail "新服务端口配置无效"
BENCH_PORT="$OLD_PORT" compose_for "$OLD_IMAGE" config --quiet || fail "回滚配置无效"

if [ "$BACKUP" = 1 ]; then
  step "预检备份目录、文件写入与权限"
  [ ! -L "$PROJECT/backups" ] || fail "备份目录不能是符号链接"
  mkdir -p "$PROJECT/backups"
  BACKUP_FILE="$(mktemp -p "$PROJECT/backups" "data-$STAMP-XXXXXXXX.tgz")"
  printf 'test\n' > "$BACKUP_FILE"
  chmod 600 -- "$BACKUP_FILE"
fi

[ "$(inspect_service '{{.State.Running}}')" = "$RUNNING" ] || fail "备份预检期间旧服务状态发生变化"
if [ "$RUNNING" = true ]; then
  step "停止旧容器，保证备份与切换期间没有写入"
  PHASE=stopped  # stop 可能已生效却返回非零；先装好恢复保护。
  timeout -k 5s 120s docker stop "$CONTAINER" >/dev/null
fi
[ "$(inspect_service '{{.State.Running}}')" = false ] || fail "旧服务未停止"
VOLUME_USERS="$(timeout -k 3s 8s docker ps --filter volume="$VOLUME" --format '{{.Names}}')"
[ -z "$VOLUME_USERS" ] || fail "数据卷仍有写入者，无法安全切换"

if [ "$BACKUP" = 1 ]; then
  step "一致性备份数据卷到 $BACKUP_FILE"
  docker run --rm --pull never --name "modelcheckup-backup-${STAMP}-$$" --label modelcheckup.temporary=upgrade-backup \
    --network none --user 0 --entrypoint tar --volumes-from "$CONTAINER:ro" "$OLD_IMAGE" \
    czf - -C /app data > "$BACKUP_FILE" || fail "数据卷备份失败"
  gzip -t "$BACKUP_FILE" || fail "备份压缩文件校验失败"
  tar -tzf "$BACKUP_FILE" | grep -Fx 'data/bench.sqlite3' >/dev/null || fail "备份缺少数据库或目录不完整"
  BACKUP_VALID=1
  chmod 600 -- "$BACKUP_FILE"
  ls -lh "$BACKUP_FILE"
else
  step "已显式设置 BACKUP=0，跳过备份"
fi

step "启动 $VERSION（同一数据卷，旧镜像保留用于回滚）"
PHASE=switch
BENCH_PORT="$NEW_PORT" compose_for "$NEW_IMAGE" up -d --no-build --pull never --no-deps model-bench || fail "新容器启动失败"
step "等待健康检查并核对实际映射端口、镜像、卷和版本"
verify_service "$NEW_IMAGE" "$NEW_ID" "$HEALTH_ATTEMPTS" "$NEW_PORT" || fail "新服务未通过核验"
PHASE=complete

echo "成功：已运行 $VERSION。打开 http://127.0.0.1:$PORT ，用原来的口令解锁。"
[ -z "$BACKUP_FILE" ] || echo "一致性备份：$BACKUP_FILE"
echo "旧镜像 $OLD_IMAGE 仍保留；确认新版可用后再单独清理。"
