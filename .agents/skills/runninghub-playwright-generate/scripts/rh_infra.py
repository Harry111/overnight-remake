"""账号表、账号登记表、跨窗口锁，以及每个账号专属浏览器的启动、接管和关闭。

这里与 RunningHub 页面结构无关。登录状态、浏览器档案和登记表都放在用户私有目录
（默认 %LOCALAPPDATA%\\RH-Orchestrator），不进项目和交付物，日志里只出现账号别名。
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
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
            or Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "RH-Orchestrator")
PROFILES = HOME / "profiles"
ACCOUNTS = HOME / "accounts"
LOCKS = HOME / "locks"
BACKUP = HOME / "backup"
PORTS = range(9300, 9500)
WINDOWS = sys.platform == "win32"


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def ensure_dirs() -> None:
    for path in (PROFILES, ACCOUNTS, LOCKS, BACKUP):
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


# ---------------------------------------------------------------- 账号表

# 域名每段不以连字符结尾，避免把 “gmail.com----密码” 里的 ---- 吞进域名。
EMAIL = re.compile(r"[\w.+-]+@(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}")
PHONE = re.compile(r"(?<![\d.])\+?\d{11,15}(?![\d.])")
# 英文标签必须带冒号或等号，避免把以 Pwd 开头的密码本身当成标签。
PASSWORD_LABEL = re.compile(r"(?:(?:密码|密碼)\s*[:：=]?|(?:password|pwd)\s*[:：=])\s*(\S+)", re.I)
SEPARATOR = re.compile(r"\s*(-{2,}|—{1,}|\t+|\||，|,|；|;|：|:|\s+)\s*")


@dataclass
class Credential:
    alias: str
    username: str
    password: str
    line_no: int
    raw: str

    def __repr__(self) -> str:  # 防止密码被意外打印
        return f"Credential({self.alias}, line {self.line_no})"


def make_alias(username: str) -> str:
    """由账号本身生成的稳定别名，账号表增删行、换顺序都不会变。"""
    head = re.sub(r"[^A-Za-z0-9]", "", username.split("@")[0])[:4] or "acc"
    return f"{head}-{hashlib.sha1(username.lower().encode()).hexdigest()[:4]}"


def read_text(path: Path) -> tuple[str, str]:
    data = path.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig"), "utf-8-sig"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("gb18030"), "gb18030"


def parse_line(line: str) -> tuple[str, str] | None:
    """从一行里取出（账号, 密码）。账号须是邮箱或手机号；认不出的行（标题、备注、卡密）直接跳过。"""
    text = line.strip()
    if not text or text.startswith(("#", "//")):
        return None
    user = EMAIL.search(text) or PHONE.search(text)
    if not user:
        return None
    labelled = PASSWORD_LABEL.search(text[user.end():])
    if labelled:
        return user.group(0), labelled.group(1)
    after = text[user.end():]
    sep = SEPARATOR.match(after)
    if not sep:
        return None
    rest = after[sep.end():]
    mark = sep.group(1)
    if mark.strip() == "":
        parts = rest.split()
    elif mark.startswith("-"):
        parts = re.split(r"-{2,}", rest)
    elif mark.startswith("—"):
        parts = re.split(r"—+", rest)
    else:
        parts = rest.split(mark.strip())
    password = parts[0].strip() if parts else ""
    return (user.group(0), password) if password else None


USER_ONLY = re.compile(r"^\s*(?:(?:账号|帐号|邮箱|用户名|account|email)\s*[:：]?\s*)?(\S+)\s*$", re.I)


def _user_only(line: str) -> str | None:
    """整行只有一个邮箱或手机号（可带“账号：”前缀）时返回它，用于“账号一行、密码下一行”的格式。"""
    match = USER_ONLY.match(line)
    if not match:
        return None
    value = match.group(1)
    return value if (EMAIL.fullmatch(value) or PHONE.fullmatch(value)) else None


def _password_only(line: str) -> str | None:
    text = line.strip()
    if not text or EMAIL.search(text) or PHONE.search(text) or text.startswith(("#", "//")):
        return None
    labelled = PASSWORD_LABEL.match(text)
    if labelled:
        return labelled.group(1)
    return text if len(text.split()) == 1 else None


def load_credentials(path: Path, order: str = "from_end") -> list[Credential]:
    """读账号表。order=from_end 从最后一个往前用，from_start 从第一个往后用。

    支持一行“账号 分隔符 密码”，也支持“账号一行、密码紧跟下一行”。
    """
    text, _ = read_text(path)
    lines = text.splitlines()
    seen, result = set(), []
    index = 0
    while index < len(lines):
        line = lines[index]
        parsed = parse_line(line)
        raw = line
        step = 1
        if not parsed:
            user = _user_only(line)
            nxt = next((j for j in range(index + 1, len(lines)) if lines[j].strip()), None)
            password = _password_only(lines[nxt]) if user and nxt is not None else None
            if user and password:
                parsed = (user, password)
                raw = "\n".join(lines[index:nxt + 1])
                step = nxt + 1 - index
        if parsed and parsed[0].lower() not in seen:
            seen.add(parsed[0].lower())
            result.append(Credential(make_alias(parsed[0]), parsed[0], parsed[1], index + 1, raw))
        index += step
    if order == "from_end":
        result.reverse()
    elif order != "from_start":
        raise ValueError("account_order 只能是 from_end 或 from_start")
    return result


def delete_credential(path: Path, credential: Credential) -> bool:
    """从账号表删除这个失效账号的那一行。每天第一次删除前把原表备份到私有目录。"""
    with file_lock(LOCKS / "_credentials.lock", timeout=30):
        data = path.read_bytes()
        text, encoding = read_text(path)
        backup = BACKUP / f"{path.stem}.{datetime.now():%Y%m%d}.bak{path.suffix}"
        if not backup.exists():
            backup.write_bytes(data)
        lines = text.splitlines(keepends=True)
        block = credential.raw.split("\n")
        size = len(block)
        hits = [i for i in range(len(lines) - size + 1)
                if [line.rstrip("\r\n") for line in lines[i:i + size]] == [b.rstrip("\r") for b in block]]
        if len(hits) != 1:
            return False
        del lines[hits[0]:hits[0] + size]
        tmp = path.with_name(path.name + ".rhtmp")
        tmp.write_bytes("".join(lines).encode(encoding))
        os.replace(tmp, path)
        return True


# ---------------------------------------------------------------- 登记表

@dataclass
class AccountRecord:
    alias: str
    port: int | None = None
    pid: int | None = None
    editors: dict = field(default_factory=dict)   # 模板指纹 -> 该账号里的工作流编号
    status: str = "ok"                             # ok / dead
    reason: str = ""
    busy: str = ""                                 # 还没取回的任务（片段 + 任务号），有它时不关窗口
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


@contextlib.contextmanager
def file_lock(path: Path, timeout: float = 30, max_age: float = 120):
    deadline = time.monotonic() + timeout
    while not try_lock(path, "file", max_age):
        if time.monotonic() > deadline:
            raise TimeoutError(f"等待锁超时：{path.name}")
        time.sleep(.2)
    try:
        yield
    finally:
        unlock(path)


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


LOADING_LOCK = LOCKS / "_loading.lock"
LOADING_MAX_AGE = 600


# ---------------------------------------------------------------- 浏览器

CHROME_FLAGS = [
    "--no-first-run",
    "--no-default-browser-check",
    "--password-store=basic",
    "--disable-features=PasswordLeakDetection,Translate,AutofillServerCommunication",
    "--disable-session-crashed-bubble",
    "--hide-crash-restore-bubble",
    # 多个窗口叠在一起时，被遮住的窗口不降速，保证画布加载和轮询照常进行。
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
        shutil.which("chrome"), shutil.which("google-chrome"), shutil.which("chromium"),
    ]
    candidates += sorted((str(p) for p in (local / "ms-playwright").glob("chromium-*/chrome-win*/chrome.exe")),
                         reverse=True)
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise FileNotFoundError("找不到 Chrome。请在批次文件里用 \"chrome\" 写明 chrome.exe 的完整路径")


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


def remove_profile(alias: str) -> None:
    shutil.rmtree(PROFILES / alias, ignore_errors=True)
