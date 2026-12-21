#!/usr/bin/env bash
# 把 Docker 版模型检测升级到项目当前版本（默认读取 backend/pyproject.toml，也可传参指定，如 0.2.2）。
# 所有长期文件都留在项目文件夹：compose.yml 就用项目里的那份，可选备份写到 项目/backups/。
# 构建时临时把源码解压到 WSL 原生目录（比直接从 /mnt/d 构建快、也避开中文路径问题），结束后自动删除。
# 新镜像构建成功之后才会切换；构建失败时旧版本继续运行，数据不受影响。
#
# 用法（PowerShell / CMD）：
#   wsl -d Ubuntu -- bash "/mnt/<盘符>/<项目路径>/scripts/upgrade_docker.sh"
# 升级前顺便备份数据卷到 项目\backups\：
#   wsl -d Ubuntu -- env BACKUP=1 bash "/mnt/<盘符>/<项目路径>/scripts/upgrade_docker.sh"
# 构建时 pip/npm 下载依赖连不上网，可走宿主机代理（代理需允许局域网连接；拉取基础镜像不受它影响）：
#   wsl -d Ubuntu -- env BUILD_PROXY=http://host.docker.internal:7890 bash "/mnt/<盘符>/<项目路径>/scripts/upgrade_docker.sh"
set -euo pipefail

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION="${1:-$(grep -m1 '^version' "$PROJECT/backend/pyproject.toml" | cut -d'"' -f2)}"
SRC_ZIP="$PROJECT/release/ModelCheckup-$VERSION-source.zip"
NEW_IMAGE="local/model-bench:$VERSION"
CONTAINER="model-bench-model-bench-1"
VOLUME="model-bench_model_bench_data"
STAMP="$(date +%Y%m%d-%H%M%S)"

step() { printf '\n==> %s\n' "$1"; }

step "目标版本 $VERSION"
if ! docker info >/dev/null 2>&1; then
  echo "[失败] 在 WSL 里连不上 Docker。请先打开 Docker Desktop 等它显示 Engine running，"
  echo "并确认 Settings → Resources → WSL integration 里 Ubuntu 已勾选，然后重跑本脚本。数据没有任何改动。"
  exit 1
fi
[ -f "$SRC_ZIP" ] || { echo "找不到源码包：$SRC_ZIP（先运行 scripts/make_source.py）"; exit 1; }
grep -q "image: $NEW_IMAGE" "$PROJECT/compose.yml" || { echo "项目 compose.yml 里的镜像名不是 $NEW_IMAGE，已中止"; exit 1; }
docker volume inspect "$VOLUME" >/dev/null || { echo "找不到数据卷 $VOLUME，已中止，避免创建空库"; exit 1; }
OLD_IMAGE="$(docker inspect "$CONTAINER" --format '{{.Config.Image}}' 2>/dev/null || true)"
echo "当前容器镜像：${OLD_IMAGE:-（未找到容器）}"
if [ "$OLD_IMAGE" = "$NEW_IMAGE" ]; then echo "已经是 $NEW_IMAGE，无需升级"; exit 0; fi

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
    if [ $ok -ne 1 ]; then
      echo
      echo "[失败] 拉不下基础镜像 $base，旧版本 ${OLD_IMAGE:-} 仍在运行，数据未改动。"
      echo "拉取镜像由 Docker Desktop 负责，BUILD_PROXY 对它无效。请在 Docker Desktop："
      echo "  Settings → Resources → Proxies 打开 Manual proxy configuration，"
      echo "  HTTP/HTTPS 都填 http://127.0.0.1:7890（不通就改成 http://host.docker.internal:7890，并让代理允许局域网连接），"
      echo "  Apply & restart 后重跑本脚本。"
      exit 1
    fi
  done

  step "构建 $NEW_IMAGE（旧容器此时仍在运行）"
  mkdir -p "$PROJECT/.tmp"
  STAGE="$(mktemp -d -p "$PROJECT/.tmp" .modelcheckup-build.XXXXXXXX)"
  trap 'rm -rf "$STAGE"' EXIT
  python3 -m zipfile -e "$SRC_ZIP" "$STAGE"
  BUILD_ARGS=()
  if [ -n "${BUILD_PROXY:-}" ]; then
    echo "构建使用代理：$BUILD_PROXY"
    BUILD_ARGS=(--build-arg "HTTP_PROXY=$BUILD_PROXY" --build-arg "HTTPS_PROXY=$BUILD_PROXY" --build-arg "NO_PROXY=localhost,127.0.0.1")
  fi
  if ! (cd "$STAGE" && docker compose build "${BUILD_ARGS[@]}"); then
    echo
    echo "[失败] 构建没有完成，旧版本 ${OLD_IMAGE:-} 仍在运行，数据未改动。"
    echo "如果是 pip/npm 下载依赖超时，试试加 BUILD_PROXY 重跑（见脚本开头的用法）。"
    exit 1
  fi
fi

if [ -n "$OLD_IMAGE" ]; then
  step "停止旧容器"
  docker stop "$CONTAINER" >/dev/null
fi

if [ "${BACKUP:-0}" = "1" ]; then
  mkdir -p "$PROJECT/backups"
  OUT="$PROJECT/backups/data-$STAMP.tgz"
  step "备份数据卷到 $OUT"
  docker run --rm --user 0 --entrypoint tar -v "$VOLUME":/data:ro "$NEW_IMAGE" czf - -C / data > "$OUT"
  ls -lh "$OUT"
else
  step "跳过备份（需要时加 BACKUP=1）"
fi

step "启动 $VERSION（使用项目文件夹里的 compose.yml，同一数据卷）"
(cd "$PROJECT" && docker compose up -d --no-build)

step "等待健康检查"
status=starting
for i in $(seq 1 40); do
  status="$(docker inspect "$CONTAINER" --format '{{.State.Health.Status}}' 2>/dev/null || echo starting)"
  [ "$status" = "healthy" ] && break
  sleep 3
done
(cd "$PROJECT" && docker compose ps)
echo
STATUS_JSON="$(curl -fsS --noproxy '*' http://127.0.0.1:8789/api/status || true)"
echo "$STATUS_JSON"
case "$STATUS_JSON" in
  *"\"version\":\"$VERSION\""*) echo; echo "成功：已运行 $VERSION。打开 http://127.0.0.1:8789 ，用原来的口令解锁。" ;;
  *) echo; echo "[注意] 状态接口未返回 $VERSION（健康状态：$status），请把以上输出发给助手" ;;
esac
if [ -n "$OLD_IMAGE" ]; then
  echo "旧镜像 $OLD_IMAGE 仍保留；确认新版没问题后可删除：docker image rm $OLD_IMAGE"
fi
