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


def guard_reduce():
    """The copy module rebuilds an object from what its __reduce_ex__ says: a callable, its arguments and then
    attributes set by name. A skill can give its own class a __reduce_ex__ (a dunder method, or a dict key through
    Enum's or make_dataclass's namespace), and copy, deepcopy and dataclasses.asdict would then hand any object it can
    reach to setattr with names the static check never sees. So the child does the rebuild itself, and only when:
    - it makes an instance of exactly the class it names, and that class is not `type` or a metaclass (`type(obj)`
      hands back the existing class of obj) and not an Enum (a lookup by value hands back a shared member, and the
      value can be a skill object that matches a different member each time it's asked);
    - the object is new. A shared object (an Enum member, anything a __new__ caches) is held by its cache as well,
      so it has more references than a brand new object made beside it. Both are read from a list item, so the count
      means the same thing on every Python version (3.14 counts plain locals differently). As a second, independent
      check, it is made twice: a maker that hands back a cached object returns the same one both times;
    - the attributes it sets by name are plain names. A dunder (`__class__`, `__dict__`) would swap the class or the
      dict of the new object under the static check, so it is refused."""
    import copy
    import copyreg
    import enum

    makers = (copyreg.__newobj__, copyreg.__newobj_ex__, copyreg._reconstructor)

    def refuse():
        raise TypeError("a skill can't copy this object")

    def plain_names(state):
        state = dict(state)  # read the skill's mapping once, so what's checked is what's written
        if any(type(key) is not str or key.startswith("__") for key in state):
            refuse()
        return state

    def make(func, args):
        args = tuple(args)  # iterate the skill's sequence once: what's checked is what's called
        if issubclass(type(func), type):
            cls = func
        elif any(func is m for m in makers) and args and issubclass(type(args[0]), type):
            cls = args[0]
        else:
            refuse()
        if issubclass(cls, type) or issubclass(type(cls), enum.EnumMeta):
            refuse()
        made = [func(*args)]
        control = [object()]
        if (type(made[0]) is not cls or sys.getrefcount(made[0]) > sys.getrefcount(control[0])
                or func(*args) is made[0]):
            refuse()
        return made[0]

    def checked(x, memo, func, args, state=None, listiter=None, dictiter=None, *, deepcopy=copy.deepcopy):
        # copy._reconstruct as in Python 3.13 and 3.14, with the checks above
        deep = memo is not None
        if deep and args:
            args = tuple(deepcopy(arg, memo) for arg in args)
        y = make(func, args)
        if deep:
            memo[id(x)] = y
        if state is not None:
            if deep:
                state = deepcopy(state, memo)
            if hasattr(y, "__setstate__"):
                y.__setstate__(state)
            else:
                if isinstance(state, tuple) and len(state) == 2:
                    state, slotstate = state
                else:
                    slotstate = None
                if state is not None:
                    y.__dict__.update(plain_names(state))
                if slotstate is not None:
                    for key, value in plain_names(slotstate).items():
                        setattr(y, key, value)
        if listiter is not None:
            for item in listiter:
                y.append(deepcopy(item, memo) if deep else item)
        if dictiter is not None:
            for key, value in dictiter:
                if deep:
                    key, value = deepcopy(key, memo), deepcopy(value, memo)
                y[key] = value
        return y

    copy._reconstruct = checked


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
    guard_reduce()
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
