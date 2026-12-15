#!/usr/bin/env bash
# 只读检查：Docker 里装了什么、端口、数据卷位置、可清理的垃圾。不修改任何东西。
# 用法：wsl -d Ubuntu -- bash "/mnt/<盘符>/<项目路径>/scripts/docker_status.sh"
set -u
docker info >/dev/null 2>&1 || { echo "[失败] WSL 里连不上 Docker，请先打开 Docker Desktop"; exit 1; }
h() { printf '\n===== %s =====\n' "$1"; }

h "容器（含已停止）"
docker ps -a --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}'

h "镜像"
docker image ls --format 'table {{.Repository}}:{{.Tag}}\t{{.ID}}\t{{.Size}}\t{{.CreatedSince}}'

h "悬空镜像（<none>，可清理）"
docker image ls -f dangling=true --format '{{.ID}} {{.Size}} {{.CreatedSince}}' | sed 's/^/  /'
[ -z "$(docker image ls -q -f dangling=true)" ] && echo "  无"

h "数据卷及被谁使用"
for v in $(docker volume ls -q); do
  users="$(docker ps -a --filter volume="$v" --format '{{.Names}}' | paste -sd, -)"
  mp="$(docker volume inspect "$v" --format '{{.Mountpoint}}')"
  echo "  $v  ->  ${users:-【未被任何容器使用】}"
  echo "      位置：$mp"
done

h "模型检测数据卷内容"
# 用当前正在运行的模型检测镜像来读数据卷（不写死版本号）
img="$(docker ps --filter name=model-bench --format '{{.Image}}' | head -n1)"
[ -n "$img" ] || img="$(docker images local/model-bench --format '{{.Repository}}:{{.Tag}}' | head -n1)"
if [ -n "$img" ]; then
  docker run --rm --entrypoint sh -v model-bench_model_bench_data:/data:ro "$img" \
    -c 'du -sh /data; ls -la /data' 2>/dev/null || echo "  无法读取（数据卷不存在）"
else
  echo "  无法读取（没有模型检测镜像）"
fi

h "Docker 磁盘占用（RECLAIMABLE = 可回收）"
docker system df

h "Docker 数据实际存放位置"
echo "  Docker 根目录（Docker Desktop 虚拟磁盘内）：$(docker info --format '{{.DockerRootDir}}')"
for d in /mnt/c/Users/*/AppData/Local/Docker/wsl; do
  [ -d "$d" ] && find "$d" -maxdepth 3 -name '*.vhdx' -exec ls -lh {} \; 2>/dev/null | awk '{print "  虚拟磁盘文件："$NF"  "$5}'
done

h "网络（非默认）"
docker network ls --format '{{.Name}}\t{{.Driver}}' | grep -vE '^(bridge|host|none)\b' | sed 's/^/  /' || true

h "WSL 主目录里的模型检测残留"
ls -d "$HOME"/modelcheckup-* "$HOME"/.modelcheckup-build.* "$HOME"/modelbench-backup 2>/dev/null | sed 's/^/  /' || true
[ -z "$(ls -d "$HOME"/modelcheckup-* "$HOME"/.modelcheckup-build.* "$HOME"/modelbench-backup 2>/dev/null)" ] && echo "  无"

h "模型检测状态"
curl -fsS --noproxy '*' http://127.0.0.1:8789/api/status; echo
