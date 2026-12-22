"""What an `interface` task may change (0163): it declares, and nothing it adds behaves.

Judged on the syntax trees of the base's text and the candidate's. The candidate's tree must be the base's with
declarations added: functions, methods and classes whose bodies are a docstring and `raise NotImplementedError`. Whatever
runs when a module is imported (a default value, a decorator, an annotation, a base class, an import) comes from a short
list, because it would be behaviour no mutant ever tested. Python only; any other language is refused.
"""

from __future__ import annotations

import ast

INTERFACE = "interface"
PYTHON = "python"
NOT_CHECKABLE, EXISTING_CHANGED, OTHER_FILE, HAS_BEHAVIOUR, NAME_TAKEN, IMPORT_REFUSED = (
    "interface-not-checkable", "interface-changes-existing-code", "interface-changes-another-file", "interface-has-behaviour",
    "interface-name-taken", "interface-import-refused")
NOT_IMPLEMENTED = "NotImplementedError"
OVERLOAD = "overload"
BUILTIN_DECORATORS = frozenset({"property", "staticmethod", "classmethod"})
IMPORTED_DECORATORS = {"abstractmethod": "abc", OVERLOAD: "typing"}
IMPORTABLE = frozenset({"__future__", "abc", "typing", "collections.abc"})
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
DEFINITIONS = (*FUNCTIONS, ast.ClassDef)
# What an annotation or a base class may be built from. A call is not in it: it would run at import.
PLAIN = (ast.Name, ast.Attribute, ast.Subscript, ast.Constant, ast.Tuple, ast.List, ast.BinOp, ast.BitOr, ast.Load)

Problem = tuple[str, int, str]  # code, line, message


def problems(ecosystem: str, path: str, old: str, new: str, sources: list[str]) -> list[Problem]:
    """Everything that keeps `new` from being `old` plus declarations. `sources` are the repository's source files."""
    if ecosystem != PYTHON:
        return [(NOT_CHECKABLE, 0, f"no structure check for {ecosystem}: an interface task there cannot be judged")]
    try:
        before, after = ast.parse(old), ast.parse(new)
    except (SyntaxError, ValueError, RecursionError) as exc:
        return [(NOT_CHECKABLE, 0, f"{path} does not parse: {type(exc).__name__}")]
    return _Check(before, after, {part for p in sources for part in (p.split("/")[0].removesuffix(".py"),)}).run()


def bound_names(tree: ast.AST) -> set[str]:
    """Every name the text binds anywhere: a declaration may not take one of them over."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, DEFINITIONS):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names.add(node.id)
        elif isinstance(node, ast.alias):
            names.add((node.asname or node.name).split(".")[0])
    return names


class _Check:
    def __init__(self, before: ast.Module, after: ast.Module, packages: set[str]) -> None:
        self.before, self.after, self.packages = before, after, packages
        self.found: list[Problem] = []
        self.taken = bound_names(before)
        self.imports = {alias.asname or alias.name: node.module for node in ast.walk(after)
                        if isinstance(node, ast.ImportFrom) and not node.level for alias in node.names}

    def run(self) -> list[Problem]:
        self.body(self.before.body, self.after.body, scope=self.taken, new_class=False, module=True)
        for name in (NOT_IMPLEMENTED, *BUILTIN_DECORATORS):
            if name in bound_names(self.after):
                self.no(HAS_BEHAVIOUR, self.after, f"`{name}` is not Python's own in this file")
        return self.found

    def no(self, code: str, node: ast.AST, message: str) -> None:
        self.found.append((code, getattr(node, "lineno", 0), message))

    def body(self, old: list[ast.stmt], new: list[ast.stmt], *, scope: set[str], new_class: bool, module: bool) -> None:
        """Walk both bodies in step: a statement is the next one of the base, or a class of the base with additions in it,
        or an addition."""
        at = 0
        added: set[str] = set()
        for index, node in enumerate(new):
            if at < len(old) and ast.dump(old[at]) == ast.dump(node):
                at += 1
            elif at < len(old) and self.same_class(old[at], node):
                if node.bases or node.keywords:  # what a base class provides is not known here, and a method could replace it
                    self.no(EXISTING_CHANGED, node, f"class {node.name} has base classes: a new method could replace one of theirs")
                else:
                    self.body(old[at].body, node.body, scope=bound_names(old[at]), new_class=False, module=False)
                at += 1
            else:
                self.addition(node, first=index == 0 and not old, scope=scope, added=added, new_class=new_class, module=module)
        if at < len(old):
            self.no(EXISTING_CHANGED, old[at], f"line {old[at].lineno} of the base is changed, moved or gone")

    @staticmethod
    def same_class(old: ast.stmt, new: ast.stmt) -> bool:
        def head(node: ast.ClassDef) -> list[str]:
            return [node.name, *map(ast.dump, [*node.bases, *node.keywords, *node.decorator_list, *node.type_params])] if hasattr(
                node, "type_params") else [node.name, *map(ast.dump, [*node.bases, *node.keywords, *node.decorator_list])]
        return isinstance(old, ast.ClassDef) and isinstance(new, ast.ClassDef) and head(old) == head(new)

    def addition(self, node: ast.stmt, *, first: bool, scope: set[str], added: set[str], new_class: bool, module: bool) -> None:
        if first and self.is_docstring(node):
            return
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            if not module:
                self.no(IMPORT_REFUSED, node, "an import below the module's own level")
            self.imported(node)
            return
        if isinstance(node, ast.AnnAssign) and not module and node.value is None and isinstance(node.target, ast.Name):
            self.plain(node.annotation, "an annotation")
            return
        if not isinstance(node, DEFINITIONS):
            self.no(HAS_BEHAVIOUR, node, f"an interface task may not add a {type(node).__name__} statement")
            return
        overloads = [d for d in node.decorator_list if isinstance(d, ast.Name) and d.id == OVERLOAD]
        if node.name in scope or (node.name in added and not self.overloaded):
            self.no(NAME_TAKEN, node, f"`{node.name}` is already bound here: the declaration would replace it")
        self.overloaded = bool(overloads)
        added.add(node.name)
        if node.name.startswith("__") and node.name.endswith("__") and not (new_class and node.name == "__init__"):
            self.no(HAS_BEHAVIOUR, node, f"`{node.name}` is called by Python itself")
        if getattr(node, "type_params", None):
            self.no(HAS_BEHAVIOUR, node, "type parameters are not checked")
        if isinstance(node, ast.ClassDef):
            self.new_class(node)
        else:
            self.function(node, bool(overloads))

    overloaded = False

    def new_class(self, node: ast.ClassDef) -> None:
        if node.decorator_list or node.keywords:
            self.no(HAS_BEHAVIOUR, node, f"class {node.name} has a decorator or a class keyword")
        for base in node.bases:
            self.plain(base, "a base class")
        self.body([], node.body, scope=set(), new_class=True, module=False)
        if not any(not self.is_docstring(n) for n in node.body) and not node.bases:
            self.no(HAS_BEHAVIOUR, node, f"class {node.name} declares nothing")

    def function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, overload: bool) -> None:
        for decorator in node.decorator_list:
            name = decorator.id if isinstance(decorator, ast.Name) else ""
            if name not in BUILTIN_DECORATORS and not (name in IMPORTED_DECORATORS and self.imports.get(name) == IMPORTED_DECORATORS[name]):
                self.no(HAS_BEHAVIOUR, decorator, f"a decorator of {node.name} that is not on the list")
        arguments = node.args
        for argument in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg]:
            if argument is not None and argument.annotation is not None:
                self.plain(argument.annotation, "an annotation")
        if node.returns is not None:
            self.plain(node.returns, "an annotation")
        for default in [*arguments.defaults, *arguments.kw_defaults]:
            value = default.operand if isinstance(default, ast.UnaryOp) and isinstance(default.op, ast.USub) else default
            if value is not None and not isinstance(value, ast.Constant) and not (isinstance(value, ast.Tuple) and not value.elts):
                self.no(HAS_BEHAVIOUR, default, f"a default of {node.name} is not a constant")
        body = node.body[1:] if self.is_docstring(node.body[0]) else node.body
        if overload and len(body) == 1 and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and body[0].value.value is ...:
            return
        if len(body) != 1 or not self.raises(body[0]):
            self.no(HAS_BEHAVIOUR, body[0] if body else node, f"the body of {node.name} is not just `raise {NOT_IMPLEMENTED}`")

    @staticmethod
    def raises(node: ast.stmt) -> bool:
        if not isinstance(node, ast.Raise) or node.cause is not None:
            return False
        error = node.exc
        if isinstance(error, ast.Call):
            if error.keywords or not all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in error.args):
                return False
            error = error.func
        return isinstance(error, ast.Name) and error.id == NOT_IMPLEMENTED

    @staticmethod
    def is_docstring(node: ast.stmt) -> bool:
        return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)

    def plain(self, node: ast.expr, what: str) -> None:
        for part in ast.walk(node):
            if not isinstance(part, PLAIN):
                self.no(HAS_BEHAVIOUR, part if hasattr(part, "lineno") else node, f"{what} holds a {type(part).__name__}")
                return

    def imported(self, node: ast.Import | ast.ImportFrom) -> None:
        relative = isinstance(node, ast.ImportFrom) and node.level > 0
        modules = [node.module or ""] if isinstance(node, ast.ImportFrom) else [alias.name for alias in node.names]
        for module in modules:
            if not relative and module not in IMPORTABLE and module.split(".")[0] not in self.packages:
                self.no(IMPORT_REFUSED, node, f"an interface task may not import {module}")
        for alias in node.names:
            name = (alias.asname or alias.name).split(".")[0]
            if alias.name == "*" or name in self.taken:
                self.no(NAME_TAKEN, node, f"the import binds `{name}`, which this file already has")
