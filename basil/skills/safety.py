"""Static (AST) safety checks for self-written skills.

This is a first filter, not a sandbox: skills that pass still only run after a
person approves the code, and then only inside a restricted subprocess
(see ``sandbox.py``).
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Any

MAX_SOURCE_BYTES = 20_000

ALLOWED_IMPORTS = frozenset({
    "bisect", "base64", "calendar", "cmath", "collections", "copy", "dataclasses",
    "datetime", "decimal", "enum", "fractions", "functools", "hashlib", "heapq", "html",
    "itertools", "json", "math", "operator", "random", "re", "statistics", "string",
    "textwrap", "time", "typing", "urllib.parse", "uuid", "zoneinfo",
})

FORBIDDEN_NAMES = frozenset({
    "__import__", "__builtins__", "__loader__", "__spec__", "breakpoint", "compile",
    "delattr", "eval", "exec", "exit", "getattr", "globals", "help", "input", "locals",
    "memoryview", "open", "quit", "setattr", "vars", "classmethod", "staticmethod",
    "super", "type", "object",
})

# Attributes that lead out of the box without an underscore: other modules, helpers that look names up from a
# string, and the frames behind generators and tracebacks.
FORBIDDEN_ATTRS = frozenset({
    "os", "sys", "builtins", "attrgetter", "methodcaller", "Formatter", "update_wrapper", "get_type_hints",
    "ForwardRef", "evaluate_forward_ref", "singledispatch", "singledispatchmethod",
    "gi_frame", "gi_code", "gi_yieldfrom", "cr_frame", "cr_code", "cr_await", "ag_frame", "ag_code",
    "f_back", "f_globals", "f_locals", "f_builtins", "f_code", "f_trace", "tb_frame", "tb_next",
})
DOTTED_FIELD = re.compile(r"\{[^{}:!]*\.")  # "{0.name}": str.format reading an attribute


@dataclass
class SafetyReport:
    ok: bool
    errors: list[str] = field(default_factory=list)
    meta: dict[str, Any] | None = None

    def raise_for_errors(self) -> None:
        if not self.ok:
            raise ValueError("; ".join(self.errors))


class _Checker(ast.NodeVisitor):
    def __init__(self) -> None:
        self.errors: list[str] = []

    def _err(self, node: ast.AST, message: str) -> None:
        self.errors.append(f"line {getattr(node, 'lineno', '?')}: {message}")

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.name not in ALLOWED_IMPORTS:
                self._err(node, f"import of '{alias.name}' is not allowed")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        if node.level:
            self._err(node, "relative imports are not allowed")
        elif module not in ALLOWED_IMPORTS:
            self._err(node, f"import from '{module}' is not allowed")
        for alias in node.names:
            if alias.name == "*":
                self._err(node, "star imports are not allowed")
            elif alias.name.startswith("_"):
                self._err(node, f"importing private name '{alias.name}' is not allowed")
            elif alias.name in FORBIDDEN_ATTRS or alias.name == "wraps":
                self._err(node, f"importing '{alias.name}' is not allowed")
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id in FORBIDDEN_NAMES:
            self._err(node, f"use of '{node.id}' is not allowed")
        elif node.id.startswith("__"):
            self._err(node, f"dunder name '{node.id}' is not allowed")
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr.startswith("_"):
            self._err(node, f"access to private attribute '.{node.attr}' is not allowed")
        elif node.attr in FORBIDDEN_ATTRS:
            self._err(node, f"access to '.{node.attr}' is not allowed")
        elif node.attr in ("format", "format_map"):
            text = node.value.value if isinstance(node.value, ast.Constant) else None
            if not isinstance(text, str) or DOTTED_FIELD.search(text):
                self._err(node, f"'.{node.attr}' is only allowed on a literal string without '.' in its fields; "
                                "use an f-string")
        self.generic_visit(node)

    def visit_MatchClass(self, node: ast.MatchClass) -> None:
        for attr in node.kwd_attrs:  # `case str(__class__=c)` reads an attribute without an Attribute node
            if attr.startswith("_") or attr in FORBIDDEN_ATTRS or attr in ("format", "format_map"):
                self._err(node, f"matching on attribute '{attr}' is not allowed")
        self.generic_visit(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._err(node, "async functions are not allowed in skills; write a normal def")
        self.generic_visit(node)

    def visit_Global(self, node: ast.Global) -> None:
        self._err(node, "global statements are not allowed")

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        for decorator in node.decorator_list:
            self._err(decorator, "decorators are not allowed")
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        if node.decorator_list:
            self._err(node, "decorators are not allowed")
        if node.keywords:
            self._err(node, "metaclasses and class keywords are not allowed")
        self.generic_visit(node)


def extract_meta(tree: ast.Module) -> dict[str, Any] | None:
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id == "SKILL":
                value = ast.literal_eval(node.value)
                if not isinstance(value, dict):
                    raise ValueError("SKILL must be a dict literal")
                return value
    return None


def check_source(source: str, require_meta: bool = True) -> SafetyReport:
    if len(source.encode()) > MAX_SOURCE_BYTES:
        return SafetyReport(False, [f"skill source is larger than {MAX_SOURCE_BYTES} bytes"])
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return SafetyReport(False, [f"syntax error on line {exc.lineno}: {exc.msg}"])
    checker = _Checker()
    checker.visit(tree)
    errors = list(checker.errors)
    meta: dict[str, Any] | None = None
    try:
        meta = extract_meta(tree)
    except (ValueError, SyntaxError) as exc:
        errors.append(f"SKILL metadata must be a plain literal dict ({exc})")
    if require_meta and meta is None and not any("SKILL" in e for e in errors):
        errors.append("missing module-level SKILL = {...} metadata")
    run = next(
        (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run"), None
    )
    if run is None:
        errors.append("missing top-level function 'def run(args, tools):'")
    elif len(run.args.args) != 2:
        errors.append("run() must take exactly two parameters: (args, tools)")
    for node in tree.body:
        if isinstance(node, (ast.Expr,)) and not isinstance(node.value, ast.Constant):
            errors.append(f"line {node.lineno}: top-level code must not run on import")
    return SafetyReport(not errors, errors, meta)
