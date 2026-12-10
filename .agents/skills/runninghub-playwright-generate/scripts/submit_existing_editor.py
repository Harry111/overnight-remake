"""Submit one reviewed job in an existing RunningHub Playwright editor.

Adapted from 游戏二创_两分钟测试/RunningHub生产.py.
The caller keeps ownership of account verification, page assignment and retrieval.
"""

import argparse
import asyncio
import hashlib
import json
import math
import re
import sys
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import Error, TimeoutError as PlaywrightTimeout, async_playwright

from rh_site import PREP_TIMEOUT_MS


APP = "(window.app ?? window.comfyAPI?.app?.app)"
# 旧版「多参做漫剧短片等.json」的节点编号。新工作流由 configure() 从模板里自动认出来。
LEGACY = dict(slots=(70, 35, 36, 37, 38, 39, 40, 41, 42), seconds=27, prompt=28, resolution=29)
SLOTS = LEGACY["slots"]
NODE_SECONDS, NODE_PROMPT, NODE_RES = LEGACY["seconds"], LEGACY["prompt"], LEGACY["resolution"]
INPUTS: dict = {}
EMPTY = (None, "", "None")


def detect_layout(template) -> dict:
    """从工作流 JSON 认出图槽、时长、提示词和分辨率节点。

    规则（适用于这一系列多参工作流）：参考图是接到 SetNode「ref-0、ref-1……」的 LoadImage，
    按编号排成 Picture 1、2……；提示词是接到 SetNode「prompt」的节点（控件名 prompt）；
    时长是接到 SetNode「duration」的节点（控件名 value）；分辨率是唯一的 ResolutionSelector。
    认不出来时退回旧版编号，旧版编号也对不上就报错，不带着错的设置去提交。
    """
    nodes = {int(n["id"]): n for n in template["nodes"]}
    links = {int(link[0]): link for link in template.get("links", [])}
    named: dict[str, int] = {}
    for node in nodes.values():
        if node.get("type") != "SetNode" or not node.get("widgets_values"):
            continue
        for item in node.get("inputs") or []:
            link = links.get(item.get("link")) if item.get("link") is not None else None
            if link:
                named[str(node["widgets_values"][0])] = int(link[1])

    refs = sorted((int(k.split("-", 1)[1]), v) for k, v in named.items()
                  if re.fullmatch(r"ref-\d+", k) and nodes.get(v, {}).get("type") == "LoadImage")
    resolution = [i for i, n in nodes.items() if n.get("type") == "ResolutionSelector"]
    found = dict(slots=tuple(v for _, v in refs), prompt=named.get("prompt"),
                 seconds=named.get("duration"), resolution=resolution[0] if len(resolution) == 1 else None)
    if (found["slots"] and [k for k, _ in refs] == list(range(len(refs)))
            and found["prompt"] in nodes and found["seconds"] in nodes and found["resolution"]
            and nodes[found["seconds"]].get("type") in ("PrimitiveFloat", "PrimitiveNode", "Float")):
        found["source"] = "自动识别"
        return found
    legacy_ok = (all(nodes.get(i, {}).get("type") == "LoadImage" for i in LEGACY["slots"])
                 and nodes.get(LEGACY["resolution"], {}).get("type") == "ResolutionSelector"
                 and LEGACY["prompt"] in nodes and LEGACY["seconds"] in nodes)
    if legacy_ok:
        return dict(LEGACY, source="旧版编号")
    raise RuntimeError("认不出这个工作流的图槽、提示词、时长或分辨率节点，需要先校准（见 doctor.md）")


def configure(template) -> dict:
    """按模板设置本模块用到的节点编号，返回识别结果。"""
    global SLOTS, NODE_SECONDS, NODE_PROMPT, NODE_RES, INPUTS
    layout = detect_layout(template)
    SLOTS = tuple(layout["slots"])
    NODE_SECONDS, NODE_PROMPT, NODE_RES = layout["seconds"], layout["prompt"], layout["resolution"]
    INPUTS = {
        **{node: {"image": 0} for node in SLOTS},
        NODE_SECONDS: {"value": 0},
        NODE_PROMPT: {"prompt": 0},
        NODE_RES: {"aspect_ratio": 0, "megapixels": 1},
    }
    return layout


INPUTS = {
    **{node: {"image": 0} for node in SLOTS},
    NODE_SECONDS: {"value": 0},
    NODE_PROMPT: {"prompt": 0},
    NODE_RES: {"aspect_ratio": 0, "megapixels": 1},
}


class SubmitNotStarted(RuntimeError):
    """还没点运行：按钮不唯一或不可用。平台没有收到任何请求。"""


class SubmitRejected(RuntimeError):
    """平台回执明确拒绝（HTTP 正常但 code 非 0），没有创建任务。"""

    def __init__(self, code, message):
        super().__init__(f"平台拒绝提交：{code} {message}".strip())
        self.code, self.message = code, message


class SubmitUnconfirmed(RuntimeError):
    """已点运行但没拿到任务号。受理情况不明，不能直接重复运行。"""


def record(log, status, **details):
    row = dict(time=datetime.now().astimezone().isoformat(timespec="seconds"),
               status=status, **details)
    line = json.dumps(row, ensure_ascii=False)
    with log.open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")
    print(line, flush=True)


def signature(data):
    return (
        sorted((int(n["id"]), n["type"], n.get("mode", 0)) for n in data["nodes"]),
        sorted(tuple(str(v) if i == 5 else int(v) for i, v in enumerate(link))
               for link in data["links"]),
    )


def widget_values(node, template_node):
    data = node.get("widgets_values")
    if isinstance(template_node.get("widgets_values"), dict) and not isinstance(data, dict):
        data = node.get("widgets_values_named", data)
    names = INPUTS.get(int(node["id"]), {})
    if isinstance(data, dict):
        return {key: val for key, val in data.items()
                if key not in names and key != "videopreview"}
    if isinstance(data, list):
        return [value for index, value in enumerate(data) if index not in names.values()]
    return [] if data is None else data


def comparable_properties(node):
    properties = dict(node.get("properties", {}))
    # This extension property mirrors the editable image widget and changes on upload.
    # The image widget itself is already checked as an authorized input below.
    if int(node["id"]) in SLOTS:
        properties.pop("guhaiImageValue", None)
    return properties


def verify_graph(template, current, *, against_template=False):
    if signature(template) != signature(current):
        raise RuntimeError("工作流节点、运行状态或连线不符")
    actual_nodes = {int(n["id"]): n for n in current["nodes"]}
    for source in template["nodes"]:
        node_id = int(source["id"])
        live = actual_nodes[node_id]
        source_props = comparable_properties(source)
        live_props = comparable_properties(live)
        if source_props != live_props:
            # Imported ComfyUI pages can add properties for UI-only controls.
            if not against_template or any(live_props.get(k) != v for k, v in source_props.items()):
                raise RuntimeError(f"节点 #{node_id} 属性不符")
        expected = widget_values(source, source)
        actual = widget_values(live, source)
        if expected == actual:
            continue
        if against_template:
            # Known serialization differences observed after import; additionally
            # compare the fully loaded canvas before and after replacing inputs.
            if isinstance(expected, dict) and isinstance(actual, dict):
                if all(key in actual and actual[key] == value for key, value in expected.items()):
                    continue
            if live["type"] == "SaveVideo" and isinstance(expected, list) and actual == expected + [""]:
                continue
            if live["type"] == "Fast Groups Bypasser (rgthree)" and expected == [] and actual == [{"toggled": True}]:
                continue
            if node_id in SLOTS and expected in ([], ["image"]) and actual in ([], ["image"]):
                continue
        raise RuntimeError(f"节点 #{node_id} 的非输入控件与基准不符")


async def snapshot(frame, template):
    keys = {
        str(n["id"]): list(n["widgets_values"])
        for n in template["nodes"] if isinstance(n.get("widgets_values"), dict)
    }
    return await frame.evaluate(f"""named => {{
      const g = {APP}.graph;
      const data = g.serialize();
      for (const n of data.nodes) {{
        const keys = named[n.id];
        if (keys && (!n.widgets_values || Array.isArray(n.widgets_values))) {{
          const live = g.getNodeById(n.id);
          n.widgets_values_named = Object.fromEntries(
            keys.flatMap(k => {{
              const w = live?.widgets?.find(item => item.name === k);
              return w ? [[k, w.value]] : [];
            }})
          );
        }}
      }}
      return data;
    }}""", keys)


async def ready_frame(page, output_node):
    required = {str(node): list(fields) for node, fields in INPUTS.items()}
    for node in SLOTS:
        required[str(node)].append("upload")
    required[str(output_node)] = ["videopreview"]
    deadline = asyncio.get_running_loop().time() + 180   # 2026-12-06：新账号冷启动实测约 142 秒才装入节点
    while asyncio.get_running_loop().time() < deadline:
        for frame in page.frames:
            if "comfyui" not in frame.url.lower() and frame != page.main_frame:
                continue
            try:
                ready = await frame.evaluate(f"""required => {{
                  const graph = {APP}?.graph;
                  return !!graph && Object.entries(required).every(([id, names]) => {{
                    const widgets = graph.getNodeById(Number(id))?.widgets;
                    return names.every(name =>
                      widgets?.some(w => w.name === name &&
                        (name !== 'upload' || typeof w.callback === 'function')));
                  }});
                }}""", required)
            except Error:
                continue
            if ready:
                await page.get_by_text("Thinking", exact=True).first.wait_for(
                    state="hidden", timeout=90000)
                return frame
        await asyncio.sleep(1)
    raise RuntimeError("编辑页未就绪，或模板所需节点和控件无法读取")


async def set_widget(frame, node, key, value):
    await frame.evaluate(f"""([id, name, value]) => {{
      const a = {APP}, n = a.graph.getNodeById(id);
      const w = n.widgets.find(item => item.name === name);
      w.value = value;
      if (w.inputEl) {{
        w.inputEl.value = value;
        w.inputEl.dispatchEvent(new Event('input', {{bubbles: true}}));
        w.inputEl.dispatchEvent(new Event('change', {{bubbles: true}}));
      }}
      w.callback?.(value, a.canvas, n);
    }}""", [node, key, value])


async def read_inputs(frame):
    return await frame.evaluate(f"""([slots, sec, text, res]) => {{
      const g = {APP}.graph;
      const get = (id, name) => g.getNodeById(id).widgets.find(w => w.name === name);
      const ratio = get(res, 'aspect_ratio');
      const options = ratio.options?.values;
      const choices = typeof options === 'function' ? options.call(ratio) : options;
      return {{
        prompt: get(text, 'prompt').value,
        seconds: get(sec, 'value').value,
        mp: get(res, 'megapixels').value,
        aspect: ratio.value,
        choices: Array.isArray(choices) ? choices : [],
        refs: slots.map(id => get(id, 'image').value),
      }};
    }}""", [list(SLOTS), NODE_SECONDS, NODE_PROMPT, NODE_RES])


def aspect_label(request, state):
    choices = set(choice for choice in [state["aspect"], *state["choices"]]
                  if isinstance(choice, str))
    if request in choices:
        return request
    matches = [label for label in choices if label.split(" ", 1)[0] == request]
    if len(matches) != 1:
        raise RuntimeError("画幅与编辑器控件的可用选项无法唯一匹配")
    return matches[0]


def editor_duration(seconds):
    return float(Decimal(str(seconds)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


async def fill(page, frame, job, before):
    images, hashes = job["images"], job["hashes"]
    target_aspect = aspect_label(job["aspect"], before)
    duration = editor_duration(job["seconds"])
    uploaded = {}
    for node, path, digest, current in zip(SLOTS, images, hashes, before["refs"]):
        if digest in str(current).lower():
            uploaded[digest] = current
        elif digest in uploaded:
            await set_widget(frame, node, "image", uploaded[digest])
        else:
            async with page.expect_file_chooser(timeout=15000) as chooser:
                await frame.evaluate(f"""id => {APP}.graph.getNodeById(id)
                    .widgets.find(w => w.name === 'upload').callback()""", node)
            await (await chooser.value).set_files(path)
            response = await frame.wait_for_function(f"""([id, digest]) => {{
              const val = {APP}.graph.getNodeById(id).widgets.find(w => w.name === 'image').value;
              return typeof val === 'string' && val.toLowerCase().includes(digest) && val;
            }}""", arg=[node, digest], timeout=45000)
            uploaded[digest] = await response.json_value()

    for node, value in zip(SLOTS[len(images):], before["refs"][len(images):]):
        if value not in EMPTY:
            await set_widget(frame, node, "image", "None")

    for node, name, value in ((NODE_PROMPT, "prompt", job["prompt"]), (NODE_SECONDS, "value", duration),
                              (NODE_RES, "aspect_ratio", target_aspect), (NODE_RES, "megapixels", job["mp"])):
        await set_widget(frame, node, name, value)

    actual = await read_inputs(frame)
    if (actual["prompt"] != job["prompt"] or actual["aspect"] != target_aspect
            or not math.isclose(float(actual["seconds"]), duration, abs_tol=1e-6)
            or not math.isclose(float(actual["mp"]), job["mp"], abs_tol=1e-6)):
        raise RuntimeError("页面读回的全文、时长、画幅或 MP 与已审输入不符")
    if (any(digest not in str(value).lower() for digest, value in zip(hashes, actual["refs"]))
            or any(value not in EMPTY for value in actual["refs"][len(images):])):
        raise RuntimeError("页面读回的图序或未用图槽不符")
    return dict(seconds=actual["seconds"], aspect=actual["aspect"], mp=actual["mp"],
                image_count=len(images))


async def preview(frame, node):
    return await frame.evaluate(f"""id => {{
      const p = {APP}.graph.getNodeById(id).widgets
        .find(w => w.name === 'videopreview')?.value?.params;
      return p?.objectKey || p?.filename || null;
    }}""", node)


async def submit(page, selector, confirmation, log, details):
    button = page.locator(selector).filter(visible=True)
    count = await button.count()
    # 2026-11-29：刷新后画布可能先就绪，等运行按钮出现后仍要核对唯一性。
    if count == 0:
        try:
            await button.first.wait_for(state="visible", timeout=PREP_TIMEOUT_MS)
        except PlaywrightTimeout:
            pass
        count = await button.count()
    if count != 1:
        raise SubmitNotStarted("运行档位按钮未唯一匹配")
    if not await button.is_enabled():
        raise SubmitNotStarted("运行档位按钮不可用")

    response = asyncio.get_running_loop().create_future()

    def receive(result):
        if (not response.done() and result.request.method == "POST"
                and urlsplit(result.url).hostname in {"runninghub.ai", "www.runninghub.ai"}
                and urlsplit(result.url).path.rstrip("/").endswith("/task/create")):
            response.set_result(result)

    page.on("response", receive)
    record(log, "待确认提交", **details)
    rejected = None
    try:
        await button.click(timeout=16000)
        if confirmation:
            confirm = page.locator(confirmation).filter(visible=True)
            for _ in range(15):
                if response.done():
                    break
                count = await confirm.count()
                if count > 1:
                    raise RuntimeError("确认按钮未唯一匹配，需查原账号任务历史")
                if count == 1:
                    await confirm.click(timeout=5000)
                    break
                await asyncio.sleep(.3)
        result = await asyncio.wait_for(response, timeout=35)
        data = await result.json()
        if not isinstance(data, dict):
            raise ValueError("提交回执不是预期的 JSON 对象")
        if result.ok and str(data.get("code")) == "0":
            match = re.search(r'"taskId"\s*:\s*"?(\d{8,})', json.dumps(data))
            if match:
                record(log, "平台已受理", **details, task_id=match.group(1))
                return match.group(1)
            record(log, "提交返回但无已确认任务号", **details, code=data.get("code"))
        elif result.ok:
            message = str(data.get("msg") or data.get("message") or "")[:200]
            record(log, "提交返回但无已确认任务号", **details, code=data.get("code"), msg=message)
            rejected = SubmitRejected(data.get("code"), message)
        else:
            record(log, "提交返回但无已确认任务号", **details, code=data.get("code"), http=result.status)
    except (Error, ValueError, asyncio.TimeoutError, RuntimeError):
        record(log, "提交回执未确认", **details)
    finally:
        page.remove_listener("response", receive)
    if rejected:
        raise rejected
    raise SubmitUnconfirmed("未拿到本次任务号。先看原账号任务历史，切勿按一次超时重复运行")


def load_job(path):
    spec = json.loads(path.read_text(encoding="utf-8-sig"))
    images = [(path.parent / name).resolve() for name in spec["images"]]
    if not 1 <= len(images) <= len(SLOTS):
        raise ValueError(f"参考图需为 1 到 {len(SLOTS)} 张")
    prompt = (path.parent / spec["prompt_file"]).read_text(encoding="utf-8-sig")
    seconds, mp = float(spec["seconds"]), float(spec["megapixels"])
    if not prompt.strip() or not all(math.isfinite(n) and n > 0 for n in (editor_duration(seconds), mp)):
        raise ValueError("提示词、时长或 MP 无效")
    return dict(
        id=spec["id"], version=spec["version"],
        output=str((path.parent / spec["output"]).resolve()),
        prompt=prompt, images=images,
        hashes=[hashlib.sha256(file.read_bytes()).hexdigest() for file in images],
        seconds=seconds, mp=mp, aspect=spec["aspect"],
    )


def same_editor(url, requested):
    current, target = urlsplit(url), urlsplit(requested)
    return (current.scheme, current.hostname, current.path.rstrip("/")) == (
        target.scheme, target.hostname, target.path.rstrip("/"))


async def run(args):
    endpoint = urlsplit(args.cdp)
    page_url = urlsplit(args.editor_url)
    if (endpoint.scheme != "http" or endpoint.hostname not in {"127.0.0.1", "localhost", "::1"}
            or page_url.scheme != "https" or page_url.hostname not in {"runninghub.ai", "www.runninghub.ai"}
            or "/workflow/" not in page_url.path):
        raise ValueError("请提供本机 CDP HTTP 地址和实际 RunningHub 工作流编辑页 URL")

    template = json.loads(args.template.read_text(encoding="utf-8-sig"))
    configure(template)
    if not any(n["id"] == args.output_node and n["type"] == "VHS_VideoCombine"
               for n in template["nodes"]):
        raise ValueError("模板中没有指定的 Video Combine 输出节点")
    job = load_job(args.job) if args.job else None
    details = dict(account=args.account, workflow=page_url.path, output_node=args.output_node)
    if job:
        details.update(part=job["id"], version=job["version"], output=job["output"])

    async with async_playwright() as playwright:
        browser = await playwright.chromium.connect_over_cdp(args.cdp)
        pages = [page for context in browser.contexts for page in context.pages
                 if same_editor(page.url, args.editor_url)]
        if len(pages) != 1:
            raise RuntimeError("目标编辑页未唯一匹配。请核对 CDP 会话及工作流地址")
        page = pages[0]
        frame = await ready_frame(page, args.output_node)
        before = await snapshot(frame, template)
        verify_graph(template, before, against_template=True)
        record(args.log, "画布就绪并通过模板核对", **details)
        current = await read_inputs(frame)
        if args.check_only:
            if job:
                aspect_label(job["aspect"], current)
            return
        if args.submit and args.log.is_file():
            prior = [json.loads(line) for line in args.log.read_text(encoding="utf-8").splitlines()]
            submitted = [r["status"] for r in prior if r.get("part") == job["id"]
                         and r.get("version") == job["version"]
                         and r.get("status") in {"待确认提交", "平台已受理", "确认未受理"}]
            if submitted and submitted[-1] != "确认未受理":
                raise RuntimeError("同一片段版本已有提交记录，请先查原账号任务历史")

        actual = await fill(page, frame, job, current)
        after = await snapshot(frame, template)
        verify_graph(before, after)
        baseline = await preview(frame, args.output_node)
        details.update(actual, requested_seconds=job["seconds"], baseline=baseline)
        record(args.log, "读回通过", **details)
        if args.submit:
            await submit(page, args.run_selector, args.confirm_selector, args.log, details)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cdp", required=True)
    parser.add_argument("--editor-url", required=True)
    parser.add_argument("--account", required=True, help="已核对的账号别名")
    parser.add_argument("--template", type=Path, required=True)
    parser.add_argument("--output-node", type=int, required=True, choices=(144, 161))
    parser.add_argument("--job", type=Path)
    parser.add_argument("--log", type=Path, required=True)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--check-only", action="store_true", help="只核对已打开的编辑页")
    modes.add_argument("--submit", action="store_true", help="读回通过后点击运行")
    parser.add_argument("--run-selector", help="对应已授权档位的唯一可见运行按钮 CSS")
    parser.add_argument("--confirm-selector", help="若该档位需要二次确认，指定唯一可见确认按钮 CSS")
    args = parser.parse_args()
    if not args.check_only and not args.job:
        parser.error("填写需要 --job")
    if args.submit and not args.run_selector:
        parser.error("--submit 需要 --run-selector")
    try:
        asyncio.run(run(args))
    except (Error, OSError, RuntimeError, TypeError, ValueError, KeyError, ArithmeticError) as exc:
        print(f"{type(exc).__name__}: {str(exc).splitlines()[0]}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
