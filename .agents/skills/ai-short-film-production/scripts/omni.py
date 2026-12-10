"""Submit a complete episode or scene and project brief to Qwen Omni."""
import argparse
import base64
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import requests

ROOT = Path(__file__).resolve().parents[1]
MODEL = "qwen3.8-omni-flash"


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


def completion(body):
    key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if not key:
        raise ValueError("请先设置 DASHSCOPE_API_KEY")
    base = os.environ.get("DASHSCOPE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1").strip().rstrip("/")
    endpoint = urlsplit(base)
    if endpoint.scheme != "https" or not (endpoint.hostname or "").endswith(".aliyuncs.com"):
        raise ValueError("请核对 DASHSCOPE_BASE_URL 中的百炼 HTTPS 接口地址")
    headers = {"Authorization": "Bearer " + key}
    chunks = []
    finish = None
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
            if event.get("error"):
                raise RuntimeError("百炼流式响应报告错误")
            for choice in event.get("choices") or []:
                content = (choice.get("delta") or {}).get("content")
                if content:
                    chunks.append(content)
                if choice.get("finish_reason"):
                    finish = choice["finish_reason"]
    if finish != "stop" or not "".join(chunks).strip():
        raise RuntimeError("未收到完整正文，请检查请求和响应状态")
    return "".join(chunks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("h3", "review"), required=True)
    parser.add_argument("--brief", required=True, type=Path)
    parser.add_argument("--video", required=True, action="append")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("请指定已有目录中的新输出文件")
    prompt = read(args.brief)
    if args.mode == "h3":
        prompt += "\n\n" + h3_rules()
    content = [{"type": "video_url", "video_url": {"url": video_url(v)}} for v in args.video]
    content.append({"type": "text", "text": prompt})
    reply = completion({"model": MODEL, "stream": True, "modalities": ["text"],
                        "reasoning_effort": "medium" if args.mode == "h3" else "none",
                        "temperature": 0.3,
                        "messages": [{"role": "user", "content": content}]})
    with args.output.open("x", encoding="utf-8", newline="\n") as output:
        output.write(reply)


if __name__ == "__main__":
    main()