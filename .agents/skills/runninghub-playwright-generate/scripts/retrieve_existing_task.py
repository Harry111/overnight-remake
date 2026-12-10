"""Retrieve one accepted RunningHub task through its existing Playwright editor.

#144 流程：等任务自己停下（多参工作流会在 #151 CR Font File List 报错停下，这是预期的），
确认 #144 上是本次任务的预览后，直接按预览地址下载（不走浏览器下载事件，网速慢也不会被卡），
下载失败才退回 Save preview。不再中途取消任务。
"""

import argparse
import asyncio
import json
import math
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from playwright.async_api import Error, async_playwright

from submit_existing_editor import APP, record, same_editor


ROWS = ".rh-task-item, .history-item"
CANCELLED = re.compile(r"已取消|取消成功|已停止|\bcancell?ed\b", re.I)
FAILED = re.compile(r"任务失败|生成失败|执行失败|任务超时|\b(?:failed|timed out)\b", re.I)
TERMINAL_STATES = {"cancelled", "failed", "finished"}
ACTIVE = re.compile(r"生成中|运行中|执行中|排队中|等待中|\b(?:running|queued|pending|generating)\b", re.I)
TERMINAL = re.compile(
    r"已完成|已结束|执行成功|生成成功|任务成功|\b(?:completed|finished|success|succeeded)\b", re.I
)
CANCEL_NAME = re.compile(r"^(?:取消(?:任务|生成)?|停止(?:任务|生成)?|Cancel(?: task)?|Stop(?: task)?)$", re.I)
CONFIRM_NAME = re.compile(r"^(?:确认取消|确定取消|是[，,]?取消|取消任务|确定|确认|Yes|OK|Confirm(?: cancellation)?)$", re.I)


def read_records(log):
    # Concurrent editors can append to the run log while this task is polling.
    lines = log.read_text(encoding="utf-8-sig").splitlines(keepends=True)
    return [json.loads(line) for line in lines if line.strip() and line.endswith("\n")]


def receipt_for(rows, task_id):
    matches = [i for i, row in enumerate(rows) if row.get("status") == "平台已受理"
               and str(row.get("task_id")) == task_id]
    if len(matches) != 1:
        raise ValueError("日志中需要一条唯一的「平台已受理」记录")
    index = matches[0]
    return rows[index], rows[index + 1:]


def ensure_assigned(log, task):
    current, later = receipt_for(read_records(log), str(task["task_id"]))
    if any(row.get("workflow") == current["workflow"] and row.get("account") == current["account"]
           and row.get("status") in {"待确认提交", "平台已受理"} for row in later):
        raise RuntimeError("原编辑页已有后续提交记录，不能用该页的预览判断本任务归属")


async def find_frame(page, node):
    deadline = monotonic() + 60
    while monotonic() < deadline:
        for frame in page.frames:
            if frame != page.main_frame and "comfyui" not in frame.url.lower():
                continue
            try:
                found = await frame.evaluate(f"""id => {{
                    const n = {APP}?.graph?.getNodeById(id);
                    return !!n?.widgets?.some(w => w.name === 'videopreview') &&
                      typeof n.getExtraMenuOptions === 'function';
                }}""", node)
                if found:
                    return frame
            except Error:
                continue
        await asyncio.sleep(1)
    raise RuntimeError(f"原编辑页的 #{node} 预览控件未就绪")


async def preview(frame, node):
    return await frame.evaluate(f"""id => {{
        const p = {APP}.graph.getNodeById(id).widgets
            .find(w => w.name === 'videopreview')?.value?.params;
        return {{
            key: p?.objectKey || p?.filename || null,
            seconds: p?.metadata?.duration ?? null,
            task_id: p?.taskId ?? p?.task_id ?? null,
        }};
    }}""", node)


async def task_state(page, task_id):
    pattern = re.compile(rf"(?<!\d){re.escape(task_id)}(?!\d)")
    cards = page.locator(ROWS).filter(has_text=pattern, visible=True)
    if await cards.count() != 1:
        return "unknown", None
    text = await cards.inner_text(timeout=1800)
    if ACTIVE.search(text):
        return "active", cards
    if CANCELLED.search(text):
        return "cancelled", cards
    if FAILED.search(text):
        return "failed", cards
    if TERMINAL.search(text):
        return "finished", cards
    return "unknown", cards


def belongs_to_task(item, task, state, tolerance):
    if not item["key"] or item["key"] == task["baseline"]:
        return False
    reported = item["task_id"]
    if reported is not None:
        if str(reported) != str(task["task_id"]):
            return False
    elif state == "unknown":
        return False
    return (task["output_node"] != 161 or item["seconds"] is None
            or abs(float(item["seconds"]) - float(task["seconds"])) <= tolerance)


PREVIEW_URL_JS = f"""id => {{
    const a = {APP}, n = a.graph.getNodeById(id);
    const w = n?.widgets?.find(x => x.name === 'videopreview');
    const el = w?.videoEl || w?.element?.querySelector?.('video') || n?.videoContainer?.querySelector?.('video');
    let src = el?.currentSrc || el?.src || '';
    if (!src || src.startsWith('blob:')) {{
        const p = w?.value?.params;
        if (!p) return null;
        const q = new URLSearchParams();
        for (const [k, v] of Object.entries(p)) if (v != null && typeof v !== 'object') q.set(k, v);
        src = a.api?.apiURL ? a.api.apiURL('/view?' + q) : '/view?' + q;
    }}
    return new URL(src, location.href).href;
}}"""


async def fetch_preview(page, frame, node, partial, timeout):
    """按 #144 预览的地址直接下载到 partial。成功返回 True，拿不到地址或下载失败返回 False。"""
    try:
        url = await frame.evaluate(PREVIEW_URL_JS, node)
    except Error:
        return False
    if not url or not url.startswith("http"):
        return False
    try:
        resp = await page.context.request.get(url, timeout=timeout * 1000)
    except Error:
        return False
    if not resp.ok or "text/html" in (resp.headers.get("content-type") or ""):
        return False
    body = await resp.body()
    if not body:
        return False
    partial.write_bytes(body)
    return True


async def save_preview(page, frame, node, target, key, timeout=600):
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError(f"成片路径已有文件：{target}")
    with tempfile.NamedTemporaryFile(prefix=f".{target.stem}.", suffix=".partial.mp4",
                                     dir=target.parent, delete=False) as file:
        partial = Path(file.name)
    try:
        current = await preview(frame, node)
        if current["key"] != key:
            raise RuntimeError("Preview changed before download")
        if await fetch_preview(page, frame, node, partial, timeout):
            if target.exists():
                raise FileExistsError(f"成片路径已有文件：{target}")
            partial.rename(target)
            return
        async with page.expect_download(timeout=timeout * 1000) as result:
            await frame.evaluate(f"""([id, key]) => {{
                const a = {APP}, n = a.graph.getNodeById(id), menu = [];
                const item = n.widgets.find(w => w.name === 'videopreview')?.value?.params;
                if ((item?.objectKey || item?.filename) !== key) {{
                    throw new Error('Preview changed before Save preview');
                }}
                n.getExtraMenuOptions(a.canvas, menu);
                const save = menu.find(x => x?.content === 'Save preview');
                if (!save) throw new Error('Save preview unavailable');
                save.callback();
            }}""", [node, key])
        await (await result.value).save_as(partial)
        if partial.stat().st_size <= 0:
            raise RuntimeError("下载结果为空")
        if target.exists():
            raise FileExistsError(f"成片路径已有文件：{target}")
        partial.rename(target)
    finally:
        partial.unlink(missing_ok=True)


def event(args, task, status, **fields):
    record(args.log, status, **{k: task[k] for k in
           ("task_id", "account", "workflow", "part", "version", "output_node", "output")}, **fields)


async def watch_preview(page, frame, task, args, target, deadline):
    terminal_seen = False
    failures = 0
    while True:
        ensure_assigned(args.log, task)
        state, _ = await task_state(page, str(task["task_id"]))
        item = await preview(frame, task["output_node"])
        # #144：任务还在跑就不取，等它自己停下（预期在 #151 报错）再下载。
        settled = task["output_node"] != 144 or state in TERMINAL_STATES
        if settled and belongs_to_task(item, task, state, args.duration_tolerance):
            event(args, task, "开始下载")
            try:
                await save_preview(page, frame, task["output_node"], target, item["key"],
                                   getattr(args, "download_timeout", 600))
            except (Error, RuntimeError) as error:
                failures += 1
                event(args, task, "取片待重试", reason=str(error).splitlines()[0])
                if failures >= 3 or monotonic() >= deadline:
                    return False
            else:
                event(args, task, "预览已保存", preview=item["key"], bytes=target.stat().st_size)
                return True
        elif state in TERMINAL_STATES:
            if terminal_seen:   # 停下了却没有本次预览：报错不在 #151 之后，是真失败
                event(args, task, "任务已结束且无本次预览", platform_status=state)
                return False
            terminal_seen = True
            # Check once more after the status change. The canvas can refresh after the task card.
            await asyncio.sleep(min(args.interval, 2))
            continue
        if monotonic() >= deadline:
            event(args, task, "等待超时，按原任务号续查")
            return False
        await asyncio.sleep(min(args.interval, max(0, deadline - monotonic())))


async def cancel_exact_task(page, args, task):
    state, card = await task_state(page, str(task["task_id"]))
    if state != "active":
        return state in TERMINAL_STATES
    await card.hover(timeout=3000)
    control = card.locator(
        ".rh-cancel-btn, button[title*='取消'], button[aria-label*='取消'],"
        "[role=button][aria-label*='取消'], [role=button][title*='取消']"
    ).filter(visible=True)
    if not await control.count():
        control = card.get_by_role("button", name=CANCEL_NAME).filter(visible=True)
    if not await control.count():
        control = card.get_by_text(CANCEL_NAME).filter(visible=True)
    if await control.count() != 1:
        event(args, task, "取消控件未唯一定位")
        return False

    async def get_cancel_dialogs():
        text = re.compile(r"取消|Cancel", re.I)
        matches = page.get_by_role("dialog").filter(has_text=text, visible=True)
        if await matches.count():
            return matches
        return page.locator(".ant-modal").filter(has_text=text, visible=True)

    if await (await get_cancel_dialogs()).count():
        event(args, task, "已有取消弹窗，待核对")
        return False
    event(args, task, "待确认取消")
    await control.click(timeout=3500)
    until = monotonic() + 4
    while monotonic() < until:
        dialogs = await get_cancel_dialogs()
        count = await dialogs.count()
        if count > 1:
            event(args, task, "取消确认弹窗未唯一定位")
            return False
        if count == 1:
            confirm = dialogs.get_by_role("button", name=CONFIRM_NAME).filter(visible=True)
            if await confirm.count() == 1:
                await confirm.click(timeout=3000)
                event(args, task, "取消请求已发出")
                return True
        state, _ = await task_state(page, str(task["task_id"]))
        if state in TERMINAL_STATES:
            event(args, task, "任务已结束", platform_status=state)
            return True
        await asyncio.sleep(.2)
    if not await (await get_cancel_dialogs()).count():
        # Some versions submit the cancellation directly from the task card.
        event(args, task, "已点击任务取消，待核对终态")
        return True
    event(args, task, "取消确认未完成")
    return False


def inspect_video(path, task, tolerance, require_audio):
    raw = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration:stream=codec_type,width,height:stream_disposition=attached_pic",
        "-of", "json", str(path)
    ])
    info = json.loads(raw)
    streams = info["streams"]
    video = next((s for s in streams if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = any(s["codec_type"] == "audio" for s in streams)
    seconds = float(info["format"]["duration"])
    if video is None or not math.isfinite(seconds) or seconds <= 0:
        raise RuntimeError("文件缺少有效视频流或时长")
    if require_audio and not audio:
        raise RuntimeError("本次要求有音轨，下载文件没有音轨")
    width, height = video["width"], video["height"]
    aspect = re.match(r"^([1-9]\d*):([1-9]\d*)\b", task["aspect"])
    if aspect:
        expected = int(aspect[1]) / int(aspect[2])
        if not math.isclose(width / height, expected, rel_tol=.05):
            raise RuntimeError(f"成片画幅 {width}×{height} 与设置 {task['aspect']} 不符")
    if abs(seconds - float(task["seconds"])) > tolerance:
        raise RuntimeError(f"实测时长 {seconds:.3f} 秒与页面读回时长 {task['seconds']} 秒不符")
    subprocess.run([
        "ffmpeg", "-v", "error", "-xerror", "-nostdin", "-i", str(path),
        "-map", "0:V:0", "-map", "0:a?", "-f", "null", "-"
    ], stdout=subprocess.DEVNULL, check=True)
    return dict(actual_seconds=seconds, width=width, height=height, audio=audio)


async def confirm_release(page, args, task, deadline, verified=False):
    reported = None
    idle_reads = 0
    while True:
        state, _ = await task_state(page, str(task["task_id"]))
        if state in TERMINAL_STATES:
            if reported != state:
                event(args, task, "任务已结束", platform_status=state)
                reported = state
                deadline = min(deadline, monotonic() + 20)
            if args.run_selector:
                run = page.locator(args.run_selector).filter(visible=True)
                if (await run.count() == 1 and await run.is_enabled()
                        and not re.search(r"继续运行|continue", await run.inner_text(timeout=1800), re.I)):
                    event(args, task, "运行按钮已恢复")
                    return True
            if not args.run_selector or monotonic() >= deadline:
                event(args, task, "换单前仍需核对运行按钮")
                return False
        else:
            # 2026-12-01: after verified #161 output the site can remove the completed card.
            # Confirm the live Run button twice and require no visible active task before releasing.
            if verified and task["output_node"] == 161 and state == "unknown" and args.run_selector:
                run = page.locator(args.run_selector).filter(visible=True)
                idle = (await run.count() == 1 and await run.is_enabled()
                        and not re.search(r"继续运行|continue", await run.inner_text(timeout=1800), re.I)
                        and not await page.locator(ROWS).filter(has_text=ACTIVE, visible=True).count())
                idle_reads = idle_reads + 1 if idle else 0
                if idle_reads >= 2:
                    event(args, task, "运行按钮已恢复", reason="已取片验片，平台已移除任务卡且无可见在跑任务")
                    return True
            else:
                idle_reads = 0
            if monotonic() >= deadline:
                event(args, task, "终态或名额待核对，按原任务号续查")
                return False
        await asyncio.sleep(min(args.interval, max(0, deadline - monotonic())))


def load_task(args):
    editor = urlsplit(args.editor_url)
    task, later = receipt_for(read_records(args.log), args.task_id)
    if task["account"] != args.account or task["workflow"].rstrip("/") != editor.path.rstrip("/"):
        raise ValueError("账号或编辑页与提交回执不符")
    if task["output_node"] not in (144, 161) or "baseline" not in task:
        raise ValueError("提交回执缺少支持的输出节点或旧预览标识")
    if args.cancel_after_verify and task["output_node"] != 161:
        raise ValueError("--cancel-after-verify 只用于 #161")
    target = Path(task["output"])
    events = [r for r in later if str(r.get("task_id")) == args.task_id]
    previous = {r["status"] for r in events}
    saved = next((r for r in reversed(events) if r["status"] == "预览已保存"), None)
    if target.exists() != bool(saved) or (saved and (
            saved["output"] != task["output"] or not target.is_file()
            or target.stat().st_size != saved["bytes"])):
        raise RuntimeError("成片文件与下载日志不一致，先核对该路径再续查")
    return task, target, previous, saved


async def run_on_page(page, args):
    """在已经打开的原编辑页上续查一条任务：取片、取消、验片、确认名额释放。

    返回 True 表示本条完成且运行按钮已恢复；False 表示需要按日志最新状态续查。
    """
    task, target, previous, saved = load_task(args)
    deadline = monotonic() + args.timeout
    if not saved:
        ensure_assigned(args.log, task)
        frame = await find_frame(page, task["output_node"])
        if not await watch_preview(page, frame, task, args, target, deadline):
            return False

    cancel_sent = bool(previous & {"取消请求已发出", "已点击任务取消，待核对终态"})

    try:
        metadata = await asyncio.to_thread(inspect_video, target, task, args.duration_tolerance,
                                           args.require_audio)
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        event(args, task, "本地技术检查未通过", reason=str(exc).splitlines()[0])
        if task["output_node"] == 144:
            await confirm_release(page, args, task, min(deadline, monotonic() + 20))
        raise
    event(args, task, "本地技术检查通过", **metadata)
    if args.cancel_after_verify and not cancel_sent and "待确认取消" not in previous:
        await cancel_exact_task(page, args, task)
    return await confirm_release(page, args, task, deadline, verified=True)


async def run(args):
    endpoint, editor = urlsplit(args.cdp), urlsplit(args.editor_url)
    if endpoint.scheme != "http" or endpoint.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("需要本机浏览器 CDP 地址")
    if (editor.scheme != "https" or editor.hostname not in {"runninghub.ai", "www.runninghub.ai"}
            or "/workflow/" not in editor.path):
        raise ValueError("需要原 RunningHub 工作流编辑页地址")
    load_task(args)

    async with async_playwright() as playwright:
        browser = await playwright.chromium.connect_over_cdp(args.cdp)
        pages = [p for context in browser.contexts for p in context.pages
                 if same_editor(p.url, args.editor_url)]
        if len(pages) != 1:
            raise RuntimeError("原编辑页未唯一匹配")
        return await run_on_page(pages[0], args)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cdp", required=True, help="已打开的可见浏览器的本机 CDP 地址")
    parser.add_argument("--editor-url", required=True, help="原工作流编辑页地址")
    parser.add_argument("--account", required=True, help="已核对的原账号别名")
    parser.add_argument("--task-id", required=True, help="平台已受理的原任务号")
    parser.add_argument("--log", type=Path, required=True, help="提交脚本使用的 JSONL 日志")
    parser.add_argument("--run-selector", help="原档位唯一可见运行按钮，用于核对名额")
    parser.add_argument("--interval", type=float, default=10)
    parser.add_argument("--timeout", type=float, default=2200)
    parser.add_argument("--duration-tolerance", type=float, default=.9)
    parser.add_argument("--download-timeout", type=float, default=600, help="下载成片最多等多少秒")
    parser.add_argument("--require-audio", action="store_true")
    parser.add_argument("--cancel-after-verify", action="store_true", help="#161 验片后取消仍在运行的任务")
    args = parser.parse_args()
    if not re.fullmatch(r"\d{8,}", args.task_id):
        parser.error("任务号需要是完整数字编号")
    if not all(math.isfinite(n) and n > 0 for n in (args.interval, args.timeout, args.duration_tolerance)):
        parser.error("检查间隔、等待时长、时长容差需为有效正数")
    try:
        return 0 if asyncio.run(run(args)) else 2
    except (Error, OSError, RuntimeError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        print(f"{type(exc).__name__}: {str(exc).splitlines()[0]}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
