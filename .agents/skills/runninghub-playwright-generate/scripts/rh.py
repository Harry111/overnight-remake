"""RunningHub 批量生产：一条命令把一批已审片段跑完。

    python -X utf8 rh.py check   批次.json            检查批次和任务文件（不开浏览器）
    python -X utf8 rh.py start   批次.json            后台开跑，立即返回
    python -X utf8 rh.py wait    批次.json            等新成片（默认最多 8 分钟），列出新完成的片段
    python -X utf8 rh.py status  批次.json            片段进度表和浏览器窗口表
    python -X utf8 rh.py stop    批次.json [--now]    不再派新片段；已提交的取完片再停
    python -X utf8 rh.py retry   批次.json 03_V1      允许重跑“失败且没有成片”的片段
    python -X utf8 rh.py resolve 批次.json 03_V1 (--task-id 号 | --not-accepted)   处理“回执不明”
    python -X utf8 rh.py doctor  批次.json [--account 别名] [--fill 03_V1] [--keep]   逐步自检（校准用）
    python -X utf8 rh.py close   [--account 别名] [--force]   关闭没有在用的浏览器窗口
    python -X utf8 rh.py run     批次.json            前台运行（start 在后台调用它）

调度规则写死在代码里，不靠模型记：
- 一个账号 = 一个独立的可见浏览器窗口 = 同一时间只跑一个任务。
- 新窗口一个一个准备（启动、登录、加载编辑页），跨所有 Codex 窗口全局排队；
  准备好的窗口立即开跑，互不等待。
- 每个窗口提交后自己盯 #144、下载、取消、验片，然后领下一段；没有谁守着单个任务。
- 先用已经开着的窗口，其次用登录过、导入过工作流的账号，最后按账号表顺序用新账号。
- 账号被另一个批次占用就跳过，两个 Codex 窗口不会登录同一个号。
- 窗口没活了立即关掉；还有任务没取回或回执不明的窗口保留，并在汇总里写明原因。
- 遇到人机验证或平台明确判定账号不可用时，删除该账号，把未受理的片段转给其他账号。
- 登录校验未通过的账号从账号表移除。
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import glob
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import rh_infra as infra  # noqa: E402


MAX_SLOTS = 9   # 只在读不到模板时用来粗查图数；实际图槽数按模板自动识别

# 配置内的路径相对于配置文件。批次内的路径相对于批次文件。
TOOL_CONFIG = Path(os.environ.get("RH_TOOL_CONFIG", HERE.parents[3] / "config/tools.local.json")).expanduser().resolve()
# 按片段时长选 MP：时长 ≥ 第一个数时用第二个数。工具配置里可改。
DEFAULT_TIERS = [[20, 0.9], [10, 1.0], [0, 1.2]]
DEFAULTS = dict(
    workflow=None,
    template=None,
    output_node=None,
    tier="Plus",
    account_order="from_end",
    max_windows=5,
    credentials=None,
    log="生产/生成记录.jsonl",
    megapixels=None,
    aspect=None,
    interval=10,
    timeout=2200,
    download_timeout=600,
    duration_tolerance=0.9,
    require_audio=False,
    chrome=None,
    keep_windows=False,
    cancel_after_verify=False,
    title=None,
)
KINDS = ("角色", "场景", "道具", "首帧", "尾帧", "其他")
GROUP_IMAGE = re.compile(r"[+＋&、]|合照|阵容|全员|群像|多人")
STATE_CN = dict(done="已完成", inflight="已受理", submitting="提交中", pending="待提交", unclear="回执不明",
                failed="失败")
RETRIEVAL_LABELS = {"开始下载": "下载中", "取片待重试": "取片待重试", "预览已保存": "验片中",
                    "等待超时，按原任务号续查": "待续查"}
UNCLEAR = {"提交回执未确认", "提交返回但无已确认任务号"}
FAILED = {"任务已结束且无本次预览", "本地技术检查未通过", "填写失败", "平台拒绝"}


# ================================================================ 小工具

def say(message: str, alias: str | None = None) -> None:
    prefix = f"[{alias}] " if alias else ""
    print(f"{time.strftime('%H:%M:%S')} {prefix}{message}", flush=True)


def first_line(exc: BaseException) -> str:
    lines = str(exc).strip().splitlines()
    return f"{type(exc).__name__}: {lines[0] if lines else ''}"


def absolute(base: Path, value) -> Path:
    path = Path(str(value))
    return path if path.is_absolute() else base / path


def append_log(log: Path, status: str, **fields) -> None:
    log.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(dict(time=infra.now(), status=status, **fields), ensure_ascii=False)
    with log.open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")
    print(line, flush=True)


def read_log(log: Path) -> list[dict]:
    if not log.is_file():
        return []
    rows = []
    for line in log.read_text(encoding="utf-8-sig").splitlines(keepends=True):
        if line.strip() and line.endswith("\n"):
            with contextlib.suppress(ValueError):
                rows.append(json.loads(line))
    return rows


def job_key(part, version) -> str:
    return f"{part}_{version}"


def job_states(rows: list[dict]) -> dict[str, dict]:
    """按日志算出每个片段的当前状态：pending / unclear / inflight / done / failed。"""
    states: dict[str, dict] = {}
    for row in rows:
        if "part" not in row or "version" not in row:
            continue
        status = row.get("status")
        state = states.setdefault(job_key(row["part"], row["version"]), dict(state="pending", note=""))
        if status == "待确认提交":   # 刚点运行、还在等任务号：是暂态，不算“回执不明”
            state.update(state="submitting", task_id=None, account=row.get("account"),
                         workflow=row.get("workflow"), note="")
        elif status in UNCLEAR:
            if state["state"] != "inflight":
                state.update(state="unclear", note=status)
        elif status == "平台已受理":
            state.update(state="inflight", task_id=str(row.get("task_id")), account=row.get("account"),
                         workflow=row.get("workflow"), note=status)
        elif status in ("确认未受理", "确认可重跑"):
            state.update(state="pending", note=row.get("reason", ""))
        elif status == "降分辨率重跑":
            state.update(state="pending", note=status, mp=row.get("mp"),
                         stepdowns=state.get("stepdowns", 0) + 1)
        elif status == "本地技术检查通过":
            state.update(state="done", note="", seconds=row.get("actual_seconds"))
        elif status in FAILED:
            state.update(state="failed", note=status + (f"：{row['reason']}" if row.get("reason") else ""),
                         platform_status=row.get("platform_status"), reason=row.get("reason"))
        elif state["state"] == "inflight" and status:
            state["note"] = status
    return states


def state_label(state: dict, running: bool) -> str:
    key = state.get("state", "pending")
    if key == "inflight":
        if not running:
            return "待续查"
        return RETRIEVAL_LABELS.get(state.get("note", ""), STATE_CN[key])
    return STATE_CN[key]


# ================================================================ 批次与任务文件

def load_tool_config() -> dict:
    if not TOOL_CONFIG.is_file():
        return {}
    try:
        return json.loads(TOOL_CONFIG.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise ValueError(f"工具配置不是有效的 JSON：{TOOL_CONFIG}（{exc}）") from exc


def tier_megapixels(seconds: float, tiers) -> float:
    for floor, mp in sorted(tiers, key=lambda item: -float(item[0])):
        if seconds >= float(floor):
            return float(mp)
    return float(sorted(tiers, key=lambda item: float(item[0]))[0][1])


def load_batch(path) -> SimpleNamespace:
    path = Path(path).resolve()
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    # Earlier batches can still carry this setting; human checks no longer wait.
    raw.pop("human_wait_minutes", None)
    unknown = sorted(set(raw) - set(DEFAULTS) - {"name", "jobs"})
    if unknown:
        raise ValueError("批次文件里有不认识的字段：" + "、".join(unknown))
    cfg = SimpleNamespace(**{**DEFAULTS, **raw})
    tools = load_tool_config()
    workflows = tools.get("workflows") or {}
    base = path.parent
    cfg.path = path
    cfg.name = re.sub(r'[\\/:*?"<>|\s]+', "_", str(raw.get("name") or path.stem))
    # 工作流：批次直接写 template 最优先；否则按 workflow 名字（没写就用工具配置的默认）查工具配置。
    cfg.workflow = raw.get("workflow") or (None if raw.get("template") else tools.get("default_workflow"))
    entry = {}
    if not raw.get("template") and cfg.workflow:
        entry = workflows.get(cfg.workflow)
        if not entry:
            raise ValueError(f"工具配置里没有工作流「{cfg.workflow}」，可选：{'、'.join(workflows) or '（工具配置里还没登记工作流）'}")
        cfg.template = absolute(TOOL_CONFIG.parent, entry["file"])
    else:
        cfg.template = absolute(base, cfg.template) if cfg.template else TOOL_CONFIG.parent / "workflows/v2.json"
    if cfg.output_node is None:
        cfg.output_node = int(entry.get("output_node", 144))
    if cfg.credentials:
        cfg.credentials = absolute(base, cfg.credentials)
    else:
        cfg.credentials = absolute(TOOL_CONFIG.parent, tools.get("credentials") or "accounts.local.txt")
    cfg.tiers = tools.get("megapixels_tiers") or DEFAULT_TIERS
    cfg.log = absolute(base, cfg.log)
    cfg.run_dir = cfg.log.parent
    cfg.tier = str(cfg.tier)
    patterns = raw.get("jobs") or []
    if isinstance(patterns, str):
        patterns = [patterns]
    files: list[Path] = []
    for pattern in patterns:
        full = str(absolute(base, pattern))
        for hit in (sorted(glob.glob(full)) if glob.has_magic(full) else [full]):
            if Path(hit) not in files:
                files.append(Path(hit))
    cfg.job_files = files
    return cfg


def run_lock(cfg) -> Path:
    return cfg.run_dir / f".{cfg.name}.run.lock"


def stop_file(cfg) -> Path:
    return cfg.run_dir / f".{cfg.name}.stop"


def seen_file(cfg) -> Path:
    return cfg.run_dir / f".{cfg.name}.seen.json"


def summary_file(cfg) -> Path:
    return cfg.run_dir / f"{cfg.name}_汇总.md"


def output_file(cfg) -> Path:
    return cfg.run_dir / f"{cfg.name}_运行输出.log"


def run_owner(cfg) -> dict | None:
    return infra.lock_owner(run_lock(cfg))


@dataclass
class Job:
    key: str
    id: str
    version: str
    source: Path
    output: str
    prompt: str = ""
    images: list = field(default_factory=list)
    uses: list = field(default_factory=list)
    hashes: list = field(default_factory=list)
    seconds: float = 0.0
    mp: float = 0.0
    aspect: str = ""
    attempts: int = 0

    def payload(self) -> dict:
        return dict(id=self.id, version=self.version, output=self.output, prompt=self.prompt,
                    images=self.images, hashes=self.hashes, seconds=self.seconds, mp=self.mp,
                    aspect=self.aspect)


def read_job(path: Path, cfg, slots: int, full: bool = True):
    """读一个片段的任务文件。返回 (Job 或 None, 错误列表, 提醒列表)。"""
    name = path.name
    try:
        spec = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None, [f"{name}：文件不存在"], []
    except ValueError as exc:
        return None, [f"{name}：不是有效的 JSON（{exc}）"], []
    missing = [k for k in ("id", "version", "prompt_file", "images", "seconds", "output") if k not in spec]
    if missing:
        return None, [f"{name}：缺少字段 {'、'.join(missing)}"], []
    base = path.parent
    job = Job(job_key(spec["id"], spec["version"]), str(spec["id"]), str(spec["version"]), path,
              str(absolute(base, spec["output"]).resolve()))
    if not full:
        return job, [], []
    errors, warnings = [], []

    prompt_path = absolute(base, spec["prompt_file"])
    try:
        job.prompt = prompt_path.read_text(encoding="utf-8-sig")
        if not job.prompt.strip():
            errors.append(f"{name}：提示词文件是空的")
    except OSError:
        errors.append(f"{name}：提示词文件不存在 {prompt_path}")

    try:
        job.seconds = float(spec["seconds"])
        fixed = spec.get("megapixels", cfg.megapixels)
        job.mp = float(fixed) if fixed is not None else tier_megapixels(job.seconds, cfg.tiers)
    except (TypeError, ValueError):
        errors.append(f"{name}：seconds 或 megapixels 不是数字")
    if not (math.isfinite(job.seconds) and 0 < job.seconds <= 30):
        errors.append(f"{name}：时长 {job.seconds} 秒不在 0–30 秒之间")
    if not (math.isfinite(job.mp) and job.mp > 0):
        errors.append(f"{name}：megapixels 无效")
    elif cfg.workflow == "v2" and cfg.output_node == 144 and job.mp < 0.4:
        errors.append(f"{name}：V2 短片分辨率最低 0.4 MP")
    job.aspect = str(spec.get("aspect") or cfg.aspect or "")
    if not job.aspect:
        errors.append(f"{name}：没写画幅 aspect（任务文件或批次文件写一处即可）")

    entries = spec["images"] if isinstance(spec["images"], list) else []
    if not entries:
        errors.append(f"{name}：images 至少要有 1 张图")
    if len(entries) > slots:
        errors.append(f"{name}：{len(entries)} 张图超过工作流的 {slots} 个图槽")
    characters: dict[str, int] = {}
    for index, entry in enumerate(entries, 1):
        file_value = entry.get("file") if isinstance(entry, dict) else entry
        use = str(entry.get("use") or "").strip() if isinstance(entry, dict) else ""
        if not use:
            errors.append(f'{name}：第 {index} 张图没写用途，要写成 {{"file": "...", "use": "角色:名字"}}')
        if not file_value:
            errors.append(f"{name}：第 {index} 张图没写 file")
            continue
        image = absolute(base, file_value).resolve()
        if not image.is_file():
            errors.append(f"{name}：第 {index} 张图不存在 {image}")
            continue
        job.images.append(image)
        job.uses.append(use)
        job.hashes.append(hashlib.sha256(image.read_bytes()).hexdigest())
        if not use:
            continue
        if re.search(r"[:：]", use):
            kind, label = re.split(r"\s*[:：]\s*", use, maxsplit=1)
        else:
            kind, label = use, ""
        kind, label = kind.strip(), label.strip()
        if kind not in KINDS:
            errors.append(f"{name}：第 {index} 张图的用途「{use}」要以 {'/'.join(KINDS)} 开头，例如 角色:小美")
        elif kind == "角色":
            if not label:
                errors.append(f"{name}：第 {index} 张角色图要写角色名，例如 角色:小美")
            elif GROUP_IMAGE.search(label):
                errors.append(f"{name}：第 {index} 张图「{use}」像是多人图。一张角色图只能有一个角色（三视图+面部特写）")
            elif label in characters:
                errors.append(f"{name}：角色「{label}」放了两张图（第 {characters[label]} 和第 {index} 张），每个角色只放一张角色卡")
            else:
                characters[label] = index
    if len(set(job.hashes)) < len(job.hashes):
        warnings.append(f"{name}：同一张图片放进了两个图槽")

    refs = {int(n) for n in re.findall(r"<\s*Picture\s*(\d+)\s*>", job.prompt, re.I)}
    if refs and max(refs) > len(entries):
        errors.append(f"{name}：提示词引用了 <Picture {max(refs)}>，但只有 {len(entries)} 张图")
    unused = [str(i) for i in range(1, len(entries) + 1) if i not in refs]
    if job.prompt and unused:
        warnings.append(f"{name}：第 {'、'.join(unused)} 张图在提示词里没有被 <Picture N> 引用")
    return job, errors, warnings


def check_batch(cfg):
    """检查批次。返回 (jobs, errors, warnings)。有 errors 时不开跑。"""
    errors, warnings = [], []
    slots = MAX_SLOTS
    if cfg.output_node not in (144, 161):
        errors.append("output_node 只能是 144 或 161")
    if cfg.tier not in ("Plus", "Standard"):
        errors.append("tier 只能是 Plus 或 Standard")
    if cfg.account_order not in ("from_end", "from_start"):
        errors.append("account_order 只能是 from_end（从后往前）或 from_start（从前往后）")
    if not cfg.template.is_file():
        errors.append(f"工作流模板不存在：{cfg.template}")
    else:
        try:
            nodes = {int(n["id"]): n for n in json.loads(cfg.template.read_text(encoding="utf-8-sig"))["nodes"]}
        except (ValueError, KeyError, TypeError):
            errors.append("工作流模板不是有效的 ComfyUI JSON")
            nodes = {}
        if nodes and nodes.get(cfg.output_node, {}).get("type") != "VHS_VideoCombine":
            errors.append(f"模板里没有 Video Combine #{cfg.output_node}")
        if nodes:
            import submit_existing_editor
            try:
                layout = submit_existing_editor.detect_layout(
                    json.loads(cfg.template.read_text(encoding="utf-8-sig")))
                slots = len(layout["slots"])
            except RuntimeError as exc:
                errors.append(str(exc))
    if not cfg.credentials.is_file():
        errors.append(f"账号表不存在：{cfg.credentials}")
    elif not infra.load_credentials(cfg.credentials, cfg.account_order):
        errors.append("账号表里没认出任何账号（每行需要邮箱或手机号，加密码）")
    if not cfg.job_files:
        errors.append("批次里没有任务文件（jobs）")

    jobs: list[Job] = []
    for path in cfg.job_files:
        job, job_errors, job_warnings = read_job(path, cfg, slots)
        errors += job_errors
        warnings += job_warnings
        if job:
            jobs.append(job)
    keys = [j.key for j in jobs]
    outputs = [j.output.lower() for j in jobs]
    for key in sorted({k for k in keys if keys.count(k) > 1}):
        errors.append(f"片段 {key} 在批次里出现了两次")
    for output in sorted({o for o in outputs if outputs.count(o) > 1}):
        errors.append(f"两个片段写到了同一个成片路径：{output}")
    states = job_states(read_log(cfg.log))
    for job in jobs:
        if Path(job.output).exists() and states.get(job.key, {}).get("state", "pending") == "pending":
            errors.append(f"{job.key}：成片路径已有文件，不会覆盖。换版本号，或先把旧文件移走：{job.output}")
    return jobs, errors, warnings


def light_jobs(cfg) -> list[Job]:
    """只读 id、version、output，供 status / wait 使用。"""
    result = []
    for path in cfg.job_files:
        job, _, _ = read_job(path, cfg, MAX_SLOTS, full=False)
        if job:
            result.append(job)
    return result


def print_problems(errors, warnings) -> None:
    for line in warnings:
        print(f"【提醒】{line}")
    for line in errors:
        print(f"【错误】{line}")


# ================================================================ 浏览器会话

@dataclass
class Session:
    cred: infra.Credential
    record: infra.AccountRecord
    browser: object = None
    context: object = None
    page: object = None
    ready: bool = False
    idle: bool = False
    keep_open: bool = False
    keep_reason: str = ""
    remove_profile: bool = False

    @property
    def alias(self) -> str:
        return self.cred.alias


def same_workflow(url: str, workflow_id: str) -> bool:
    match = re.search(r"/workflow/(\d{6,})", url or "")
    return bool(match and match.group(1) == workflow_id)


async def close_browser(browser, record: infra.AccountRecord) -> None:
    """正常关闭这个账号的整个浏览器；关不掉再结束它的进程。登录状态留在档案里，下次直接复用。"""
    with contextlib.suppress(Exception):
        session = await browser.new_browser_cdp_session()
        await session.send("Browser.close")
    if record.port and not await asyncio.to_thread(infra.wait_port_closed, record.port, 10):
        infra.kill_browser(record)
    record.pid = None
    record.busy = ""
    infra.save_record(record)


class Run:
    def __init__(self, cfg, jobs: list[Job], only: set[str] | None = None, doctor: bool = False):
        import rh_site
        import retrieve_existing_task
        import submit_existing_editor
        self.site, self.E, self.R = rh_site, submit_existing_editor, retrieve_existing_task
        self.cfg = cfg
        self.doctor = doctor
        self.jobs = {j.key: j for j in jobs}
        self.owner = f"{cfg.name}#{os.getpid()}"
        self.template = json.loads(cfg.template.read_text(encoding="utf-8-sig"))
        self.layout = submit_existing_editor.configure(self.template)   # 按模板认出图槽、提示词、时长、分辨率节点
        self.template_id = hashlib.sha256(cfg.template.read_bytes()).hexdigest()[:16]
        self.template_name = cfg.template.stem
        self.run_selector = rh_site.RUN_SELECTORS.get(cfg.tier)
        self.confirm_selector = rh_site.CONFIRM_SELECTORS.get(cfg.tier)
        self.chrome = infra.find_chrome(cfg.chrome)
        self.creds = infra.load_credentials(cfg.credentials, cfg.account_order)
        self.by_alias = {c.alias: c for c in self.creds}
        states = job_states(read_log(cfg.log))
        for key, job in self.jobs.items():
            if states.get(key, {}).get("mp"):
                job.mp = float(states[key]["mp"])   # 之前自动降过分辨率的，沿用降后的值
        wanted = [j for k, j in self.jobs.items() if not only or k in only]
        self.pending = deque(j for j in wanted if states.get(j.key, {}).get("state", "pending") == "pending")
        self.resume: dict[str, list[tuple[Job, str]]] = {}
        for job in wanted:
            state = states.get(job.key, {})
            # 2026-12-01: a saved #161 clip can still own the account after restarting the batch.
            saved_with_slot = (cfg.output_node == 161 and self.pending and state.get("state") == "done"
                               and state.get("account") and state.get("task_id")
                               and infra.load_record(state["account"]).busy == f"{job.key} {state['task_id']}")
            if state.get("state") == "inflight" or saved_with_slot:
                self.resume.setdefault(state.get("account"), []).append((job, state["task_id"]))
        self.tried: set[str] = set()
        self.deleted: list[tuple[str, str, bool]] = []
        self.left_open: list[tuple[str, str]] = []
        self.notes: list[str] = []
        self.bringup_failures = 0
        self.fatal = ""
        self.pw = None
        self.loading = None

    # ------------------------------------------------------------ 输出

    def trace(self, alias: str, step: str, ok: bool | None, detail: str = "", hint: str = "") -> None:
        mark = "✔" if ok else ("✘" if ok is False else "·")
        text = f"{mark} {step}" + (f"：{detail}" if detail else "")
        if ok is False and hint:
            text += f"\n    → 需要校准：{hint}"
        say(text, alias)

    def stopping(self) -> bool:
        return bool(self.fatal) or (not self.doctor and stop_file(self.cfg).exists())

    def has_work(self, alias: str) -> bool:
        return self.doctor or bool(self.pending) or bool(self.resume.get(alias))

    # ------------------------------------------------------------ 账号

    def claim(self, prefer: str | None = None) -> infra.Credential | None:
        """占用一个账号：先用开着的窗口，再用登录过/导入过的，最后按账号表顺序用新号。"""
        if prefer:
            order = [self.by_alias[prefer]] if prefer in self.by_alias else []
        else:
            order = [c for c in self.creds if c.alias not in self.tried]
        ranked = []
        for index, cred in enumerate(order):
            record = infra.load_record(cred.alias)
            if record.status == "dead":
                continue
            if record.busy and cred.alias != prefer:
                continue   # 这个号还有任务没取回或回执不明，提交会撞上名额，留给续查
            if infra.browser_alive(record):
                warmth = 0
            elif record.editors.get(self.template_id):
                warmth = 1
            elif (infra.PROFILES / cred.alias).is_dir():
                warmth = 2
            else:
                warmth = 3
            ranked.append((warmth, index, cred))
        for _, _, cred in sorted(ranked, key=lambda item: item[:2]):
            if infra.claim(cred.alias, self.owner):
                self.tried.add(cred.alias)
                return cred
        return None

    async def kill_account(self, s: Session, reason: str) -> None:
        """失效账号：从账号表删掉这一行，登记为失效，关窗口后删除它的浏览器档案。"""
        removed = infra.delete_credential(self.cfg.credentials, s.cred)
        s.record.status, s.record.reason = "dead", reason
        infra.save_record(s.record)
        self.deleted.append((s.alias, reason, removed))
        append_log(self.cfg.log, "账号停用", account=s.alias, reason=reason, removed_from_list=removed)
        s.keep_open, s.remove_profile = False, True
        say(f"账号失效（{reason}），{'已从账号表删除' if removed else '账号表里没找到唯一对应的行，未删除'}", s.alias)

    def bringup_failed(self, s: Session, reason: str) -> None:
        self.bringup_failures += 1
        self.notes.append(f"[{s.alias}] 窗口准备失败：{reason}")
        if self.bringup_failures >= 3 and not self.doctor:
            self.fatal = (f"连续 {self.bringup_failures} 个账号准备失败，最近一次：{reason}。"
                          "多半是网页结构变了或平台故障，先运行 rh doctor 校准")

    # ------------------------------------------------------------ 准备窗口

    @contextlib.asynccontextmanager
    async def loading_slot(self):
        """同一时间只准备一个窗口。跨所有 Codex 窗口生效（本机文件锁）。"""
        async with self.loading:
            while not infra.try_lock(infra.LOADING_LOCK, self.owner, infra.LOADING_MAX_AGE):
                await asyncio.sleep(1)

            async def heartbeat():
                while True:
                    await asyncio.sleep(60)
                    with contextlib.suppress(OSError):
                        os.utime(infra.LOADING_LOCK)

            beat = asyncio.create_task(heartbeat())
            try:
                yield
            finally:
                beat.cancel()
                infra.unlock(infra.LOADING_LOCK)

    async def attach_or_launch(self, s: Session) -> None:
        record = s.record
        if infra.browser_alive(record):
            with contextlib.suppress(Exception):
                s.browser = await self.pw.chromium.connect_over_cdp(f"http://127.0.0.1:{record.port}")
                self.trace(s.alias, "浏览器", True, f"接上已开的窗口（端口 {record.port}）")
        if s.browser is None:
            port = record.port if record.port and infra.port_free(record.port) else infra.pick_port(s.alias)
            record.pid = await asyncio.to_thread(infra.launch_browser, self.chrome, s.alias, port,
                                                 self.site.HOME_URL)
            record.port = port
            infra.save_record(record)
            s.browser = await self.pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            self.trace(s.alias, "浏览器", True, f"新开窗口（端口 {port}）")
        s.context = s.browser.contexts[0] if s.browser.contexts else await s.browser.new_context()
        pages = [p for p in s.context.pages if not p.url.startswith("devtools://")]
        workflow_id = record.editors.get(self.template_id)
        chosen = next((p for p in pages if workflow_id and same_workflow(p.url, workflow_id)), None)
        chosen = chosen or next((p for p in pages if "runninghub" in p.url), None) or (pages[0] if pages else None)
        if chosen is None:
            chosen = await s.context.new_page()
        for page in pages:
            if page is not chosen:
                with contextlib.suppress(Exception):
                    await page.close()   # 一个账号只留一个标签页
        s.page = chosen
        await self.label(s)

    async def label(self, s: Session, job: "Job | None" = None) -> None:
        """窗口标题：在跑某段时显示 [剧集简称 段号 · 别名]，否则只显示 [别名]。"""
        text = f"{self.cfg.title or self.cfg.name} {job.key} · {s.alias}" if job else s.alias
        with contextlib.suppress(Exception):
            await self.site.tag_title(s.context, s.page, text)

    async def editor_ready(self, s: Session, workflow_id: str, how: str, reload: bool = False) -> bool:
        site, E = self.site, self.E
        try:
            if reload:
                await s.page.reload(wait_until="domcontentloaded", timeout=90000)
            elif not same_workflow(s.page.url, workflow_id):
                await site.open_editor(s.page, workflow_id)
            frame = await E.ready_frame(s.page, self.cfg.output_node)
            if self.resume.get(s.alias):
                # 续查只需要画布和输出节点就绪；提交过的页面控件值和模板不同是正常的。
                # 之后若要在这页提交新段，run_job 填写前还会再核对模板。
                self.trace(s.alias, f"编辑页（{how}）", True, f"工作流 {workflow_id} 画布就绪（续查，不核对模板）")
                return True
            snapshot = await E.snapshot(frame, self.template)
            E.verify_graph(self.template, snapshot, against_template=True)
        except Exception as exc:   # noqa: BLE001  页面异常都按“这一种方式没成功”处理
            self.trace(s.alias, f"编辑页（{how}）", False, first_line(exc),
                       "submit_existing_editor.ready_frame 等不到画布，或模板已被改动")
            return False
        self.trace(s.alias, f"编辑页（{how}）", True, f"工作流 {workflow_id} 画布就绪，模板核对通过")
        return True

    async def open_ready_editor(self, s: Session) -> bool:
        """依次尝试：已记录的工作流 → 刷新 → 工作区里同名的 → 重新导入。"""
        site, record = self.site, s.record
        bad: set[str] = set()
        workflow_id = record.editors.get(self.template_id)
        if workflow_id:
            if await self.editor_ready(s, workflow_id, "已记录的工作流"):
                return True
            if await self.editor_ready(s, workflow_id, "刷新后", reload=True):
                return True
            bad.add(workflow_id)
            record.editors.pop(self.template_id, None)
            infra.save_record(record)
        existing = await site.find_existing_workflow(s.page, self.template_name)
        self.trace(s.alias, "工作区同名工作流", None, existing or "没有")
        if existing and existing not in bad and await self.editor_ready(s, existing, "工作区已有的"):
            record.editors[self.template_id] = existing
            infra.save_record(record)
            return True
        imported = await site.import_workflow(s.page, str(self.cfg.template))
        if not imported:
            self.trace(s.alias, "导入工作流", False, "没拿到新工作流编号",
                       "rh_site.import_workflow（导入按钮、确认弹窗、新编号的来源）")
            return False
        self.trace(s.alias, "导入工作流", True, f"新工作流 {imported}")
        if await self.editor_ready(s, imported, "新导入的"):
            record.editors[self.template_id] = imported
            infra.save_record(record)
            return True
        return False

    async def bring_up(self, cred: infra.Credential) -> Session:
        s = Session(cred, infra.load_record(cred.alias))
        site = self.site
        try:
            async with self.loading_slot():
                if not self.has_work(cred.alias):
                    s.idle = True
                    return s
                await self.attach_or_launch(s)
                if await site.needs_human(s.page):
                    await self.kill_account(s, "窗口出现人机验证")
                    return s
                state = await site.login_state(s.page)
                self.trace(s.alias, "登录状态", state != "unknown",
                           {"in": "已登录", "out": "未登录", "unknown": "打不开工作区"}[state],
                           "rh_site.login_state（首页登录弹窗的识别）")
                result, message = ("ok", "") if state == "in" else await site.login(
                    s.page, cred.username, cred.password)
                if state != "in":
                    self.trace(s.alias, "登录", result == "ok", message or result,
                               "rh_site.login（输入框、登录按钮、是否要勾协议）")
            if result == "human":
                await self.kill_account(s, f"需要人机验证：{message}")
                return s
            if result == "rejected":
                await self.kill_account(s, f"登录被拒：{message}")
                return s
            if result != "ok":
                self.bringup_failed(s, f"登录失败：{message or result}")
                return s
            same = await site.identity_matches(s.page, cred.username)
            self.trace(s.alias, "账号核对", same,
                       {True: "窗口里登录的就是这个账号", None: "无法判断（未校准，跳过）",
                        False: "窗口里登录的不是这个账号"}[same], "rh_site.identity_matches")
            if same is False:
                self.bringup_failed(s, "窗口里登录的不是这个账号")
                return s
            claimed, detail = await site.claim_daily(s.page)
            self.trace(s.alias, "每日积分", None if claimed == "unknown" else claimed != "unavailable",
                       {"claimed": "已领取", "already": "今天已领过", "unavailable": "页面上没有每日积分功能",
                        "unknown": "已调用，结果待确认"}[claimed] + f"（{detail}）",
                       "rh_site.claim_daily（看说明里的 result / failure 原文）")
            async with self.loading_slot():
                if not self.has_work(cred.alias):
                    s.idle = True
                    return s
                if not await self.open_ready_editor(s):
                    self.bringup_failed(s, "编辑页加载失败（已试：已记录的、刷新、同名、重新导入）")
                    return s
                await site.ensure_task_panel(s.page)
            s.ready = True
            self.bringup_failures = 0
            say("窗口就绪", s.alias)
        except Exception as exc:   # noqa: BLE001  单个窗口的意外不拖垮整批
            self.trace(s.alias, "准备窗口", False, first_line(exc))
            self.bringup_failed(s, first_line(exc))
        return s

    # ------------------------------------------------------------ 跑片段

    async def run_button_ready(self, s: Session, seconds: float) -> bool:
        if not self.run_selector:
            return False
        deadline = time.monotonic() + seconds
        while True:
            with contextlib.suppress(Exception):
                button = s.page.locator(self.run_selector).filter(visible=True)
                if (await button.count() == 1 and await button.is_enabled()
                        and not re.search(r"继续运行|continue", await button.inner_text(timeout=1800), re.I)):
                    return True
            if time.monotonic() >= deadline:
                return False
            await asyncio.sleep(2)

    async def run_job(self, s: Session, job: Job) -> str:
        """返回 free（可接下一段）/ busy / unclear / dead / paused / retry_page。"""
        E, cfg = self.E, self.cfg
        say(f"领到 {job.key}", s.alias)
        await self.label(s, job)
        details = dict(account=s.alias, workflow=urlsplit(s.page.url).path, output_node=cfg.output_node,
                       part=job.id, version=job.version, output=job.output)
        try:
            frame = await E.ready_frame(s.page, cfg.output_node)
            before = await E.snapshot(frame, self.template)
            E.verify_graph(self.template, before, against_template=True)
            current = await E.read_inputs(frame)
            actual = await E.fill(s.page, frame, job.payload(), current)
            after = await E.snapshot(frame, self.template)
            E.verify_graph(before, after)
            baseline = await E.preview(frame, cfg.output_node)
        except Exception as exc:   # noqa: BLE001
            reason = first_line(exc)
            if job.attempts == 0:
                job.attempts += 1
                append_log(cfg.log, "填写重试", **details, reason=reason)
                self.pending.appendleft(job)
                return "retry_page"
            append_log(cfg.log, "填写失败", **details, reason=reason)
            return "free"
        details.update(actual, requested_seconds=job.seconds, baseline=baseline)
        append_log(cfg.log, "读回通过", **details)

        try:
            task_id = await E.submit(s.page, self.run_selector, self.confirm_selector, cfg.log, details)
        except E.SubmitNotStarted as exc:
            self.pending.appendleft(job)
            if "未唯一匹配" in str(exc):
                self.fatal = f"运行按钮选择器需要校准（{cfg.tier}）：rh_site.RUN_SELECTORS"
                return "paused"
            if await self.run_button_ready(s, 90):
                return "free"
            s.keep_open, s.keep_reason = True, "运行按钮一直不可用（可能上一条还占着名额）"
            return "busy"
        except E.SubmitRejected as exc:
            append_log(cfg.log, "确认未受理", **details, reason=f"平台拒绝：{exc.message}")
            kind = self.site.classify_reject(exc.code, exc.message)
            if kind == "job":
                append_log(cfg.log, "平台拒绝", **details, reason=exc.message)
                return "free"
            self.pending.appendleft(job)
            # 2026-12-08：明确的账号限制直接删号，未受理的片段已回到队首。
            reason = {"credits": "积分不足", "human": "需要人机验证", "auth": "登录校验未通过"}[kind]
            await self.kill_account(s, f"提交 {job.key} 时{reason}：{exc.message}")
            return "dead"
        except E.SubmitUnconfirmed:
            s.keep_open = True
            s.keep_reason = f"{job.key} 已点运行但没拿到任务号。在这个窗口的任务历史里核对，再用 rh resolve 处理"
            s.record.busy = f"{job.key} 回执不明"
            infra.save_record(s.record)
            return "unclear"
        return await self.retrieve(s, job, task_id)

    async def retrieve(self, s: Session, job: Job, task_id: str) -> str:
        cfg = self.cfg
        say(f"{job.key} 已受理（任务 {task_id}），本窗口开始盯 #{cfg.output_node}", s.alias)
        s.record.busy = f"{job.key} {task_id}"
        infra.save_record(s.record)
        args = SimpleNamespace(
            log=cfg.log, editor_url=s.page.url, account=s.alias, task_id=str(task_id),
            run_selector=self.run_selector, interval=cfg.interval, timeout=cfg.timeout,
            duration_tolerance=cfg.duration_tolerance, require_audio=cfg.require_audio,
            download_timeout=cfg.download_timeout, cancel_after_verify=cfg.output_node == 161 and cfg.cancel_after_verify)
        released = False
        try:
            released = await self.R.run_on_page(s.page, args)
        except Exception as exc:   # noqa: BLE001
            say(f"{job.key} 取片过程出错：{first_line(exc)}", s.alias)
        state = job_states(read_log(cfg.log)).get(job.key, {})
        if state.get("state") == "failed" and self.step_down(job, state):
            state = dict(state, state="pending")
        if released or (state.get("state") in ("done", "failed", "pending") and await self.run_button_ready(s, 30)):
            s.record.busy = ""
            infra.save_record(s.record)
            say(f"{job.key} {STATE_CN.get(state.get('state'), '')}，窗口空出来了", s.alias)
            return "free"
        s.keep_open = True
        s.keep_reason = f"{job.key} 任务 {task_id} 还没处理完（{state.get('note', '')}），再运行 rh start 会接着续查"
        return "busy"

    def step_down(self, job: Job, state: dict) -> bool:
        """V2 的 0.5 MP 任务失败且无 #144 预览时降到 0.4 MP，接近 30 秒的长段交回分镜拆段。"""
        cfg = self.cfg
        if cfg.workflow != "v2" or cfg.output_node != 144 or job.mp != 0.5:
            return False
        if job.seconds >= 28:
            return False
        if state.get("platform_status") != "failed":
            return False
        if not state.get("note", "").startswith("任务已结束且无本次预览"):
            return False
        if state.get("stepdowns", 0):
            return False
        new_mp = 0.4
        append_log(cfg.log, "降分辨率重跑", part=job.id, version=job.version, mp=new_mp,
                   reason=f"platform_status=failed 且无本次预览；MP 从 {job.mp} 降到 {new_mp} 重跑")
        job.mp = new_mp
        job.attempts = 0
        self.pending.append(job)
        return True

    # ------------------------------------------------------------ 窗口生命周期

    async def finish(self, cred: infra.Credential, s: Session | None) -> None:
        try:
            if s and s.browser:
                if s.keep_open:
                    self.left_open.append((cred.alias, s.keep_reason or "待人工核对"))
                    say(f"窗口保留：{s.keep_reason}", cred.alias)
                elif self.cfg.keep_windows and not s.remove_profile:
                    say("窗口保留（批次设置了 keep_windows）", cred.alias)
                else:
                    await close_browser(s.browser, s.record)
                    say("窗口已关闭", cred.alias)
            if s and s.remove_profile:
                infra.remove_profile(cred.alias)
        except Exception as exc:   # noqa: BLE001
            say(f"关闭窗口时出错：{first_line(exc)}", cred.alias)
        finally:
            infra.release(cred.alias)

    async def work(self, s: Session) -> bool:
        """正常跑空时返回 True，允许该账号接手稍后放回队列的片段。"""
        for job, task_id in self.resume.pop(s.alias, []):
            await self.label(s, job)
            if await self.retrieve(s, job, task_id) != "free":
                return False
        while self.pending and not self.stopping():
            job = self.pending.popleft()
            outcome = await self.run_job(s, job)
            if outcome == "free":
                if s.record.busy:
                    s.record.busy = ""
                    infra.save_record(s.record)
                continue
            if outcome == "retry_page":
                if await self.editor_ready(s, s.record.editors.get(self.template_id, ""), "填写出错后刷新",
                                           reload=True):
                    continue
            return False
        await self.label(s)   # 这个窗口暂时没有在跑的段，标题回到只显示账号
        return True

    async def lane(self, prefer: str | None = None) -> None:
        while not self.stopping():
            if not prefer and not self.pending:
                return
            cred = self.claim(prefer)
            if cred is None:
                if prefer:
                    self.notes.append(f"[{prefer}] 有未取回的任务，但这个账号被别的批次占用或已不在账号表，暂未续查")
                    prefer = None   # 续查不了，这个窗口名额改去做待提交的段，不能空着退出
                    continue
                return
            prefer = None
            session = None
            reusable = False
            try:
                session = await self.bring_up(cred)
                reusable = await self.work(session) if session.ready else session.idle
            except Exception as exc:   # noqa: BLE001
                say(f"窗口出错：{first_line(exc)}", cred.alias)
                if session:
                    session.keep_open, session.keep_reason = True, f"意外错误：{first_line(exc)}"
            finally:
                await self.finish(cred, session)
            # 2026-12-06：另一个窗口可能晚些才把积分不足的片段放回队列。
            if reusable:
                self.tried.discard(cred.alias)

    async def close_idle_windows(self) -> None:
        """收尾：关掉登记过、但没有任何批次在用、也没有未取回任务的窗口。"""
        for record in infra.all_records():
            if not infra.browser_alive(record) or record.busy or infra.claim_owner(record.alias):
                continue
            if any(alias == record.alias for alias, _ in self.left_open):
                continue
            with contextlib.suppress(Exception):
                browser = await self.pw.chromium.connect_over_cdp(f"http://127.0.0.1:{record.port}")
                await close_browser(browser, record)
                say("关闭了闲置窗口", record.alias)

    async def main(self) -> None:
        from playwright.async_api import async_playwright
        self.loading = asyncio.Lock()
        total = len(self.pending) + sum(len(v) for v in self.resume.values())
        say(f"批次 {self.cfg.name}：待提交 {len(self.pending)} 段，待续查 {total - len(self.pending)} 段，"
            f"最多 {self.cfg.max_windows} 个窗口，档位 {self.cfg.tier}")
        if not self.run_selector and self.pending:
            self.fatal = f"rh_site.RUN_SELECTORS['{self.cfg.tier}'] 还没校准，先运行 rh doctor"
            say(self.fatal)
            return
        async with async_playwright() as playwright:
            self.pw = playwright
            lanes = [self.lane(prefer=alias) for alias in list(self.resume)]
            free = min(self.cfg.max_windows - len(lanes), len(self.pending))
            lanes += [self.lane() for _ in range(max(0, free))]
            await asyncio.gather(*lanes)
            await self.close_idle_windows()

    # ------------------------------------------------------------ 汇总

    def write_summary(self) -> str:
        states = job_states(read_log(self.cfg.log))
        lines = [f"# {self.cfg.name} 生产汇总（{infra.now()}）", ""]
        if self.fatal:
            lines += [f"**已停止：{self.fatal}**", ""]
        lines += ["| 片段 | 状态 | 账号 | 任务号 | 成片 | 说明 |", "| --- | --- | --- | --- | --- | --- |"]
        counts: dict[str, int] = {}
        for key, job in self.jobs.items():
            state = states.get(key, dict(state="pending", note=""))
            label = state_label(state, running=False)
            counts[label] = counts.get(label, 0) + 1
            output = job.output if state["state"] == "done" else ""
            lines.append(f"| {key} | {label} | {state.get('account') or ''} | "
                         f"{state.get('task_id') or ''} | {output} | {state.get('note', '')} |")
        lines += ["", "合计：" + "，".join(f"{label} {count}" for label, count in counts.items())]
        if self.deleted:
            lines += ["", "## 已删除的失效账号", *[
                f"- {alias}：{reason}{'' if removed else '（账号表里没找到唯一对应的行，未删除，请手动处理）'}"
                for alias, reason, removed in self.deleted]]
        if self.left_open:
            lines += ["", "## 保留开着的窗口", *[f"- [{a}]：{r}" for a, r in self.left_open]]
        if self.notes:
            lines += ["", "## 其他情况", *[f"- {n}" for n in self.notes]]
        text = "\n".join(lines) + "\n"
        summary_file(self.cfg).parent.mkdir(parents=True, exist_ok=True)
        summary_file(self.cfg).write_text(text, encoding="utf-8")
        return text


# ================================================================ 命令

def cmd_check(cfg) -> int:
    jobs, errors, warnings = check_batch(cfg)
    print_problems(errors, warnings)
    if errors:
        print(f"检查未通过：{len(errors)} 个错误。改好后再运行 check。")
        return 1
    print(f"检查通过：{len(jobs)} 个片段，模板 {cfg.template.name}，档位 {cfg.tier}，"
          f"账号顺序 {'从后往前' if cfg.account_order == 'from_end' else '从前往后'}，最多 {cfg.max_windows} 个窗口。")
    print(f"工作流：{cfg.workflow or '（批次直接指定模板）'}，输出节点 #{cfg.output_node}")
    for job in jobs:
        print(f"  {job.key}：{job.seconds:g} 秒，{job.mp:g} MP，{len(job.images)} 张图")
    return 0


def cmd_run(cfg, only) -> int:
    if not infra.try_lock(run_lock(cfg), f"run {cfg.name}"):
        owner = run_owner(cfg) or {}
        print(f"这个批次已经在运行（进程 {owner.get('pid')}）。用 rh status / rh wait 看进度。")
        return 3
    try:
        stop_file(cfg).unlink(missing_ok=True)
        jobs, errors, warnings = check_batch(cfg)
        print_problems(errors, warnings)
        if errors:
            return 1
        run = Run(cfg, jobs, only)
        try:
            asyncio.run(run.main())
        finally:
            print(run.write_summary(), flush=True)
        return 0 if not run.fatal else 1
    finally:
        infra.unlock(run_lock(cfg))


def cmd_start(cfg, only) -> int:
    owner = run_owner(cfg)
    if owner:
        print(f"这个批次已经在后台运行（进程 {owner.get('pid')}）。用 rh wait / rh status 看进度。")
        return 0
    if cmd_check(cfg):
        return 1
    out = output_file(cfg)
    out.parent.mkdir(parents=True, exist_ok=True)
    args = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "run", str(cfg.path)]
    if only:
        args += ["--only", ",".join(sorted(only))]
    with out.open("a", encoding="utf-8") as stream:
        stream.write(f"\n===== {infra.now()} start =====\n")
        stream.flush()
        infra.spawn_detached(args, stdout=stream)
    for _ in range(30):
        time.sleep(.5)
        if run_owner(cfg):
            print(f"已在后台开跑。运行输出：{out}\n下一步：rh wait {cfg.path.name}（有新成片就返回）")
            return 0
    print(f"后台进程没有起来，查看运行输出：{out}")
    return 1


def progress_line(jobs, states, running: bool) -> str:
    counts: dict[str, int] = {}
    for job in jobs:
        label = state_label(states.get(job.key, {}), running)
        counts[label] = counts.get(label, 0) + 1
    backend = "后台运行中" if running else "后台未在运行"
    parts = "，".join(f"{label} {count}" for label, count in counts.items())
    return f"进度：{parts}（共 {len(jobs)} 段）；{backend}"


def cmd_wait(cfg, minutes: float) -> int:
    jobs = light_jobs(cfg)
    keys = {j.key: j for j in jobs}
    path = seen_file(cfg)
    try:   # 记“片段:状态”，同一段状态变了（如回执不明→已完成）会再报一次
        seen = {x for x in json.loads(path.read_text(encoding="utf-8")) if ":" in x}
    except (OSError, ValueError):
        seen = set()
    deadline = time.monotonic() + minutes * 60
    while True:
        states = job_states(read_log(cfg.log))
        finished = {f"{k}:{st['state']}" for k, st in states.items()
                    if k in keys and st["state"] in ("done", "failed", "unclear")}
        new = sorted(finished - seen)
        running = bool(run_owner(cfg))
        if new or not running or time.monotonic() >= deadline:
            break
        time.sleep(10)
    for mark in new:
        key = mark.rsplit(":", 1)[0]
        state = states[key]
        if state["state"] == "done":
            seconds = f"，实测 {state['seconds']:.2f} 秒" if isinstance(state.get("seconds"), (int, float)) else ""
            print(f"【新成片】{key}：{keys[key].output}{seconds}")
        elif state["state"] == "failed":
            print(f"【失败】{key}：{state.get('note')}")
        else:
            print(f"【回执不明】{key}：账号 {state.get('account')}，窗口已保留，核对任务历史后用 rh resolve")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sorted(seen | set(new)), ensure_ascii=False), encoding="utf-8")
    print(progress_line(jobs, states, running))
    if not running:
        for key, state in states.items():
            if key in keys and state["state"] == "inflight":
                print(f"【待续查】{key}，任务号 {state['task_id']}（上次：{state['note']}）")
    if new:
        return 0
    if not running:
        print(f"后台已结束，汇总见：{summary_file(cfg)}")
        return 2
    print("这段时间没有新成片，再运行一次 rh wait 继续等。")
    return 1


def cmd_status(cfg) -> int:
    jobs = light_jobs(cfg)
    states = job_states(read_log(cfg.log))
    running = bool(run_owner(cfg))
    print(progress_line(jobs, states, running))
    print("\n| 片段 | 状态 | 账号 | 任务号 | 说明 |")
    for job in jobs:
        state = states.get(job.key, dict(state="pending", note=""))
        print(f"| {job.key} | {state_label(state, running)} | {state.get('account') or ''} | "
              f"{state.get('task_id') or ''} | {state.get('note', '')} |")
    windows = [r for r in infra.all_records() if infra.browser_alive(r)]
    print(f"\n开着的 RunningHub 窗口：{len(windows)} 个")
    for record in windows:
        owner = infra.claim_owner(record.alias)
        user = f"批次 {owner.get('owner')}" if owner else "没有批次在用"
        busy = f"，未取回 {record.busy}" if record.busy else ""
        print(f"- [{record.alias}] 端口 {record.port}，{user}{busy}")
    if any(not infra.claim_owner(r.alias) and not r.busy for r in windows):
        print("有闲置窗口，可运行 rh close 关掉。")
    return 0


def cmd_stop(cfg, now: bool) -> int:
    owner = run_owner(cfg)
    if not owner:
        print("这个批次没有在运行。")
        return 0
    if not now:
        stop_file(cfg).parent.mkdir(parents=True, exist_ok=True)
        stop_file(cfg).write_text(infra.now(), encoding="utf-8")
        print("已通知停止：不再派新片段，已提交的取完片后结束。")
        return 0
    pid = int(owner["pid"])
    if infra.WINDOWS:   # 不加 /T：浏览器是独立进程，不跟着结束，下次可续查
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        with contextlib.suppress(OSError):
            os.kill(pid, 15)
    print("已立即停止。已提交的任务下次 rh start 会按任务号续查。")
    return 0


def cmd_retry(cfg, keys: list[str]) -> int:
    jobs = {j.key: j for j in light_jobs(cfg)}
    states = job_states(read_log(cfg.log))
    code = 0
    for key in keys:
        state = states.get(key, {})
        if key not in jobs or state.get("state") != "failed":
            print(f"{key}：不是“失败”状态，不用重跑（当前：{STATE_CN.get(state.get('state', 'pending'))}）")
            code = 1
            continue
        if Path(jobs[key].output).exists():
            print(f"{key}：成片路径已有文件，先移走再重跑：{jobs[key].output}")
            code = 1
            continue
        job = jobs[key]
        append_log(cfg.log, "确认可重跑", part=job.id, version=job.version, reason="确认重跑")
        print(f"{key}：已允许重跑，下次 rh start 会重新提交。")
    return code


def cmd_resolve(cfg, key: str, task_id: str | None, not_accepted: bool) -> int:
    rows = read_log(cfg.log)
    state = job_states(rows).get(key, {})
    if state.get("state") == "submitting" and run_owner(cfg):
        print(f"{key} 正在提交、后台还在等任务号，先用 rh wait 等结果")
        return 1
    if state.get("state") not in ("unclear", "submitting"):
        print(f"{key} 不是“回执不明”状态（当前：{STATE_CN.get(state.get('state', 'pending'))}）")
        return 1
    pending = [r for r in rows if job_key(r.get("part"), r.get("version")) == key and r.get("status") == "待确认提交"]
    last = {k: v for k, v in pending[-1].items() if k not in ("time", "status")}
    if task_id:
        if not re.fullmatch(r"\d{8,}", task_id):
            print("任务号需要是完整的数字编号")
            return 1
        append_log(cfg.log, "平台已受理", **last, task_id=task_id, resolved_by_hand=True)
        print(f"{key}：已登记任务 {task_id}，下次 rh start 会在账号 {last.get('account')} 的窗口续查取片。")
    elif not_accepted:
        append_log(cfg.log, "确认未受理", **last, reason="已在任务历史核对：平台未受理")
        print(f"{key}：已登记为未受理，下次 rh start 会重新提交。")
    return 0


async def close_windows(account: str | None, force: bool) -> int:
    from playwright.async_api import async_playwright
    closed = 0
    async with async_playwright() as playwright:
        for record in infra.all_records():
            if account and record.alias != account:
                continue
            if not infra.browser_alive(record):
                continue
            owner = infra.claim_owner(record.alias)
            if owner and not force:
                print(f"[{record.alias}] 正在被批次 {owner.get('owner')} 使用，跳过")
                continue
            if record.busy and not force:
                print(f"[{record.alias}] 还有任务 {record.busy} 没取回，跳过（确定不要了再加 --force）")
                continue
            browser = await playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{record.port}")
            await close_browser(browser, record)
            print(f"[{record.alias}] 已关闭")
            closed += 1
    print(f"共关闭 {closed} 个窗口。")
    return 0


async def doctor(cfg, account: str | None, fill_key: str | None, keep: bool) -> int:
    """逐步自检，给校准用。哪一步打 ✘，就按提示只改 rh_site.py 对应的那一处。"""
    from playwright.async_api import async_playwright
    jobs, errors, warnings = check_batch(cfg)
    print_problems(errors, warnings)
    say(f"{'✔' if not errors else '✘'} 批次与任务文件：{len(jobs)} 个片段，{len(errors)} 个错误")
    creds = infra.load_credentials(cfg.credentials, cfg.account_order) if cfg.credentials.is_file() else []
    say(f"{'✔' if creds else '✘'} 账号表：认出 {len(creds)} 个账号"
        + ("" if creds else "\n    → 需要校准：rh_infra.parse_line（账号表每行的格式）"))
    try:
        run = Run(cfg, jobs, doctor=True)
    except FileNotFoundError as exc:
        say(f"✘ {exc}")
        return 1
    say(f"✔ Chrome：{run.chrome}")
    cred = run.claim(prefer=account)
    if not cred:
        say("✘ 没有可用账号（都被其他批次占用、已失效，或别名不对）")
        return 1
    say(f"✔ 占用账号 {cred.alias}（账号表第 {cred.line_no} 行）")
    ok = False
    async with async_playwright() as playwright:
        run.pw, run.loading = playwright, asyncio.Lock()
        s = None
        try:
            s = await run.bring_up(cred)
            ok = s.ready
            if ok:
                selector = run.run_selector
                if not selector:
                    run.trace(s.alias, f"运行按钮（{cfg.tier}）", False, "还没填选择器",
                              f"rh_site.RUN_SELECTORS['{cfg.tier}']")
                    ok = False
                else:
                    button = s.page.locator(selector).filter(visible=True)
                    count = await button.count()
                    enabled = count == 1 and await button.is_enabled()
                    run.trace(s.alias, f"运行按钮（{cfg.tier}）", enabled, f"匹配 {count} 个，可点击 {enabled}",
                              f"rh_site.RUN_SELECTORS['{cfg.tier}']")
                    ok = enabled
                cards = await s.page.locator(run.R.ROWS).filter(visible=True).count()
                run.trace(s.alias, "任务列表", None,
                          f"可见任务卡 {cards} 张（还没提交过任务时为 0 属正常；提交后必须可见，否则校准 rh_site.ensure_task_panel）")
                if ok and fill_key:
                    job = next((j for j in jobs if j.key == fill_key), None)
                    if not job:
                        run.trace(s.alias, "试填", False, f"批次里没有片段 {fill_key}")
                        ok = False
                    else:
                        frame = await run.E.ready_frame(s.page, cfg.output_node)
                        current = await run.E.read_inputs(frame)
                        actual = await run.E.fill(s.page, frame, job.payload(), current)
                        run.trace(s.alias, f"试填 {fill_key}（不提交）", True, f"读回 {actual}")
        except Exception as exc:   # noqa: BLE001
            say(f"✘ 自检中断：{first_line(exc)}", cred.alias)
            ok = False
        finally:
            if s:
                s.keep_open = keep or not ok
                s.keep_reason = "自检未通过，窗口留给你查看" if not ok else "自检要求保留"
            await run.finish(cred, s)
    say("自检全部通过" if ok else "自检未通过：按上面 ✘ 处的提示只改 rh_site.py 对应的地方，再运行 doctor")
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="RunningHub 批量生产", formatter_class=argparse.RawTextHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "start", "run", "wait", "status", "stop", "retry", "resolve", "doctor"):
        command = sub.add_parser(name)
        command.add_argument("batch", type=Path)
        if name in ("start", "run"):
            command.add_argument("--only", help="只跑这些片段，逗号分隔，例如 01_V1,02_V1")
        if name == "wait":
            command.add_argument("--minutes", type=float, default=8)
        if name == "stop":
            command.add_argument("--now", action="store_true")
        if name == "retry":
            command.add_argument("keys", nargs="+")
        if name == "resolve":
            command.add_argument("key")
            group = command.add_mutually_exclusive_group(required=True)
            group.add_argument("--task-id")
            group.add_argument("--not-accepted", action="store_true")
        if name == "doctor":
            command.add_argument("--account")
            command.add_argument("--fill", help="就绪后试填这个片段（不提交）")
            command.add_argument("--keep", action="store_true", help="自检通过也保留窗口")
    close = sub.add_parser("close")
    close.add_argument("--account")
    close.add_argument("--force", action="store_true")
    args = parser.parse_args()

    try:
        if args.command == "close":
            return asyncio.run(close_windows(args.account, args.force))
        cfg = load_batch(args.batch)
        only = {k.strip() for k in (getattr(args, "only", None) or "").split(",") if k.strip()} or None
        if args.command == "check":
            return cmd_check(cfg)
        if args.command == "start":
            return cmd_start(cfg, only)
        if args.command == "run":
            return cmd_run(cfg, only)
        if args.command == "wait":
            return cmd_wait(cfg, args.minutes)
        if args.command == "status":
            return cmd_status(cfg)
        if args.command == "stop":
            return cmd_stop(cfg, args.now)
        if args.command == "retry":
            return cmd_retry(cfg, args.keys)
        if args.command == "resolve":
            return cmd_resolve(cfg, args.key, args.task_id, args.not_accepted)
        if args.command == "doctor":
            return asyncio.run(doctor(cfg, args.account, args.fill, args.keep))
    except ImportError as exc:
        print(f"出错：{first_line(exc)}。需要先安装：python -m pip install playwright", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        print(f"出错：{first_line(exc)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
