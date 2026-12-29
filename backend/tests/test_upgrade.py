"""仅在隔离副本上运行 Bash；PATH 白名单中没有真实 Docker 和 curl。"""
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import zipfile

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "upgrade_docker.sh"


def test_preflight_and_recovery_guards():
    source = SCRIPT.read_text(encoding="utf-8")
    stop_at = source.index('docker stop "$CONTAINER"')
    assert source.index('mkdir -p "$PROJECT/backups"') < stop_at
    assert source.index('chmod 600 -- "$BACKUP_FILE"') < stop_at < source.rindex('chmod 600 -- "$BACKUP_FILE"')
    assert source.index("trap finish EXIT") < source.index("PHASE=stopped") < stop_at
    assert 'docker port "$CONTAINER" 8789/tcp' in source and "--connect-timeout" in source and "--max-time" in source
    assert 'verify_service "$OLD_IMAGE"' in source and 'verify_service "$NEW_IMAGE"' in source
    assert 'NEW_PORT="${NEW_PORT:-$OLD_PORT}"' in source and '[ "$PORT" = "$expected_port" ]' in source
    assert "external: true" in source and '--volumes-from "$CONTAINER:ro"' in source
    assert "volume rm" not in source and "down -v" not in source and "tar -x" not in source


# 独立脚本模拟镜像、状态、实际端口及命令返回值；未知命令均令测试失败。
FAKE = r'''#!/bin/bash
set -eu
name="${0##*/}"
state="$(<"$HOME/state")"
image="local/model-bench:$state"
mapped=9173
if [[ -f "$HOME/mapped" ]]; then mapped="$(<"$HOME/mapped")"; fi
running=true
if [[ -f "$HOME/stopped" ]]; then running=false; fi
echo "$name $*" >> "$HOME/events"
if [[ $name = chmod ]]; then
  [[ $FAULT != preflight && ( $FAULT != permission || $running = true ) ]] || exit 1
  exit 0
fi
if [[ $name = curl ]]; then
  [[ $running = true && $* = *--max-time* && $* = *--connect-timeout* ]] || exit 1
  [[ $* = *"127.0.0.1:$mapped/api/status"* ]] || exit 1
  if [[ $FAULT = version && $state = 0.8.0 || $FAULT = rollback && $state = 0.7.2 ]]; then
    echo '{"version":"wrong", "meta":{"version":"0.8.0"}}'
  else
    printf '{"version": "%s"}\n' "$state"
  fi
  exit 0
fi
case "$1" in
  info|volume) ;;
  image)
    if [[ "$*" = *source-sha256* ]]; then
      if [[ ( $FAULT = stale || $FAULT = mismatch ) && ! -f "$HOME/rebuilt" ]]; then echo "old"; else
        sha256sum "$HOME/release/ModelCheckup-0.8.0-source.zip" | cut -d" " -f1
      fi
    else echo "sha-${3##*:}"; fi ;;
  inspect)
    case "$4" in
      *Config.Image*) echo "$image" ;;
      *compose.project*) echo synthetic ;;
      *compose.service*) echo model-bench ;;
      *Mounts*)
        if [[ $FAULT = volume && $state = 0.8.0 ]]; then echo foreign; else echo synthetic_model_bench_data; fi ;;
      *PortBindings*) echo 127.0.0.1:9173 ;;
      *State.Running*) echo "$running" ;;
      *Health.Status*)
        if [[ $state = 0.8.0 && ( $FAULT = health || $FAULT = rollback ) ]]; then echo unhealthy; else echo healthy; fi ;;
      *Image*) echo "sha-$state" ;;
      *) exit 91 ;;
    esac ;;
  port)
    if [[ $state = 0.8.0 && $FAULT = port ]]; then echo 0.0.0.0:9173
    elif [[ $state = 0.8.0 && $FAULT = wrong_port ]]; then echo 127.0.0.1:9180
    else echo "127.0.0.1:$mapped"; fi ;;
  ps) if [[ $running = true ]]; then echo synthetic-model-bench-1; fi ;;
  stop) : > "$HOME/stopped"; [[ $FAULT != stop ]] ;;
  start) rm -f "$HOME/stopped" ;;
  run)
    [[ $running = false && $* = *synthetic-model-bench-1:ro* && $FAULT != backup ]] || exit 1
    if [[ $FAULT = corrupt ]]; then echo invalid; else tar -czf - -C "$HOME" data; fi ;;
  compose)
    if [[ " $* " = *" build "* && $* = *CHECKUP_SOURCE_SHA256=* ]]; then : > "$HOME/rebuilt"; exit 0; fi
    if [[ " $* " = *" config --format json "* ]]; then
      echo '{"services":{"model-bench":{"environment":{"BENCH_PUBLIC_PORT":"9174"}}}}'
      exit 0
    fi
    [[ " $* " = *" config "* ]] && exit 0
    [[ " $* " = *" up "* && $CHECKUP_VOLUME = synthetic_model_bench_data ]] || exit 92
    echo "${BENCH_PORT:-8789}" > "$HOME/mapped"
    echo "${CHECKUP_IMAGE##*:}" > "$HOME/state"
    if [[ $CHECKUP_IMAGE = *:0.7.2 ]]; then [[ $BENCH_PORT = 9173 ]] || exit 93; fi
    if [[ $FAULT = switch && $CHECKUP_IMAGE = *:0.8.0 ]]; then exit 1; fi
    rm -f "$HOME/stopped" ;;
  *) exit 94 ;;
esac
'''


@pytest.mark.skipif(sys.platform != "linux", reason="Bash 故障注入在 Linux / WSL 隔离副本执行")
@pytest.mark.parametrize("fault", ["crlf", "same", "mismatch", "ok", "stale", "dotenv", "override", "preflight", "stop", "backup", "corrupt", "permission",
                                   "switch", "health", "volume", "port", "wrong_port", "version", "rollback"])
def test_upgrade_failure_paths(tmp_path, fault):
    commands = tmp_path / "bin"
    commands.mkdir()
    for tool in ("dirname", "date", "timeout", "grep", "gzip", "tar", "mkdir", "mktemp", "ls", "rm", "sleep", "sha256sum", "cut", "sort"):
        executable = shutil.which(tool)
        if not executable:
            pytest.skip(f"缺少 Linux 测试工具 {tool}")
        (commands / tool).symlink_to(executable)
    (commands / "python3").symlink_to(sys.executable)
    for name in ("docker", "curl", "chmod"):
        wrapper = commands / name
        wrapper.write_text(FAKE, encoding="utf-8")
        wrapper.chmod(0o700)
    for name in ("scripts", "release", "data", "backups"):
        (tmp_path / name).mkdir()
    script = tmp_path / "scripts" / SCRIPT.name
    shutil.copyfile(SCRIPT, script)
    with zipfile.ZipFile(tmp_path / "release" / "ModelCheckup-0.8.0-source.zip", "w") as bundle:
        bundle.writestr("compose.yml", "services: {}")
    (tmp_path / "Dockerfile").write_text("FROM node:24-alpine\n", encoding="utf-8")
    line_end = "\r\n" if fault == "crlf" else "\n"
    (tmp_path / "compose.yml").write_bytes(("    image: local/model-bench:0.8.0" + line_end).encode())
    (tmp_path / "data" / "bench.sqlite3").write_bytes(b"synthetic database")
    (tmp_path / "state").write_text("0.8.0" if fault in ("same", "mismatch") else "0.7.2", encoding="utf-8")
    saved = tmp_path / "backups" / "existing.tgz"
    saved.write_bytes(b"existing archive")
    env = {"PATH": str(commands), "HOME": str(tmp_path), "TMPDIR": str(tmp_path),
           "COMPOSE_PROJECT_NAME": "synthetic", "HEALTH_ATTEMPTS": "1", "FAULT": fault}
    if fault in ("dotenv", "override"):
        (tmp_path / ".env").write_text('export BENCH_PORT="9174"\n', encoding="utf-8")
    if fault in ("override", "wrong_port"):
        env["BENCH_PORT"] = "9175"
    result = subprocess.run(["/bin/bash", str(script), "0.8.0"], env=env, cwd=tmp_path,
                            capture_output=True, text=True, encoding="utf-8", timeout=15)
    events = (tmp_path / "events").read_text(encoding="utf-8")
    if fault in ("same", "mismatch"):
        assert result.returncode == int(fault == "mismatch"), result
        assert "docker stop " not in events and " build " not in events
        assert saved.read_bytes() == b"existing archive"
        return
    success = fault in ("ok", "crlf", "stale", "dotenv", "override")
    port = {"dotenv": 9174, "override": 9175}.get(fault, 9173)
    assert result.returncode == (0 if success else 2 if fault == "rollback" else 1), result
    assert saved.read_bytes() == b"existing archive"
    assert not list((tmp_path / ".tmp").iterdir())
    assert not (tmp_path / "stopped").exists()
    assert (tmp_path / "state").read_text(encoding="utf-8").strip() == ("0.8.0" if success else "0.7.2")
    assert (tmp_path / "rebuilt").exists() == (fault == "stale")
    if fault == "preflight":
        assert "docker stop " not in events
    else:
        assert "docker stop " in events and f"127.0.0.1:{port}/api/status" in events
        assert "127.0.0.1:9180/api/status" not in events
        if not success and fault != "rollback":
            assert "已恢复并核验旧服务" in result.stderr
    if fault in ("stop", "backup", "corrupt", "permission"):
        assert "docker start " in events and "--force-recreate" not in events
    archives = list((tmp_path / "backups").glob("data-*.tgz"))
    if fault in ("preflight", "stop", "backup", "corrupt"):
        assert not archives
    else:
        assert len(archives) == 1
        with tarfile.open(archives[0], "r:gz") as archive:
            assert archive.extractfile("data/bench.sqlite3").read() == b"synthetic database"
