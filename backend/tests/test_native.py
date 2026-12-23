"""Windows 免安装启动器的直接单元测试，仅操作合成目录与端口。"""
import contextlib
import io
import json
import logging
import socket
import sys

import pytest

from app import native
from app.diagnostics import LOGGER_NAME, configure_diagnostics, log_internal_error


def test_default_data_dir_override_writable_and_fallback(monkeypatch, tmp_path):
    override = tmp_path / "override"
    monkeypatch.setenv("BENCH_DATA_DIR", str(override))
    assert native.default_data_dir() == override.resolve()

    monkeypatch.delenv("BENCH_DATA_DIR")
    portable, fallback = tmp_path / "portable", tmp_path / "fallback"
    monkeypatch.setattr(native, "portable_data_dir", lambda: portable)
    monkeypatch.setattr(native, "legacy_data_dir", lambda: fallback)
    migrated = []
    monkeypatch.setattr(native, "_migrate_legacy", lambda target: migrated.append(target))
    monkeypatch.setattr(native, "_writable", lambda target: True)
    assert native.default_data_dir() == portable
    assert migrated == [portable]
    monkeypatch.setattr(native, "_writable", lambda target: False)
    assert native.default_data_dir() == fallback
    assert migrated == [portable]


def test_legacy_migration_copies_atomically_and_never_moves(monkeypatch, tmp_path):
    legacy, target = tmp_path / "legacy", tmp_path / "portable"
    (legacy / "nested").mkdir(parents=True)
    target.mkdir()
    (legacy / "bench.sqlite3").write_bytes(b"synthetic-database")
    (legacy / "nested" / "manifest.json").write_text('{"ok":true}', encoding="utf-8")
    (legacy / native.LOCK_NAME).write_bytes(b"lock")
    monkeypatch.setattr(native, "legacy_data_dir", lambda: legacy)
    native._migrate_legacy(target)
    assert (target / "bench.sqlite3").read_bytes() == b"synthetic-database"
    assert (target / "nested" / "manifest.json").is_file()
    assert not (target / native.LOCK_NAME).exists()
    assert not list(target.glob(".migrating-*"))
    assert (legacy / "bench.sqlite3").read_bytes() == b"synthetic-database"
    # 目标已有数据库时不覆盖现有数据。
    (legacy / "bench.sqlite3").write_bytes(b"changed")
    native._migrate_legacy(target)
    assert (target / "bench.sqlite3").read_bytes() == b"synthetic-database"


def test_data_directory_lock_blocks_second_instance_and_releases(tmp_path):
    with native.DataDirectoryLock(tmp_path):
        with pytest.raises(native.AlreadyRunning):
            with native.DataDirectoryLock(tmp_path):
                pass
    with native.DataDirectoryLock(tmp_path):
        assert (tmp_path / native.LOCK_NAME).exists()


def test_saved_port_validation_and_failed_replace_preserves_old(monkeypatch, tmp_path):
    assert native.read_saved_port(tmp_path) == native.DEFAULT_PORT
    native.write_saved_port(tmp_path, 8790)
    assert native.read_saved_port(tmp_path) == 8790
    monkeypatch.setattr(native.os, "replace", lambda *args: (_ for _ in ()).throw(OSError("synthetic replace failure")))
    with pytest.raises(OSError):
        native.write_saved_port(tmp_path, 8791)
    monkeypatch.undo()
    assert native.read_saved_port(tmp_path) == 8790
    assert not list(tmp_path.glob(".native-*.tmp"))
    (tmp_path / native.CONFIG_NAME).write_text("not-json", encoding="utf-8")
    with pytest.raises(native.NativeError):
        native.read_saved_port(tmp_path)


def test_port_occupancy_fallback_and_explicit_failure():
    probe = socket.socket()
    probe.bind((native.HOST, 0))
    port = probe.getsockname()[1]
    probe.close()
    occupied = native.bind_port(port)
    selected = None
    try:
        with pytest.raises(native.NativeError):
            native.select_listener(port, explicit=True)
        selected = native.select_listener(port, explicit=False)
        assert selected.getsockname()[0] == native.HOST
        assert selected.getsockname()[1] != port
    finally:
        if selected is not None:
            selected.close()
        occupied.close()


def test_native_control_restart_handoff():
    class Server:
        should_exit = False

    server = Server()
    control = native.NativeControl()
    control.attach(server, 8790)
    control.mark_ready(server)
    probe = socket.socket(); probe.bind((native.HOST, 0)); new_port = probe.getsockname()[1]; probe.close()
    assert control.prepare_port_change(new_port) == native.local_url(new_port)
    control.restart()
    assert server.should_exit is True
    control.detach(server)
    pending = control.take_restart()
    assert pending is not None and pending.getsockname()[1] == new_port
    pending.close(); control.close()


def test_port_switch_failure_recovers_previous_listener(monkeypatch, tmp_path):
    def listener():
        probe = socket.socket(); probe.bind((native.HOST, 0)); port = probe.getsockname()[1]; probe.close()
        return native.bind_port(port)

    old, new = listener(), listener()
    old_port, new_port = old.getsockname()[1], new.getsockname()[1]
    control = native.NativeControl()
    calls = []

    def fake_serve_once(current, data_dir, current_control, no_browser):
        port = current.getsockname()[1]
        calls.append(port)
        if len(calls) == 1:
            current.close()
            current_control._server = None
            current_control._pending = new
            current_control._restart_requested = True
            return
        if len(calls) == 2:
            raise native.StartupError("synthetic new-port startup failure")
        current_control.close()

    monkeypatch.setattr(native, "_serve_once", fake_serve_once)
    native.run_servers(old, tmp_path, control, True)
    assert calls == [old_port, new_port, old_port]
    assert control.closing is True


def test_windowed_launcher_redirects_stderr_before_diagnostics(monkeypatch, tmp_path):
    stream = io.StringIO()
    events = []
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    def fake_open_log(data_dir, early=""):
        events.append("log")
        sys.stdout = sys.stderr = stream
        return tmp_path / "modelcheckup.log"

    class Lock:
        def __init__(self, data_dir): pass
        def __enter__(self): return self
        def __exit__(self, *args): return False

    class Listener:
        def getsockname(self): return (native.HOST, 8790)
        def close(self): pass

    @contextlib.contextmanager
    def shutdown(control, finished):
        yield

    def serve(listener, data_dir, control, no_browser):
        events.append("serve")
        assert sys.stderr is stream
        configure_diagnostics(stream=sys.stderr)
        try:
            raise RuntimeError("sk-windowed-secret Cookie=private full-answer")
        except RuntimeError as error:
            log_internal_error("合成异常", error, run_id="safe-id")
        listener.close()

    monkeypatch.setattr(native, "_open_log", fake_open_log)
    monkeypatch.setattr(native, "DataDirectoryLock", Lock)
    monkeypatch.setattr(native, "console_shutdown", shutdown)
    monkeypatch.setattr(native, "select_listener", lambda *args, **kwargs: Listener())
    monkeypatch.setattr(native, "run_servers", serve)
    logger = logging.getLogger(LOGGER_NAME)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
    try:
        assert native.main(["--data-dir", str(tmp_path), "--no-browser"]) == 0
        assert events == ["log", "serve"]
        output = stream.getvalue()
        assert "合成异常" in output and "RuntimeError" in output and "safe-id" in output
        assert "sk-windowed-secret" not in output and "Cookie=private" not in output and "full-answer" not in output
    finally:
        for handler in list(logger.handlers):
            logger.removeHandler(handler)


def test_open_log_rotates_existing_file_and_restores_streams(tmp_path):
    tmp_path.mkdir(exist_ok=True)
    logs = tmp_path / "logs"
    logs.mkdir(exist_ok=True)
    path = logs / native.LOG_NAME
    path.write_text("x" * (native.LOG_LIMIT + 1), encoding="utf-8")
    (logs / (native.LOG_NAME + ".1")).write_text("previous", encoding="utf-8")
    original_stdout, original_stderr = sys.stdout, sys.stderr
    handle = None
    try:
        path = native._open_log(tmp_path, early="early-startup")
        handle = sys.stdout
        assert path.name == "modelcheckup.log"
        assert (logs / (native.LOG_NAME + ".1")).stat().st_size == native.LOG_LIMIT + 1
        assert sys.stdout is handle and sys.stderr is handle
        handle.flush()
        assert "early-startup" in path.read_text(encoding="utf-8")
    finally:
        if handle is not None:
            handle.close()
        sys.stdout, sys.stderr = original_stdout, original_stderr
