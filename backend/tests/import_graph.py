# SPDX-License-Identifier: MPL-2.0
"""
Read the imports of Python modules without running them.

Used by ``test_studio_dependencies.py`` to say which way imports may run. A
project is a mapping from dotted module name to source text, so the same rule
runs on the real tree and on a copy of it with one fault added.

What this reads
---------------
``import a.b``, ``import a.b as c``, ``from a import b``, ``from . import b``,
``from .b import c``, ``from .. import b``, at any depth in the source: inside
a function, a class, an ``if``, a ``with`` or any branch of a ``try``. Also
``importlib.import_module("a.b")``, ``import_module("a.b")``,
``__import__("a.b")`` and ``runpy.run_module("a.b")`` when the name is a
string in the source and is given first or by its keyword. That includes the
relative forms: ``import_module`` with a ``package`` that is a string or
``__package__``, and ``__import__`` with a ``level`` and a ``fromlist``. One
of these functions kept under another name is followed when the file says so
in one step: ``from importlib import import_module as load`` or
``load = importlib.import_module``.

An import inside a function runs when the function is called and is marked
``deferred``. A decorator and a default value run when the function is
defined, so an import there is not deferred. Nor is one in an annotation of
the function, unless the file starts with ``from __future__ import
annotations``. From Python 3.14 an annotation runs only when it is asked for;
it is read here as the older versions run it, which can only report more.

What this cannot see
--------------------
A name that is computed (``import_module(prefix + name)``), ``exec`` and
``eval``, a loading function reached through ``getattr`` or a container,
``pkgutil.resolve_name``, an entry point or plugin loaded by a library, a
module put into ``sys.modules`` by hand, and anything a third-party package
imports itself. A ``level`` that is computed is read as none. A name given
to a loading function is taken for that function in the whole file, whatever
the scope. A star import is followed to the module it names, not to the
names it brings.
The checks are a guard against the ordinary way a dependency arrives, which is
an import statement. They are not a sandbox.
"""

from __future__ import annotations

import ast
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

Project = Mapping[str, str]
"""Dotted module name to source. A package is listed under its own name."""

PACKAGE_MARK = "\x00package"


@dataclass(frozen=True)
class Import:
    """One import as written, with relative names made absolute."""

    module: str
    """The module named: ``a.b`` in ``import a.b`` and in ``from a.b import c``."""
    names: tuple[str, ...]
    """What is taken from it by ``from``: ``("c",)``. Empty for ``import a.b``."""
    line: int
    deferred: bool
    """Inside a function, so it runs when the function is called."""
    typing_only: bool
    """Under ``if TYPE_CHECKING:``, so it never runs."""
    dynamic: bool
    """Made by a call such as ``import_module`` with a name in the source."""


def read_project(root: Path, package: str) -> dict[str, str]:
    """Read every module of ``package``, a folder under ``root``."""
    project: dict[str, str] = {}
    base = root / package.replace(".", "/")
    for path in sorted(base.rglob("*.py")):
        parts = list(path.relative_to(root).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        project[".".join(parts)] = path.read_text(encoding="utf-8")
    return project


def packages_of(project: Project, is_package: Iterable[str] = ()) -> set[str]:
    """The names in a project that are packages: those with a module below them."""
    return set(is_package) | _packages_of(frozenset(project))


@lru_cache(maxsize=64)
def _packages_of(names: frozenset[str]) -> frozenset[str]:
    found = set()
    for name in names:
        parts = name.split(".")
        for end in range(1, len(parts)):
            found.add(".".join(parts[:end]))
    return frozenset(found)


def _absolute(module: str | None, level: int, importer: str, is_package: bool) -> str:
    if level == 0:
        return module or ""
    parts = importer.split(".")
    if not is_package:
        parts = parts[:-1]
    if level > 1:
        parts = parts[: len(parts) - (level - 1)]
    if module:
        parts.append(module)
    return ".".join(parts)


def _is_type_checking(test: ast.expr) -> bool:
    if isinstance(test, ast.Name):
        return test.id == "TYPE_CHECKING"
    return isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"


def _text(node: ast.expr | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


LOADERS = {"import_module", "__import__", "run_module"}
"""Functions that import the module their first argument names."""


def argument(call: ast.Call, position: int, keyword: str) -> ast.expr | None:
    """An argument that may be given by position or by name."""
    for entry in call.keywords:
        if entry.arg == keyword:
            return entry.value
    return call.args[position] if len(call.args) > position else None


def called(node: ast.expr) -> str | None:
    """The last name of what is called or kept: ``c`` in ``a.b.c``."""
    if isinstance(node, ast.Name):
        return node.id
    return node.attr if isinstance(node, ast.Attribute) else None


def _loaders(tree: ast.AST) -> dict[str, str]:
    """Other names a file gives to a loading function, in one step."""
    found: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name in LOADERS and alias.asname:
                    found[alias.asname] = alias.name
        elif (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and called(node.value) in LOADERS
        ):
            found[node.targets[0].id] = str(called(node.value))
    return found


def _dynamic(
    call: ast.Call, importer: str, is_package: bool, renamed: Mapping[str, str]
) -> tuple[str, tuple[str, ...]] | None:
    """The module a call to a loading function names, if it says, and what of it."""
    name = called(call.func)
    if isinstance(call.func, ast.Name):
        name = renamed.get(call.func.id, name)
    if name == "run_module":
        target = _text(argument(call, 0, "mod_name"))
        return (target, ()) if target else None
    if name not in {"import_module", "__import__"}:
        return None
    target = _text(argument(call, 0, "name"))
    if target is None:
        return None
    if name == "__import__":
        depth = argument(call, 4, "level")
        level = (
            depth.value
            if isinstance(depth, ast.Constant) and isinstance(depth.value, int)
            else 0
        )
        wanted = argument(call, 3, "fromlist")
        names = (
            tuple(text for item in wanted.elts if (text := _text(item)))
            if isinstance(wanted, ast.List | ast.Tuple)
            else ()
        )
        return _absolute(target, level, importer, is_package), names
    if not target.startswith("."):
        return target, ()
    anchor = argument(call, 1, "package")
    package = _text(anchor)
    if package is None:
        if not (isinstance(anchor, ast.Name) and anchor.id == "__package__"):
            return None
        package = importer if is_package else importer.rpartition(".")[0]
    level = len(target) - len(target.lstrip("."))
    return _absolute(target.lstrip(".") or None, level, package, True), ()


def imports_of(name: str, source: str, *, is_package: bool = False) -> list[Import]:
    """Every import in one module, in the order written."""
    return list(_imports_of(name, source, is_package))


@lru_cache(maxsize=4096)
def _imports_of(name: str, source: str, is_package: bool) -> tuple[Import, ...]:
    # The rules read the same tree many times with one module changed.
    found: list[Import] = []
    tree = ast.parse(source)
    renamed = _loaders(tree)
    annotations_wait = any(
        isinstance(node, ast.ImportFrom)
        and node.module == "__future__"
        and any(alias.name == "annotations" for alias in node.names)
        for node in tree.body
    )

    def visit(node: ast.AST, deferred: bool, typing_only: bool) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append(
                    Import(alias.name, (), node.lineno, deferred, typing_only, False)
                )
        elif isinstance(node, ast.ImportFrom):
            module = _absolute(node.module, node.level, name, is_package)
            names = tuple(alias.name for alias in node.names)
            found.append(
                Import(module, names, node.lineno, deferred, typing_only, False)
            )
        elif isinstance(node, ast.Call):
            target = _dynamic(node, name, is_package, renamed)
            if target:
                found.append(Import(*target, node.lineno, deferred, typing_only, True))
        if isinstance(node, ast.If) and _is_type_checking(node.test):
            for child in node.body:
                visit(child, deferred, True)
            for child in node.orelse:
                visit(child, deferred, typing_only)
            return
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            for child in ast.iter_child_nodes(node):
                visit(child, deferred, typing_only)
            return
        # A decorator and a default value run when the function is defined,
        # and so do its annotations unless the file makes them wait. Its body
        # runs later or not at all.
        early = {
            id(part)
            for part in (
                *getattr(node, "decorator_list", ()),
                *node.args.defaults,
                *node.args.kw_defaults,
            )
        }
        if not annotations_wait:
            early |= {
                id(part) for part in ast.walk(node.args) if isinstance(part, ast.arg)
            }
            early.add(id(getattr(node, "returns", None)))
        for child in ast.iter_child_nodes(node):
            parts = (
                ast.iter_child_nodes(child)
                if isinstance(child, ast.arguments)
                else [child]
            )
            for part in parts:
                visit(part, deferred if id(part) in early else True, typing_only)

    visit(tree, False, False)
    return tuple(sorted(found, key=lambda entry: entry.line))


def targets(project: Project, entry: Import) -> list[str]:
    """
    The modules of the project that one import loads, as the names written.

    ``from a import b`` loads ``a.b`` when that is a module and ``a`` otherwise.
    ``from a import b, c`` may load both. Parent packages are left to
    :func:`graph`, which adds them for every module.
    """
    if not entry.names:
        return [entry.module] if entry.module in project else []
    found = [
        f"{entry.module}.{name}"
        for name in entry.names
        if f"{entry.module}.{name}" in project
    ]
    if entry.module in project and (
        len(found) < len(entry.names) or not found or "*" in entry.names
    ):
        found.insert(0, entry.module)
    return found


def outside(project: Project, entry: Import) -> str | None:
    """The module an import names when it is not part of the project."""
    if entry.module in project or targets(project, entry):
        return None
    return entry.module


Graph = dict[str, set[str]]


def graph(
    project: Project,
    *,
    deferred: bool = True,
    parents: bool = True,
    is_package: Iterable[str] = (),
) -> Graph:
    """
    Which modules each module loads.

    With ``parents``, importing ``a.b.c`` also loads ``a`` and ``a.b``, as
    Python does, so what a package's ``__init__`` imports is reached by every
    module below it. With ``deferred`` off, imports inside functions are left
    out: what remains is what loads when the module is imported.
    Imports under ``TYPE_CHECKING`` never run and are never included.
    """
    packages = packages_of(project, is_package)
    edges: Graph = {name: set() for name in project}
    for name, source in project.items():
        if parents:
            # A module's own packages are loaded before it, whatever it imports.
            edges[name].update(_parents(project, name))
        for entry in imports_of(name, source, is_package=name in packages):
            if entry.typing_only or (entry.deferred and not deferred):
                continue
            for target in targets(project, entry):
                edges[name].add(target)
                if parents:
                    edges[name].update(_parents(project, target))
            if parents and not targets(project, entry):
                edges[name].update(_parents(project, entry.module + ".x"))
        if parents:
            # A package is above its own modules; that is not a circle.
            edges[name].discard(name)
    return edges


def _parents(project: Project, name: str) -> list[str]:
    parts = name.split(".")
    return [
        ".".join(parts[:end])
        for end in range(1, len(parts))
        if ".".join(parts[:end]) in project
    ]


def path_to(
    edges: Graph, start: str, wanted: Callable[[str], bool]
) -> list[str] | None:
    """The shortest chain of imports from ``start`` to a module that is wanted."""
    previous: dict[str, str | None] = {start: None}
    queue = deque([start])
    while queue:
        current = queue.popleft()
        if current != start and wanted(current):
            chain = [current]
            while (step := previous[chain[-1]]) is not None:
                chain.append(step)
            return chain[::-1]
        for target in sorted(edges.get(current, ())):
            if target not in previous:
                previous[target] = current
                queue.append(target)
    return None


def reachable(edges: Graph, start: str) -> set[str]:
    """Every module loaded by importing ``start``, itself included."""
    seen = {start}
    queue = deque([start])
    while queue:
        for target in edges.get(queue.popleft(), ()):
            if target not in seen:
                seen.add(target)
                queue.append(target)
    return seen


def cycles(edges: Graph) -> list[list[str]]:
    """Groups of modules that import each other, and modules that import themselves."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    found: list[list[str]] = []
    counter = 0
    for root in sorted(edges):
        if root in index:
            continue
        # Without recursion: a chain of modules may be longer than the stack allows.
        work: list[tuple[str, list[str]]] = [(root, sorted(edges.get(root, ())))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, rest = work[-1]
            if rest:
                target = rest.pop(0)
                if target not in edges:
                    continue
                if target not in index:
                    index[target] = low[target] = counter
                    counter += 1
                    stack.append(target)
                    on_stack.add(target)
                    work.append((target, sorted(edges.get(target, ()))))
                elif target in on_stack:
                    low[node] = min(low[node], index[target])
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] != index[node]:
                continue
            group: list[str] = []
            while True:
                member = stack.pop()
                on_stack.discard(member)
                group.append(member)
                if member == node:
                    break
            if len(group) > 1 or node in edges.get(node, ()):
                found.append(sorted(group))
    return sorted(found)


def top(name: str) -> str:
    """The distribution-level name: ``PIL`` for ``PIL.Image``."""
    return name.split(".")[0]
