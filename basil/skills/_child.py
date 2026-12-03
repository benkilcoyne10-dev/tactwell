"""Child process that runs one approved skill with restricted builtins.

Protocol (JSON lines):
  parent -> child, first line: {"code": str, "args": dict, "allowed": [str]}
  child  -> parent: {"type": "call", "id": n, "tool": name, "args": {...}}
  parent -> child:  {"type": "result", "id": n, "ok": bool, "content": str}
  child  -> parent: {"type": "done", "result": any, "logs": [str]}
                  or {"type": "error", "error": str, "logs": [str]}
This file only uses the standard library and is started with ``python -I``.
"""
import builtins as _builtins
import io
import json
import sys
from types import ModuleType, SimpleNamespace

ALLOWED_IMPORTS = {
    "bisect", "base64", "calendar", "cmath", "collections", "copy", "dataclasses",
    "datetime", "decimal", "enum", "fractions", "functools", "hashlib", "heapq", "html",
    "itertools", "json", "math", "operator", "random", "re", "statistics", "string",
    "textwrap", "time", "typing", "urllib", "urllib.parse", "uuid", "zoneinfo",
}

SAFE_BUILTINS = [
    "abs", "all", "any", "ascii", "bin", "bool", "bytes", "callable", "chr", "complex",
    "dict", "divmod", "enumerate", "filter", "float", "format", "frozenset", "hash", "hex",
    "int", "isinstance", "issubclass", "iter", "len", "list", "map", "max", "min", "next",
    "oct", "ord", "pow", "print", "range", "repr", "reversed", "round", "set", "slice",
    "sorted", "str", "sum", "tuple", "zip", "property",
    "ArithmeticError", "AssertionError", "AttributeError", "Exception", "IndexError",
    "KeyError", "LookupError", "NameError", "NotImplementedError", "OverflowError",
    "RuntimeError", "StopIteration", "TypeError", "ValueError", "ZeroDivisionError",
    "True", "False", "None",
]


# Left out of the module copies: each reads or writes attributes named in a string, which the static check can't see.
STRING_REACH = {
    "attrgetter", "methodcaller", "Formatter", "update_wrapper", "wraps", "get_type_hints", "ForwardRef",
    "evaluate_forward_ref", "singledispatch", "singledispatchmethod",
}


def plain_copy(module):
    """A module's own public names without any module among them (`uuid.os` is the whole PC)."""
    names = getattr(module, "__all__", None) or dir(module)
    kept = {n: getattr(module, n) for n in names
            if not n.startswith("_") and n not in STRING_REACH and hasattr(module, n)}
    return SimpleNamespace(**{n: v for n, v in kept.items() if not isinstance(v, ModuleType)})


def _limit_resources():
    try:
        import resource  # POSIX only
        resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024, 768 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    except Exception:  # noqa: BLE001 - not available on Windows
        pass


def main():
    proto_out = sys.stdout
    proto_in = sys.stdin
    logs = io.StringIO()
    sys.stdout = logs  # print() inside the skill goes to logs, not the protocol stream

    def send(message):
        proto_out.write(json.dumps(message, default=str) + "\n")
        proto_out.flush()

    try:
        init = json.loads(proto_in.readline())
    except Exception as exc:  # noqa: BLE001
        send({"type": "error", "error": f"bad init: {exc}", "logs": []})
        return
    allowed = set(init.get("allowed", []))
    counter = [0]

    class Tools:
        """The only door from a skill to the rest of Basil."""

        def call(self, tool, **kwargs):
            if tool not in allowed:
                raise PermissionError(f"skill did not declare tool '{tool}' in uses_tools")
            counter[0] += 1
            send({"type": "call", "id": counter[0], "tool": tool, "args": kwargs})
            reply = json.loads(proto_in.readline())
            if not reply.get("ok"):
                raise RuntimeError(reply.get("content", "tool failed"))
            content = reply.get("content")
            try:
                return json.loads(content)
            except (TypeError, ValueError):
                return content

        def available(self):
            return sorted(allowed)

    real_import = _builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if level or name not in ALLOWED_IMPORTS:
            raise ImportError(f"import of '{name}' is not allowed in skills")
        module = real_import(name, globals, locals, fromlist, level)
        if name == "urllib" or (name == "urllib.parse" and not fromlist):  # Python expects the parent package
            return SimpleNamespace(parse=plain_copy(real_import("urllib.parse", fromlist=("quote",))))
        return plain_copy(module)

    safe ={name: getattr(_builtins, name) for name in SAFE_BUILTINS if hasattr(_builtins, name)}
    safe["__import__"] = guarded_import
    safe["__build_class__"] = _builtins.__build_class__
    safe["PermissionError"] = PermissionError
    namespace = {"__builtins__": safe, "__name__": "basil_skill"}
    _limit_resources()
    try:
        exec(compile(init["code"], "<skill>", "exec"), namespace)  # noqa: S102 - approved code only
        result = namespace["run"](init.get("args", {}), Tools())
        send({"type": "done", "result": result, "logs": logs.getvalue().splitlines()[-50:]})
    except BaseException as exc:  # noqa: BLE001 - report everything to the parent
        send({
            "type": "error",
            "error": f"{type(exc).__name__}: {exc}",
            "logs": logs.getvalue().splitlines()[-50:],
        })


if __name__ == "__main__":
    main()
