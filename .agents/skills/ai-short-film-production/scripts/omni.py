"""Submit a complete episode or scene and project brief to Qwen Omni."""
import argparse
import base64
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT.parents[2] / "config"
MODEL = "qwen3.8-omni-flash"
DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"


def read(path):
    return path.read_text(encoding="utf-8-sig").strip()


def video_url(source):
    if source.startswith("https://"):
        return source
    path = Path(source)
    if path.suffix.lower() != ".mp4":
        raise ValueError("本地视频请使用带原音的 MP4")
    if 4 * ((path.stat().st_size + 2) // 3) >= 10_000_000:
        raise ValueError("视频编码后超过请求大小限制，请优先压缩完整集或整场，或使用已授权的完整视频链接")
    return "data:video/mp4;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def h3_rules():
    refs = ROOT / "references"
    source = read(refs / "source-analysis.md")
    rules = source.split("## 发送给 Omni 的写稿规则\n", 1)[1].split("## 本地调用", 1)[0]
    director = read(refs / "director.md").split("## 四、审片时的导演检查", 1)[0]
    writing = read(refs / "h3-and-review.md").split("## 审核通过条件", 1)[0]
    return "\n\n".join((read(refs / "h3-ref-en.txt"), director, writing, rules,
                        "以本次项目要求为准。先完成全组自审，再按上述分段格式输出最终生产稿。"))


def credentials():
    key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    base = os.environ.get("DASHSCOPE_BASE_URL", "").strip()
    config = CONFIG_DIR / "omni.local.json"
    if (not key or not base) and config.is_file():
        settings = json.loads(read(config))
        if not isinstance(settings, dict):
            raise ValueError("config/omni.local.json 应包含 api_key 和可选的 base_url")
        key = key or str(settings.get("api_key") or "").strip()
        base = base or str(settings.get("base_url") or "").strip()
    if not key:
        raise ValueError("请设置 DASHSCOPE_API_KEY，或在 config/omni.local.json 里填写 api_key")
    base = (base or DEFAULT_BASE_URL).rstrip("/")
    endpoint = urlsplit(base)
    if endpoint.scheme != "https" or not (endpoint.hostname or "").endswith(".aliyuncs.com"):
        raise ValueError("请核对 DASHSCOPE_BASE_URL 中的百炼 HTTPS 接口地址")
    return key, base


def log_usage(mode, usage, finish):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    record = {"time": datetime.now(timezone.utc).isoformat(), "model": MODEL,
              "mode": mode, "finish_reason": finish, "usage": usage}
    with (CONFIG_DIR / "omni-usage.local.jsonl").open("a", encoding="utf-8") as output:
        output.write(json.dumps(record, ensure_ascii=False) + "\n")


def completion(body, mode):
    key, base = credentials()
    headers = {"Authorization": "Bearer " + key}
    chunks = []
    finish = None
    usage = None
    body["stream_options"] = {"include_usage": True}
    try:
        with requests.post(base + "/chat/completions", json=body, headers=headers, stream=True,
                           allow_redirects=False, timeout=(20, 240)) as response:
            if response.status_code != 200:
                raise RuntimeError(f"百炼 HTTP {response.status_code}")
            response.encoding = "utf-8"
            for line in response.iter_lines(decode_unicode=True):
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                event = json.loads(data)
                if isinstance(event.get("usage"), dict):
                    usage = event["usage"]
                if event.get("error"):
                    raise RuntimeError("百炼流式响应报告错误")
                for choice in event.get("choices") or []:
                    content = (choice.get("delta") or {}).get("content")
                    if content:
                        chunks.append(content)
                    if choice.get("finish_reason"):
                        finish = choice["finish_reason"]
    finally:
        log_usage(mode, usage, finish)
    if finish != "stop" or not "".join(chunks).strip():
        raise RuntimeError("未收到完整正文，请检查请求和响应状态")
    return "".join(chunks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mode", choices=("h3", "review"))
    mode.add_argument("--ping", action="store_true", help="检查模型；加 --video 同时验证一次读片")
    parser.add_argument("--brief", type=Path)
    parser.add_argument("--video", action="append", default=[])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.ping:
        if args.brief or args.output:
            parser.error("--ping 只接受可选的 --video")
        prompt = "用一句话描述关键画面，并复述听到的对白。" if args.video else "只回复 OK。"
    else:
        if not (args.brief and args.video and args.output):
            parser.error("--mode 需要 --brief、--video 和 --output")
        if args.output.exists() or not args.output.parent.is_dir():
            parser.error("请指定已有目录中的新输出文件")
        prompt = read(args.brief)
        if args.mode == "h3":
            prompt += "\n\n" + h3_rules()
    try:
        content = [{"type": "video_url", "video_url": {"url": video_url(v)}} for v in args.video]
        content.append({"type": "text", "text": prompt})
        body = {"model": MODEL, "stream": True, "modalities": ["text"],
                "reasoning_effort": "medium" if args.mode == "h3" else "none",
                "temperature": 0.3,
                "messages": [{"role": "user", "content": content}]}
        if args.ping:
            body["max_tokens"] = 180
        reply = completion(body, args.mode or "ping")
    except requests.RequestException:
        parser.exit(1, "百炼连接中断或超时，请检查网络和接入地址。\n")
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"Omni 调用失败：{exc}\n")
    if args.ping:
        print(f"{MODEL} 调用成功：{reply}")
    else:
        with args.output.open("x", encoding="utf-8", newline="\n") as output:
            output.write(reply)


if __name__ == "__main__":
    main()
