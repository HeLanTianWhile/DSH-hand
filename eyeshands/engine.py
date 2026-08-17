"""
DSH EyeHands engine.
One-shot action runner: `python engine.py <action> <json_args>`.
stdout last line is a JSON result object.
"""

import sys, json, os, subprocess, time

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

SDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shots")


def out(payload):
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def fail(msg):
    out({"ok": False, "error": str(msg)})
    sys.exit(1)


def _ts():
    return time.strftime("%Y%m%d_%H%M%S")


def _slug(t):
    return "".join(c if c.isalnum() else "_" for c in t)[:24] or "win"


def act_ping(args):
    libs = {}
    for name in ("pyautogui", "PIL", "numpy", "pygetwindow"):
        try:
            mod = __import__(name)
            libs[name] = getattr(mod, "__version__", "ok")
        except Exception as e:
            libs[name] = "MISSING: %s" % e
    return {"ok": True, "python": sys.version.split()[0], "platform": sys.platform, "libs": libs, "shots_dir": SDIR}


def size_fmt(img, target, args):
    import PIL.Image
    max_dim = int(args.get("max_dim") or 0)
    im = img
    w, h = im.size
    m = max(w, h)
    if max_dim > 0 and m > max_dim:
        sc = max_dim / m
        im = im.resize((int(w * sc), int(h * sc)), PIL.Image.LANCZOS)
    im.save(target)
    return im.size


def act_screenshot(args):
    import pyautogui
    os.makedirs(SDIR, exist_ok=True)
    target = os.path.join(SDIR, "shot_%s.png" % _ts())
    img = pyautogui.screenshot()
    native_w, native_h = img.width, img.height
    # 原生分辨率优先：若原生宽度 == 缩放后（未缩放），native=原尺寸；否则仍上报原屏尺寸
    saved_size = size_fmt(img, target, args)  # (w,h) of saved file
    return {"ok": True, "file": target, "width": saved_size[0], "height": saved_size[1],
            "native": {"width": native_w, "height": native_h}, "bytes": os.path.getsize(target)}


def act_windows(args):
    import pygetwindow as gw
    title_filter = (args.get("filter") or "").strip().lower()
    rows = []
    for w in gw.getAllWindows():
        t = (w.title or "").strip()
        if not t:
            continue
        if title_filter and title_filter not in t.lower():
            continue
        try:
            lt, tp, wd, ht = w.left, w.top, w.width, w.height
        except Exception:
            continue
        rows.append({"title": t, "left": lt, "top": tp, "width": wd, "height": ht, "visible": bool(getattr(w, "visible", True))})
    rows.sort(key=lambda r: (r["visible"], -(r["width"] * r["height"])))
    return {"ok": True, "count": len(rows), "windows": rows}


def act_window_shot(args):
    import pyautogui
    import pygetwindow as gw
    title = args.get("title")
    if not title:
        return fail("need title")
    win = None
    for w in gw.getAllWindows():
        if (w.title or "").strip() == title:
            win = w
            break
    if win is None:
        return fail("window not found: %r" % title)
    try:
        win.activate()
    except Exception:
        pass
    time.sleep(0.2)
    left, top, width, height = win.left, win.top, win.width, win.height
    os.makedirs(SDIR, exist_ok=True)
    target = os.path.join(SDIR, "win_%s_%s.png" % (_slug(title), _ts()))
    img = pyautogui.screenshot(region=(left, top, width, height))
    saved_size = size_fmt(img, target, args)
    return {"ok": True, "file": target, "window": title, "bbox": [left, top, width, height],
            "width": saved_size[0], "height": saved_size[1], "native": {"width": width, "height": height},
            "bytes": os.path.getsize(target)}


def act_click(args):
    import pyautogui
    x, y = int(round(args["x"])), int(round(args["y"]))
    btn = args.get("btn", "left")
    pyautogui.click(x, y, button=btn)
    return {"ok": True, "at": [x, y], "button": btn}


def act_type(args):
    import pyautogui
    text = args.get("text", "")
    if text:
        pyautogui.write(text, interval=args.get("interval", 0.0), _pause=False)
    return {"ok": True, "typed": text}


def act_hotkey(args):
    import pyautogui
    keys = args.get("keys") or []
    pyautogui.hotkey(*keys, _pause=False)
    return {"ok": True, "pressed": keys}


def act_scroll(args):
    import pyautogui
    amount = int(args.get("amount", 1))
    pyautogui.scroll(amount)
    return {"ok": True, "scroll": amount}


def _html_to_text(html):
    import re
    s = html or ""
    s = re.sub(r"<script.*?</script>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<style.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<(br|/p|/div|/h[1-6]|/li|/tr|/ul|/ol)[^>]*>", "\n", s, flags=re.I)
    s = re.sub(r"<li[^>]*>", "\n- ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    return s.strip()


def _find_title(html):
    import re
    m = re.search(r"<title[^>]*>(.*?)</title>", html or "", flags=re.S | re.I)
    return m.group(1).strip() if m else ""


def act_web_text(args):
    url = args.get("url")
    if not url:
        return fail("need url")
    import requests as _req
    import urllib3
    try:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    except Exception:
        pass
    headers = {"User-Agent": "Mozilla/5.0 (DSH-EyeHands)"}
    try:
        r = _req.get(url, headers=headers, timeout=25, allow_redirects=True, verify=bool(args.get("verify", 0)))
    except Exception as e:
        if "SSL" in str(e) or "certificate" in str(e).lower():
            try:
                r = _req.get(url, headers=headers, timeout=25, allow_redirects=True, verify=False)
            except Exception as e2:
                return fail("fetch failed: %s" % e2)
        else:
            return fail("fetch failed: %s" % e)
    encoding = args.get("encoding") or r.encoding or "utf-8"
    try:
        html = r.content.decode(encoding, errors="replace")
    except Exception:
        html = r.text
    return {"ok": True, "url": url, "status": r.status_code, "title": _find_title(html),
            "html": html[: args.get("html_max", 3000)], "text": _html_to_text(html)[: args.get("text_max", 12000)]}


def act_file_html(args):
    path = args.get("path") or args.get("file")
    if not path:
        return fail("need path")
    if not os.path.isfile(path):
        return fail("file not found: %s" % path)
    with open(path, "r", encoding=args.get("encoding", "utf-8"), errors="replace") as f:
        html = f.read()
    return {"ok": True, "path": path, "title": _find_title(html),
            "html": html[: args.get("html_max", 3000)], "text": _html_to_text(html)[: args.get("text_max", 12000)]}


def act_html(args):
    html = args.get("html", "")
    return {"ok": True, "text": _html_to_text(html), "title": _find_title(html)}


CFG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")


def act_config_get(args):
    if not os.path.isfile(CFG_PATH):
        return {"ok": True, "found": False, "config": {}}
    try:
        with open(CFG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        return {"ok": True, "found": True, "config": {"provider": cfg.get("provider", "qwen"), "api_key": cfg.get("api_key", "")}}
    except Exception as e:
        return fail("read config failed: %s" % e)


def act_config_save(args):
    cfg = {}
    if os.path.isfile(CFG_PATH):
        try:
            with open(CFG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
    if args.get("provider"):
        cfg["provider"] = args.get("provider")
    if args.get("api_key") is not None:
        cfg["api_key"] = args.get("api_key", "")
    try:
        with open(CFG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        return {"ok": True, "saved": True, "provider": cfg.get("provider", "qwen"),
                "api_key_set": bool(cfg.get("api_key"))}
    except Exception as e:
        return fail("write config failed: %s" % e)


def main():
    main_actions = {
        "ping": act_ping,
        "screenshot": act_screenshot,
        "windows": act_windows,
        "window_shot": act_window_shot,
        "click": act_click,
        "type": act_type,
        "hotkey": act_hotkey,
        "scroll": act_scroll,
        "web_text": act_web_text,
        "file_html": act_file_html,
        "html": act_html,
        "get_config": act_config_get,
        "set_config": act_config_save,
    }
    if len(sys.argv) < 2:
        out({"ok": False, "error": "usage: engine.py <action> <json>"})
        return
    action = sys.argv[1]
    try:
        args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    except Exception:
        args = {}
    fn = main_actions.get(action)
    if fn is None:
        out({"ok": False, "error": "unknown action: %r" % action})
        return
    try:
        res = fn(args)
        out(res if isinstance(res, dict) else {"ok": True, "result": res})
    except SystemExit:
        raise
    except Exception as e:
        fail(str(e))


if __name__ == "__main__":
    main()
