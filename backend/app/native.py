"""Single-process, loopback-only launcher for the portable desktop bundle."""
from __future__ import annotations

import argparse
import errno
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import webbrowser
from contextlib import closing, contextmanager
from typing import Any

DEFAULT_PORT = 8789
MIN_PORT = 1024
MAX_PORT = 65535
PORT_ATTEMPTS = 20
HOST = "127.0.0.1"
CONFIG_NAME = "native.json"
LOCK_NAME = "native.lock"
LOG_NAME = "modelcheckup.log"
LOG_LIMIT = 1024 * 1024
# 无控制台（PyInstaller console=False）运行时为 True：输出写入 data/logs，错误用弹窗提示。
WINDOWED = False


class NativeError(ValueError):
    """A user-visible launcher error (also usable by the HTTP error handler)."""


class StartupError(NativeError):
    """The new server never reached the ready/committed state."""


class AlreadyRunning(NativeError):
    """Another launcher already holds this data directory."""


def validate_port(port: int) -> int:
    if type(port) is not int or not MIN_PORT <= port <= MAX_PORT:
        raise NativeError(f"端口必须是 {MIN_PORT}..{MAX_PORT} 之间的整数")
    return port


def local_url(port: int) -> str:
    return f"http://{HOST}:{validate_port(port)}"


PORTABLE_DIR_NAME = "data"


def legacy_data_dir() -> Path:
    """Pre-0.2.1 location (per-user AppData); kept only for one-time migration/fallback."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return (base / "ModelCheckup").expanduser().resolve()


def portable_data_dir() -> Path:
    """<ModelCheckup.exe 所在文件夹>/data；源码运行时沿用项目根目录的 .data（已被 .gitignore 排除）。"""
    if getattr(sys, "frozen", False):
        return (Path(sys.executable).resolve().parent / PORTABLE_DIR_NAME).resolve()
    return (Path(__file__).resolve().parents[2] / ".data").resolve()


def _writable(directory: Path) -> bool:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        fd, probe = tempfile.mkstemp(prefix=".write-test-", dir=directory)
        os.close(fd)
        os.unlink(probe)
        return True
    except OSError:
        return False


def _check_library_tables(connection: sqlite3.Connection) -> None:
    for query in ("SELECT key, value FROM meta", "SELECT id FROM profiles", "SELECT id, document FROM runs"):
        connection.execute(query + " LIMIT 0")


def _existing_library_has_data(database: Path, label: str) -> bool | None:
    """不存在返回 None，只有表结构有效、无用户记录的库才返回 False。"""
    try:
        size = database.stat().st_size
    except FileNotFoundError:
        return None
    if not size:
        raise NativeError(f"{label}数据库是空文件：{database}。已停止启动，不会创建空库。")
    try:
        # 只读事务内检查同一份快照，不能用会忽略未合并 WAL 的 immutable。
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
            connection.execute("BEGIN")
            _check_library_tables(connection)
            tables = ["meta", "profiles", "runs"]
            # 旧版没有计划表；新版的报告索引可重建，不能作为用户数据的依据。
            if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schedules'").fetchone():
                tables.append("schedules")
            return any(connection.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() for table in tables)
    except sqlite3.Error as exc:
        raise NativeError(f"{label}数据库缺少必要表或无法读取：{database}。已停止启动，不会创建空库。") from exc


def _validate_migration(database: Path) -> None:
    # 只打开副本，连同复制过来的 WAL 做恢复和检查；mode=rw 禁止误建空文件。
    connection = sqlite3.connect(database.as_uri() + "?mode=rw", uri=True)
    try:
        connection.execute("PRAGMA temp_store=MEMORY")
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise NativeError("旧数据库未通过完整性检查")
        _check_library_tables(connection)
    finally:
        connection.close()


def _migrate_legacy(target: Path) -> None:
    """在同一文件系统上暂存完整目录，校验通过后只切换一次；失败时禁止初始化新库。"""
    existing = target / "bench.sqlite3"
    has_data = _existing_library_has_data(existing, "便携")
    if has_data:
        return  # 已在使用便携库，旧库即使损坏或不可用也不影响启动。
    legacy = legacy_data_dir()
    if legacy == target:
        return
    source = legacy / "bench.sqlite3"
    if has_data is False:
        if _existing_library_has_data(source, "旧"):
            raise NativeError(
                f"便携数据库只有空表：{existing}\n旧数据库仍有用户数据：{source}\n"
                "已停止启动，不会创建空库或覆盖任一数据库。请先备份两个目录，再确认要使用的数据目录。"
            )
        return

    def ignore_transient(directory, names):
        ignored = {LOCK_NAME, "bench.sqlite3-shm"} if Path(directory) == legacy else set()
        for name in set(names) - ignored:
            item = Path(directory) / name
            if item.is_symlink() or (os.name == "nt" and item.is_junction()):
                raise NativeError("旧数据目录含链接，无法安全自动迁移")
        return ignored

    try:
        try:
            source.stat()
        except FileNotFoundError:
            return
        if legacy in target.parents or target in legacy.parents:
            raise NativeError("新旧数据目录不能互相包含")
        with DataDirectoryLock(legacy):
            if target.exists() and any(target.iterdir()):
                raise NativeError("目标目录已有文件，请先备份并移至空目录后重试")
            with tempfile.TemporaryDirectory(prefix=".migrating-", dir=target.parent) as temp:
                staged = Path(temp) / "data"
                shutil.copytree(legacy, staged, copy_function=shutil.copy, ignore=ignore_transient)
                _validate_migration(staged / "bench.sqlite3")
                # Windows 不能用目录替换已存在的目录；rmdir 只会移除仍为空的写入探测目录。
                if target.exists():
                    target.rmdir()
                os.replace(staged, target)
    except (OSError, sqlite3.Error, NativeError) as exc:
        raise NativeError(f"迁移失败，已停止启动，不会创建空库。旧数据保留在 {legacy}。\n请关闭旧程序并检查目录权限、剩余空间和数据库后重试。\n{exc}") from exc
    print(f"已将旧数据从 {legacy} 复制到 {target}（原目录保留，确认无误后可自行删除）。", flush=True)


def default_data_dir() -> Path:
    """便携布局：数据放在程序所在文件夹的 data 子目录，与解压目录在一起。

    仅当程序目录不可写（例如解压到 Program Files）时，才退回到用户 AppData 目录。
    """
    override = os.environ.get("BENCH_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    portable = portable_data_dir()
    if _writable(portable):
        _migrate_legacy(portable)
        return portable
    if (portable / "bench.sqlite3").exists():
        raise NativeError(f"已有数据库的便携目录不可写，请检查权限后重试；不会切换到空库：{portable}")
    fallback = legacy_data_dir()
    print(f"[提示] 程序目录不可写，数据改存到 {fallback}。把程序解压到普通文件夹（如 D:\\Tools）即可与程序放在一起。", flush=True)
    return fallback


class DataDirectoryLock:
    """Keep the lock file, not its contents, locked for the entire launcher loop.

    Never unlink it: unlinking a lock file lets another process lock a different
    inode while a previous process still owns the original one.
    """

    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / LOCK_NAME
        self._file: Any = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self.path.open("a+b")
        try:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            handle.close()
            raise AlreadyRunning(
                f"无法锁定数据目录 {self.path.parent}：可能已有实例正在使用它。"
                "不会打开已有端口或终止其他进程。"
            ) from exc
        self._file = handle
        return self

    def __exit__(self, *_):
        handle, self._file = self._file, None
        if handle is None:
            return
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        finally:
            handle.close()


def read_saved_port(data_dir: Path) -> int:
    path = Path(data_dir) / CONFIG_NAME
    try:
        with path.open("r", encoding="utf-8") as handle:
            document = json.loads(handle.read(4097))
        if not isinstance(document, dict):
            raise NativeError("配置必须是 JSON 对象")
        return validate_port(document["port"])
    except FileNotFoundError:
        return DEFAULT_PORT
    except (OSError, ValueError, KeyError) as exc:
        raise NativeError(f"无法读取有效端口配置 {path}；请修正配置或用 --port 指定端口。") from exc


def write_saved_port(data_dir: Path, port: int) -> None:
    """Replace only after fsync; a failed write leaves the previous file intact."""
    validate_port(port)
    data_dir = Path(data_dir)
    fd, filename = tempfile.mkstemp(prefix=".native-", suffix=".tmp", dir=data_dir)
    temporary = Path(filename)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump({"port": port}, handle)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, data_dir / CONFIG_NAME)
    finally:
        temporary.unlink(missing_ok=True)


def bind_port(port: int) -> socket.socket:
    """Reserve and listen on IPv4 loopback; never probe a possibly foreign HTTP app."""
    validate_port(port)
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt":
            # SO_REUSEADDR on Windows can let a second process steal the port.
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((HOST, port))
        listener.listen(128)
        listener.setblocking(False)
        return listener
    except BaseException:
        listener.close()
        raise


def select_listener(port: int, *, explicit: bool) -> socket.socket:
    validate_port(port)
    count = 1 if explicit else PORT_ATTEMPTS
    direction = 1 if port + count - 1 <= MAX_PORT else -1
    last_error = None
    for offset in range(count):
        candidate = port + direction * offset
        try:
            listener = bind_port(candidate)
        except OSError as exc:
            last_error = exc
            if explicit:
                raise NativeError(f"指定端口 {port} 被占用或不可绑定，请使用其他 --port。") from exc
            if exc.errno not in {errno.EADDRINUSE, errno.EACCES, 10048, 10013}:
                raise NativeError(f"无法绑定本地端口 {candidate}：{exc}") from exc
            print(f"[端口] {candidate} 被占用或不可绑定，尝试附近端口；不会打开该端口的其他应用。", flush=True)
            continue
        if candidate != port:
            print(f"[端口] 已独占预留本地端口 {candidate}。", flush=True)
        return listener
    raise NativeError(f"附近 {count} 个端口均不可用，请使用 --port 指定其他端口。") from last_error


class NativeControl:
    """The settings route prepares a change; its BackgroundTask calls restart().

    The HTTP layer owns its maintenance/in-flight-job lock. This lock protects
    launcher state across the event loop, BackgroundTasks and console handler.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._server: Any = None
        self._port: int | None = None
        self._ready = False
        self._pending: socket.socket | None = None
        self._restart_requested = False
        self._closing = False

    @property
    def closing(self) -> bool:
        with self._lock:
            return self._closing

    def attach(self, server: Any, port: int) -> None:
        with self._lock:
            self._server, self._port, self._ready = server, port, False
            if self._closing:
                server.should_exit = True

    def mark_ready(self, server: Any) -> None:
        with self._lock:
            if self._server is server and not self._closing:
                self._ready = True

    def detach(self, server: Any) -> None:
        with self._lock:
            if self._server is server:
                self._server, self._ready = None, False

    def prepare_port_change(self, port: int) -> str:
        validate_port(port)
        with self._lock:
            if self._pending is not None or self._restart_requested:
                raise NativeError("已有端口切换正在准备或执行，请稍后重试")
            if self._closing or not self._ready or self._server is None or self._server.should_exit:
                raise NativeError("本地服务尚未就绪或正在退出，不能切换端口")
            if port == self._port:
                raise NativeError("端口未变化")
            try:
                self._pending = bind_port(port)
            except OSError as exc:
                raise NativeError(f"端口 {port} 被占用或不可绑定，请选择其他端口") from exc
            return local_url(port)

    def restart(self) -> None:
        with self._lock:
            if self._closing or self._pending is None or self._server is None:
                return
            self._restart_requested = True
            self._server.should_exit = True

    def take_restart(self) -> socket.socket | None:
        """Only the launcher, after server.run/lifespan shutdown, may take ownership."""
        with self._lock:
            if self._server is not None:
                raise RuntimeError("旧服务尚未结束，不能接管预留端口")
            if self._closing or not self._restart_requested:
                return None
            listener, self._pending = self._pending, None
            self._restart_requested = False
            return listener

    def close(self) -> None:
        with self._lock:
            self._closing = True
            if self._server is not None:
                self._server.should_exit = True
            if self._pending is not None:
                self._pending.close()
                self._pending = None
            self._restart_requested = False


def make_settings(data_dir: Path, port: int, control: NativeControl):
    from .config import ROOT, Settings

    validate_port(port)
    return Settings(
        data_dir=Path(data_dir),
        dist_dir=ROOT / "frontend" / "dist",
        runtime_mode="native",
        listen_port=port,
        public_port=port,
        native_control=control,
        allowed_hosts=["127.0.0.1", "localhost"],
        allowed_origins=[local_url(port), f"http://localhost:{port}"],
    )


def _open_browser(url: str) -> None:
    # Launching a platform browser must not block the ASGI loop or port shutdown.
    def open_page():
        try:
            if not webbrowser.open(url, new=2):
                print(f"未能自动打开浏览器，请手动访问 {url}", flush=True)
        except Exception as exc:
            print(f"浏览器启动失败（{exc}），请手动访问 {url}", flush=True)

    threading.Thread(target=open_page, name="native-browser", daemon=True).start()


def _serve_once(listener: socket.socket, data_dir: Path, control: NativeControl, no_browser: bool) -> None:
    """Return only after this server's lifespan has finished. Never use HTTP probes."""
    ready = False
    ready_error: Exception | None = None
    server = app = None
    port = listener.getsockname()[1]
    try:
        import uvicorn
        from .main import create_app

        app = create_app(make_settings(data_dir, port, control))

        async def on_tick():
            nonlocal ready, ready_error
            # Uvicorn calls callback_notify from its main loop, after startup.
            if ready or ready_error is not None or not server.started or server.should_exit or control.closing:
                return
            try:
                write_saved_port(data_dir, port)
            except Exception as exc:
                ready_error = exc
                server.should_exit = True
                return
            ready = True
            control.mark_ready(server)
            print(f"ModelCheckup 已启动：{local_url(port)}", flush=True)
            if WINDOWED:
                print(f"数据目录：{data_dir}\n已在后台运行；在网页「设置 → 服务端口 → 退出程序」中关闭。", flush=True)
            else:
                print(f"数据目录：{data_dir}\n按 Ctrl+C 安全退出；关闭控制台也会尝试保存并退出。", flush=True)
            if not no_browser:
                _open_browser(local_url(port))

        config = uvicorn.Config(
            app, host=HOST, port=port, workers=1, http="h11", loop="asyncio",
            ws="none", lifespan="on", access_log=False, proxy_headers=False,
            timeout_graceful_shutdown=3, callback_notify=on_tick, timeout_notify=1,
        )
        server = uvicorn.Server(config)
        control.attach(server, port)
        server.run(sockets=[listener])
        if control.closing:
            return
        if ready_error is not None:
            raise StartupError(f"端口 {port} 已监听但无法保存端口配置：{ready_error}")
        if not ready:
            raise StartupError(f"端口 {port} 的服务启动失败，未保存配置或打开浏览器")
        if getattr(server.lifespan, "shutdown_failed", False):
            raise NativeError("服务未能完整关闭；为保护数据，不继续切换端口")
    except KeyboardInterrupt:
        raise
    except (Exception, SystemExit) as exc:
        error_type = NativeError if ready else StartupError
        raise error_type(f"本地服务在端口 {port} 运行失败：{exc}") from exc
    finally:
        if server is not None:
            control.detach(server)
        listener.close()
        # Also cover Config.load/startup errors that occur before lifespan starts.
        # Normal shutdown has already awaited runner.shutdown via the lifespan.
        if app is not None:
            app.state.vault.sessions.clear()
            app.state.storage.close()


def run_servers(listener: socket.socket, data_dir: Path, control: NativeControl, no_browser: bool) -> None:
    previous_port: int | None = None
    try:
        while not control.closing:
            current_port = listener.getsockname()[1]
            try:
                _serve_once(listener, data_dir, control, no_browser)
            except StartupError as exc:
                if control.closing:
                    return
                if previous_port is None:
                    raise
                print(f"[错误] {exc}\n新端口启动失败，尝试恢复旧端口 {previous_port}；配置未更新。", flush=True)
                listener.close()
                try:
                    listener = bind_port(previous_port)
                except OSError as bind_error:
                    raise NativeError(
                        f"恢复端口 {previous_port} 失败：{bind_error}。程序退出，不会连接占用该端口的其他应用。"
                    ) from bind_error
                previous_port = None  # A failed recovery must not retry forever.
                continue
            if control.closing:
                return
            pending = control.take_restart()
            if pending is None:
                return
            previous_port = current_port
            listener = pending
    finally:
        listener.close()
        control.close()


@contextmanager
def console_shutdown(control: NativeControl, finished: threading.Event):
    """Best-effort Windows close handling; Windows imposes a short hard deadline."""
    if os.name != "nt" or WINDOWED:
        yield
        return
    import ctypes
    from ctypes import wintypes

    handler_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    register = kernel32.SetConsoleCtrlHandler
    register.argtypes = [handler_type, wintypes.BOOL]
    register.restype = wintypes.BOOL

    @handler_type
    def handler(event):
        if event not in (2, 5, 6):  # Ctrl+C/Break remain Uvicorn's signal handlers.
            return False
        control.close()
        finished.wait(4.0)
        return True

    installed = register(handler, True)
    if not installed:
        print("[警告] 无法注册控制台关闭回调，请使用 Ctrl+C 安全退出。", flush=True)
    try:
        yield
    finally:
        # Unblock a CTRL_CLOSE_EVENT callback only after socket/storage cleanup.
        finished.set()
        if installed:
            register(handler, False)


def _open_log(data_dir: Path, early: str = "") -> Path:
    """无控制台时把输出写到 data/logs/modelcheckup.log（超过 1 MiB 轮换一份旧日志）。"""
    import time
    logs = Path(data_dir) / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    path = logs / LOG_NAME
    try:
        if path.stat().st_size > LOG_LIMIT:
            os.replace(path, logs / (LOG_NAME + ".1"))
    except FileNotFoundError:
        pass
    handle = open(path, "a", encoding="utf-8", errors="replace", buffering=1)
    handle.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} 启动 =====\n")
    if early:
        handle.write(early)
    sys.stdout = sys.stderr = handle
    return path


def _message_box(text: str, *, error: bool = False) -> None:
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "模型检测", 0x10 if error else 0x40)
    except Exception:
        pass


def _open_existing(data_dir: Path, no_browser: bool) -> int:
    """已有实例持有数据目录锁：打开它保存的地址，不启动第二个服务。"""
    try:
        url = local_url(read_saved_port(data_dir))
    except NativeError:
        url = None
    if url and not no_browser:
        print(f"ModelCheckup 已在运行，打开 {url}", flush=True)
        try:
            if webbrowser.open(url, new=2):
                return 0
        except Exception:
            pass
    message = f"模型检测已经在运行{('：' + url) if url else ''}。\n请在浏览器中打开该地址；退出请用网页「设置 → 服务端口 → 退出程序」。"
    if WINDOWED:
        _message_box(message)
    else:
        print(message, flush=True)
    return 0


def _port_argument(text: str) -> int:
    try:
        return validate_port(int(text))
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"端口必须是 {MIN_PORT}..{MAX_PORT} 之间的整数") from exc


def main(argv: list[str] | None = None) -> int:
    global WINDOWED
    from multiprocessing import freeze_support
    freeze_support()
    WINDOWED = sys.stdout is None or sys.stderr is None
    early = None
    if WINDOWED:
        import io
        early = io.StringIO()  # 暂存数据目录确定前的输出（如旧数据迁移提示），随后写入日志
        sys.stdout = sys.stderr = early
    parser = argparse.ArgumentParser(description="ModelCheckup 本地启动器，无需 Python、Node 或 Docker。")
    parser.add_argument("--port", type=_port_argument, help="固定端口；占用时直接报错，不自动改选")
    parser.add_argument("--data-dir", type=Path, help="可写数据目录，默认为程序所在文件夹下的 data")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器（包括端口切换后）")
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        if WINDOWED and early is not None and early.getvalue().strip():
            _message_box(early.getvalue().strip(), error=True)
        raise
    try:
        data_dir = (args.data_dir or default_data_dir()).expanduser().resolve()
    except (OSError, NativeError) as exc:
        message = f"模型检测无法打开数据目录：\n{exc}"
        if WINDOWED:
            _message_box(message, error=True)
        else:
            print(message, file=sys.stderr, flush=True)
        return 1
    log_path = None
    # 无控制台运行已在 create_app 前完成 stderr 重定向，诊断日志会复用同一轮换文件。
    if WINDOWED:
        try:
            log_path = _open_log(data_dir, early.getvalue() if early is not None else "")
        except OSError:
            pass
    control = NativeControl()
    finished = threading.Event()
    try:
        with DataDirectoryLock(data_dir):
            with console_shutdown(control, finished):
                port = args.port if args.port is not None else read_saved_port(data_dir)
                listener = select_listener(port, explicit=args.port is not None)
                run_servers(listener, data_dir, control, args.no_browser)
    except AlreadyRunning:
        return _open_existing(data_dir, args.no_browser)
    except KeyboardInterrupt:
        print("\n收到退出请求，服务已停止。", flush=True)
    except Exception as exc:
        print(f"[错误] {exc}\n程序已退出，不会打开未经本实例确认的服务。数据目录：{data_dir}", file=sys.stderr, flush=True)
        if WINDOWED:
            _message_box(f"模型检测启动失败或意外停止：\n\n{exc}\n\n日志：{log_path or data_dir}", error=True)
        return 1
    finally:
        control.close()
        finished.set()
    print(f"ModelCheckup 已退出。数据保留于：{data_dir}", flush=True)
    return 0
