"""浏览器档案、任务登记与跨进程锁。登录状态保存在当前用户的独立 Chrome 档案。"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path


HOME = Path(os.environ.get("RH_HOME")
            or Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "OvernightRemake")
PROFILES = HOME / "profiles"
ACCOUNTS = HOME / "accounts"
LOCKS = HOME / "locks"
SESSION_ALIAS = "local"
PORTS = range(9300, 9500)
WINDOWS = sys.platform == "win32"


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def ensure_dirs() -> None:
    for path in (PROFILES, ACCOUNTS, LOCKS):
        path.mkdir(parents=True, exist_ok=True)


def pid_alive(pid) -> bool:
    """只查询，不发信号。Windows 上 os.kill(pid, 0) 会结束进程，不能用。"""
    if not pid:
        return False
    pid = int(pid)
    if WINDOWS:
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@dataclass
class AccountRecord:
    alias: str
    account_id: str | None = None
    port: int | None = None
    pid: int | None = None
    editors: dict = field(default_factory=dict)   # 模板指纹 -> 该账号里的工作流编号
    busy: str = ""                                 # 还没取回的任务（片段 + 任务号），有它时不关窗口
    busy_log: str = ""                             # 忙状态属于哪个批次的回执日志
    updated: str = ""


def load_record(alias: str) -> AccountRecord:
    path = ACCOUNTS / f"{alias}.json"
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return AccountRecord(**{k: v for k, v in data.items() if k in AccountRecord.__annotations__})
        except (ValueError, TypeError):
            pass
    return AccountRecord(alias)


def save_record(record: AccountRecord) -> None:
    ensure_dirs()
    record.updated = now()
    path = ACCOUNTS / f"{record.alias}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(record), ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def all_records() -> list[AccountRecord]:
    if not ACCOUNTS.is_dir():
        return []
    return [load_record(p.stem) for p in sorted(ACCOUNTS.glob("*.json"))]


# ---------------------------------------------------------------- 锁

STALE_LOCK_SECONDS = 12 * 3600


def _read_lock(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _lock_stale(path: Path, max_age: float) -> bool:
    info = _read_lock(path)
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:
        return True
    if info is None:
        return age > 10   # 刚创建还没写完的锁先等一会
    return not pid_alive(info.get("pid")) or age > max_age


def try_lock(path: Path, owner: str, max_age: float = STALE_LOCK_SECONDS) -> bool:
    ensure_dirs()
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if _lock_stale(path, max_age):
                with contextlib.suppress(OSError):
                    path.unlink()
                continue
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(dict(pid=os.getpid(), owner=owner, since=now()), stream, ensure_ascii=False)
        return True
    return False


def unlock(path: Path) -> None:
    info = _read_lock(path)
    if info and info.get("pid") == os.getpid():
        with contextlib.suppress(OSError):
            path.unlink()


def claim(alias: str, owner: str) -> bool:
    """占用账号。另一个 Codex 窗口的批次已占用时返回 False，保证两个窗口不会登录同一个号。"""
    return try_lock(LOCKS / f"{alias}.lock", owner)


def release(alias: str) -> None:
    unlock(LOCKS / f"{alias}.lock")


def lock_owner(path: Path, max_age: float = STALE_LOCK_SECONDS) -> dict | None:
    if not path.exists() or _lock_stale(path, max_age):
        return None
    return _read_lock(path)


def claim_owner(alias: str) -> dict | None:
    return lock_owner(LOCKS / f"{alias}.lock")


# ---------------------------------------------------------------- 浏览器

CHROME_FLAGS = [
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-session-crashed-bubble",
    "--hide-crash-restore-bubble",
    # 窗口在后台时保持轮询。
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
]


def spawn_detached(args: list[str], stdout=None) -> subprocess.Popen:
    """启动与当前进程脱离的子进程：Codex 的命令结束后它仍继续运行。"""
    common = dict(stdin=subprocess.DEVNULL, stdout=stdout or subprocess.DEVNULL,
                  stderr=subprocess.STDOUT if stdout else subprocess.DEVNULL, close_fds=True)
    if not WINDOWS:
        return subprocess.Popen(args, start_new_session=True, **common)
    detached = 0x00000008 | 0x00000200          # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        return subprocess.Popen(args, creationflags=detached | 0x01000000, **common)  # 脱离作业对象
    except OSError:
        return subprocess.Popen(args, creationflags=detached, **common)


def find_chrome(preferred: str | None = None) -> str:
    local = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    candidates = [
        preferred, os.environ.get("RH_CHROME"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(local / "Google/Chrome/Application/chrome.exe"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        str(Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("chrome"), shutil.which("google-chrome"), shutil.which("chromium"),
    ]
    candidates += sorted((str(p) for p in (local / "ms-playwright").glob("chromium-*/chrome-win*/chrome.exe")),
                         reverse=True)
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise FileNotFoundError("找不到 Chrome 或 Chromium。安装 Chrome，或用 RH_CHROME 指定浏览器路径。")


def cdp_alive(port) -> bool:
    if not port:
        return False
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{int(port)}/json/version", timeout=1.5) as response:
            return response.status == 200 and "Browser" in json.loads(response.read())
    except (OSError, ValueError):
        return False


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def pick_port(alias: str) -> int:
    taken = {r.port for r in all_records() if r.port and r.alias != alias}
    for port in PORTS:
        if port not in taken and port_free(port):
            return port
    raise RuntimeError("9300–9499 之间没有空闲端口")


def browser_alive(record: AccountRecord) -> bool:
    """登记的浏览器还开着：调试端口有响应，且记录的进程还在。"""
    return bool(record.port and cdp_alive(record.port) and (not record.pid or pid_alive(record.pid)))


def launch_browser(chrome: str, alias: str, port: int, start_url: str) -> int:
    """为账号启动独立的可见 Chrome。进程与脚本脱离，脚本退出后窗口保留，下次直接接上复用。"""
    profile = PROFILES / alias
    preferences = profile / "Default" / "Preferences"
    if not preferences.exists():
        preferences.parent.mkdir(parents=True, exist_ok=True)
        preferences.write_text(json.dumps({
            "credentials_enable_service": False,
            "profile": {"password_manager_enabled": False, "exit_type": "Normal"},
            "browser": {"has_seen_welcome_page": True},
        }), encoding="utf-8")
    args = [chrome, f"--user-data-dir={profile}", f"--remote-debugging-port={port}",
            "--remote-debugging-address=127.0.0.1", *CHROME_FLAGS, start_url]
    process = spawn_detached(args)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if cdp_alive(port):
            return process.pid
        if process.poll() is not None and not cdp_alive(port):
            break
        time.sleep(.5)
    raise RuntimeError("浏览器没能开启调试端口。可能这个账号的档案已被另一个手动打开的 Chrome 占用，请先关掉它")


def kill_browser(record: AccountRecord) -> None:
    """正常关闭失败时的兜底，只结束登记表里属于这个账号的那个浏览器进程。"""
    if not record.pid or not pid_alive(record.pid):
        return
    if WINDOWS:
        subprocess.run(["taskkill", "/PID", str(record.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        with contextlib.suppress(OSError):
            os.kill(int(record.pid), 15)


def wait_port_closed(port, seconds: float = 10) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not cdp_alive(port):
            return True
        time.sleep(.5)
    return not cdp_alive(port)
