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
import os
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
    "global_enum",  # writes names into any loaded module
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


# What a skill's own work raises as Python audit events. Everything else (files, processes, network, ctypes, new
# imports, hand-made code objects) is refused once the box is locked.
QUIET_EVENTS = frozenset({
    "compile", "exec", "object.__getattr__", "object.__setattr__", "object.__delattr__", "sys._getframe",
    "sys._getframemodulename", "builtins.id", "time.sleep",
})
READ_EVENTS = frozenset({"open", "os.listdir", "os.scandir"})  # allowed only inside the time zone folders
CODECS = ("ascii", "latin-1", "cp1252", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "utf-32", "idna",
          "unicode_escape", "raw_unicode_escape")


def lock_down(code=""):
    """The second wall. The static check and the restricted builtins are name lists, and the standard library has
    places that turn a skill's text into code with the real builtins (dataclasses writes its methods from field names,
    a typing ForwardRef evaluates its string). So the process itself refuses to act: an audit hook, which Python code
    can't remove, allows only the events a skill's own work raises. Everything a skill may need is imported first,
    and the hook looks nothing up in a module or builtins that a skill could swap."""
    import codecs
    import importlib
    import pkgutil
    import warnings
    import zoneinfo

    # The standard library imports these on first use, and an import after the lock is refused (found on Python
    # 3.14): typing's string annotations need contextlib, and zoneinfo.available_timezones() needs
    # importlib.resources where no tzdata package is installed (a Mac). Loading them is not a skill importing them.
    import contextlib  # noqa: F401
    import importlib.resources  # noqa: F401

    for name in ALLOWED_IMPORTS:
        importlib.import_module(name)
    for codec in CODECS:
        codecs.lookup(codec)
    roots = list(zoneinfo.TZPATH)
    try:  # Windows has no system time zones: they come from the tzdata package
        import tzdata
        from zoneinfo import _common

        for found in pkgutil.walk_packages(tzdata.__path__, "tzdata."):
            importlib.import_module(found.name)
        _common.load_tzdata("America/Chicago").close()  # imports what reading a zone needs
        roots.extend(tzdata.__path__)
    except ImportError:
        pass
    # available_timezones() lists the time zone folders with os.walk, which the box refuses once locked. So its answer
    # is read now and a skill gets a stand-in that hands back a new set of those names. functools.partial has no
    # globals and no closure: nothing on it leads to the real function or to os. Reading every zone file takes about
    # 100 ms, so only a skill whose source names it pays for it; any other way to reach it is refused, as before.
    if "available_timezones" in code:
        import functools

        zoneinfo.available_timezones = functools.partial(set, frozenset(zoneinfo.available_timezones()))
    try:  # Python 3.14: ForwardRef.evaluate() is eval() under a public name
        import annotationlib

        def refuse(*args, **kwargs):
            raise TypeError("a skill can't evaluate a forward reference")

        annotationlib.ForwardRef.evaluate = refuse
    except ImportError:
        pass
    warnings.simplefilter("ignore")  # showing a warning reads source files

    quiet, reads, sep = QUIET_EVENTS, READ_EVENTS, os.sep
    prefixes = tuple(str(root).rstrip("/\\") + sep for root in roots)
    kind, text, denied = type, str, PermissionError

    def hook(event, args):
        if kind(event) is text:  # exact types only, so no skill method runs inside the hook
            if event in quiet:
                return
            if event in reads:
                path = args[0]
                if (kind(path) is text and ".." not in path and (path + sep).startswith(prefixes)
                        and (event != "open" or (kind(args[1]) is text and args[1] in ("r", "rb")))):
                    return
        raise denied("a skill can't do that")

    sys.addaudithook(hook)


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
    lock_down(init.get("code", ""))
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
