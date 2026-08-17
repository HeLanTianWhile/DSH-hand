"""DSH EyeHands persistent Python REPL worker (JSON-lines protocol).

Requests on stdin (one JSON per line):
  {"id":1, "code":"x=6\\nprint('hi')"}
  {"id":2, "code":"x*2", "eval": true}
  {"id":3, "reset": true}
  {"id":4, "vars": true}
  {"id":5, "code":"input()", "input_value":"world"}
Responses on stdout (one JSON per line):
  {"id":1, "ok":true, "stdout":"hi\\n", "result":null, "error":null}
State (variables) persists across requests.
"""

import sys, json, io, traceback, builtins

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
        sys.stdin.reconfigure(encoding="utf-8")
    except Exception:
        pass


def main():
    bo = dict(vars(builtins))
    _pending_input = {"value": None}

    def patched_input(prompt=""):
        if _pending_input["value"] is not None:
            v = _pending_input["value"]
            _pending_input["value"] = None
            return str(v)
        raise RuntimeError("input() needs 'input_value' in the request on a piped REPL")

    bo["input"] = patched_input
    ENV = {"__name__": "__main__", "__builtins__": bo}

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception as e:
            print(json.dumps({"ok": False, "error": "bad json: %s" % e}), flush=True)
            continue
        rid = req.get("id")
        if req.get("quit"):
            print(json.dumps({"id": rid, "ok": True, "result": "bye"}), flush=True)
            break
        if "input_value" in req:
            _pending_input["value"] = req.get("input_value")
        if req.get("reset"):
            ENV.clear()
            ENV["__name__"] = "__main__"
            ENV["__builtins__"] = bo
            print(json.dumps({"id": rid, "ok": True, "result": "env reset"}), flush=True)
            continue
        if req.get("vars"):
            names = sorted(n for n in ENV if not n.startswith("__"))
            print(json.dumps({"id": rid, "ok": True, "result": names}), flush=True)
            continue
        code = req.get("code", "")
        eval_mode = bool(req.get("eval"))
        buf = io.StringIO()
        old_out, old_err = sys.stdout, sys.stderr
        sys.stdout, sys.stderr = tee(buf), tee(buf)
        error = None
        result = None
        try:
            if eval_mode:
                result = repr(eval(code, ENV))
            else:
                try:
                    result = repr(eval(code, ENV))
                except SyntaxError:
                    try:
                        exec(compile(code, "<pyrepl>", "exec"), ENV)
                        result = None
                    except SyntaxError as se:
                        exec(compile(code + "\n", "<pyrepl>", "exec"), ENV)
                        result = None
        except SystemExit as ex:
            result = "SystemExit: %r" % (ex.code,)
        except Exception:
            error = traceback.format_exc()
        finally:
            sys.stdout, sys.stderr = old_out, old_err
        print(json.dumps({"id": rid, "ok": error is None, "stdout": buf.getvalue(),
                          "result": result, "error": error}, ensure_ascii=False), flush=True)


def tee(buf):
    class W:
        def write(self, s):
            buf.write(s)
            return len(s)
        def flush(self):
            return None
        def isatty(self):
            return False
    return W()


if __name__ == "__main__":
    main()
