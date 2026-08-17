#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
vision.py - unified multimodal vision client (provider-agnostic).
Lets text-only models "see" via any OpenAI-compatible vision API.
Based on dsh-vision-complete (Yts1919) skills/vision-multimodal/vision.py, MIT.
Zero third-party deps (stdlib only).
Usage:
  python vision.py chat --image img.png --prompt "describe"
  python vision.py ocr --image img.png [--lang zh|en|auto]
  python vision.py grounding --image img.png --prompt "the cat"
  python vision.py providers
Config priority: CLI args > env > config.json > presets.
Env: VISION_PROVIDER / VISION_BASE_URL / VISION_MODEL / VISION_API_KEY + per-provider keys.
"""
import argparse
import base64
import json
import mimetypes
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"

PRESETS = {
    "openai": {"name": "OpenAI (GPT-4o)", "base_url": "https://api.openai.com/v1", "model": "gpt-4o", "key_env": "OPENAI_API_KEY"},
    "glm": {"name": "Zhipu GLM-4V", "base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-4v-plus", "key_env": "ZHIPU_API_KEY"},
    "kimi": {"name": "Moonshot Kimi", "base_url": "https://api.moonshot.cn/v1", "model": "moonshot-v1-8k-vision-preview", "key_env": "MOONSHOT_API_KEY"},
    "qwen": {"name": "Qwen-VL (DashScope)", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-vl-max", "key_env": "DASHSCOPE_API_KEY"},
    "siliconflow": {"name": "SiliconFlow", "base_url": "https://api.siliconflow.cn/v1", "model": "Qwen/Qwen2.5-VL-72B-Instruct", "key_env": "SILICONFLOW_API_KEY"},
    "ollama": {"name": "Local Ollama", "base_url": "http://localhost:11434/v1", "model": "llava", "key_env": None},
}

OCR_PROMPTS = {
    "zh": "请逐字提取图片中的所有文字，保持原有排版（换行、顺序）。只输出文字，不要解释。",
    "en": "Extract ALL text from the image verbatim, preserving line breaks and order. Output only the text.",
    "auto": "识别并逐字提取图片中的所有文字（自动识别语言），保持原有排版。只输出文字，不要解释。",
}
GROUNDING_TMPL = (
    "在图片中找出：{target}。对每一个找到的目标，输出一个 JSON 数组，格式严格为："
    '[{{"label":"目标名称","bbox":[x1,y1,x2,y2]}}]，'
    "坐标使用 0-1000 的归一化像素坐标（左上角为 0,0）。只输出 JSON，不要任何其他文字。"
)


def _read_config():
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"[warn] read config.json failed: {e}", file=sys.stderr)
    return {}


def _pick(args):
    cfg = _read_config()
    provider = args.provider or os.environ.get("VISION_PROVIDER") or cfg.get("provider") or "qwen"
    preset = PRESETS.get(provider, {})
    base_url = args.base_url or os.environ.get("VISION_BASE_URL") or cfg.get("base_url") or preset.get("base_url")
    model = args.model or os.environ.get("VISION_MODEL") or cfg.get("model") or preset.get("model")
    key_env = preset.get("key_env")
    api_key = args.api_key or os.environ.get("VISION_API_KEY") or (os.environ.get(key_env) if key_env else None) or cfg.get("api_key")
    if not base_url:
        sys.exit("[error] missing base_url")
    if not model:
        sys.exit("[error] missing model")
    return provider, base_url.rstrip("/"), model, api_key


def _encode_image(path):
    p = Path(path)
    if not p.exists():
        sys.exit("[error] image not found: %s" % path)
    mime = mimetypes.guess_type(str(p))[0] or "image/png"
    data = base64.b64encode(p.read_bytes()).decode("ascii")
    return {"type": "image_url", "image_url": {"url": "data:%s;base64,%s" % (mime, data)}}


def _chat(base_url, model, api_key, prompt, image_paths, max_tokens=2048, temperature=0.2):
    content = [{"type": "text", "text": prompt}]
    for ip in image_paths or []:
        content.append(_encode_image(ip))
    body = {"model": model, "messages": [{"role": "user", "content": content}],
            "max_tokens": max_tokens, "temperature": temperature}
    url = base_url + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = "Bearer %s" % api_key
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")
        sys.exit("[error] HTTP %s: %s" % (e.code, detail[:500]))
    except urllib.error.URLError as e:
        sys.exit("[error] network error: %s" % e.reason)
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        sys.exit("[error] bad response: %s" % json.dumps(data, ensure_ascii=False)[:500])


def cmd_chat(args):
    _, base_url, model, api_key = _pick(args)
    if not args.image:
        sys.exit("[error] chat needs --image")
    prompt = args.prompt or "请详细描述这张图片的内容。"
    print(_chat(base_url, model, api_key, prompt, [args.image]), flush=True)


def cmd_ocr(args):
    _, base_url, model, api_key = _pick(args)
    if not args.image:
        sys.exit("[error] ocr needs --image")
    prompt = OCR_PROMPTS.get(args.lang, OCR_PROMPTS["auto"])
    print(_chat(base_url, model, api_key, prompt, [args.image], max_tokens=2048, temperature=0), flush=True)


def cmd_grounding(args):
    _, base_url, model, api_key = _pick(args)
    if not args.image:
        sys.exit("[error] grounding needs --image")
    target = args.prompt or "所有目标物体"
    prompt = GROUNDING_TMPL.format(target=target)
    print(_chat(base_url, model, api_key, prompt, [args.image], max_tokens=2048, temperature=0), flush=True)


def cmd_compare(args):
    if not args.image:
        sys.exit("[error] compare needs --image")
    prompt = args.prompt or "请详细描述这张图片的内容。"
    models = [m.strip() for m in (args.models or "").split(",") if m.strip()]
    if not models:
        sys.exit("[error] compare needs --models")
    image = [args.image]
    for key in models:
        if key not in PRESETS:
            print("\n[skip] unknown provider: %s" % key)
            continue
        p = PRESETS[key]
        key_env = p.get("key_env")
        api_key = os.environ.get(key_env) if key_env else None
        if key_env and not api_key:
            print("\n[skip] %s: missing env %s" % (key, key_env))
            continue
        print("\n========== %s | model=%s ==========" % (p["name"], p["model"]), flush=True)
        try:
            print(_chat(p["base_url"], p["model"], api_key, prompt, image, max_tokens=2048, temperature=0.2), flush=True)
        except SystemExit:
            print("[error] %s call failed" % key)
    print("\n(done)")


def cmd_providers(args):
    print("Built-in providers:\n")
    for key, p in PRESETS.items():
        key_hint = (" (key env: %s)" % p["key_env"]) if p.get("key_env") else " (no key)"
        print(" %-12s %s%s" % (key, p["name"], key_hint))
        print("   base_url=%s model=%s" % (p["base_url"], p["model"]))
    print("\nCustom OpenAI-compatible service:")
    print(' python vision.py chat --image img.png --base-url https://host/v1 --model m --api-key sk-xxx')


def _setup_utf8():
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8")
        except Exception:
            pass


def main():
    _setup_utf8()
    ap = argparse.ArgumentParser(description="unified multimodal vision client")
    ap.add_argument("command", choices=["chat", "ocr", "grounding", "compare", "providers"])
    ap.add_argument("--image", "-i")
    ap.add_argument("--prompt", "-p")
    ap.add_argument("--models")
    ap.add_argument("--lang", choices=["zh", "en", "auto"], default="auto")
    ap.add_argument("--provider")
    ap.add_argument("--base-url")
    ap.add_argument("--model")
    ap.add_argument("--api-key")
    args = ap.parse_args()
    handlers = {"chat": cmd_chat, "ocr": cmd_ocr, "grounding": cmd_grounding, "compare": cmd_compare, "providers": cmd_providers}
    handlers[args.command](args)


if __name__ == "__main__":
    main()
