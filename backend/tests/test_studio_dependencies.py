# SPDX-License-Identifier: MPL-2.0
"""
Which way imports may run between Supplier Studio and the classic editor.

Each rule is a function of a project, so the same rule runs on the real source
tree and on a copy of it with one fault added. A rule that could not fail
would prove nothing: every rule below has a fault it reports.

The rules read import statements; ``import_graph.py`` lists what that cannot
see. The last tests load the modules in a fresh interpreter instead, which
also sees what the libraries bring with them.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import tomllib
from functools import lru_cache
from pathlib import Path

import pytest

from . import import_graph as ig

BACKEND = Path(__file__).resolve().parents[1]
STUDIO = "app.services.studio"
ABOVE = ("app", "app.services")
"""The packages Python loads before any Studio module."""
ROUTER = "app.routers.studio"
"""The one classic-side module that may import Studio: its HTTP routes."""
READER = f"{STUDIO}.reader"

REAL = ig.read_project(BACKEND, "app")
STDLIB = sys.stdlib_module_names

LIBRARIES = {
    "aas_verification": {"aas_core3", "aas_core3_1"},
    "backup": {"pydantic"},
    "buyer": {"pydantic"},
    "buyer_schema": {"pydantic"},
    "guide_integers": {"aas_core3_1"},
    "model_codecs": {"aas_core3", "aas_core3_1"},
    "quantities": {"pydantic"},
    "reader": {"basyx"},
    "requirement_fields": {"pydantic"},
    "requirements": {"aas_core3", "aas_core3_1", "pydantic"},
    "safety": {"PIL", "pdfplumber"},
    "sources": {"openpyxl", "pdfplumber"},
}
"""
Every library a Studio module imports. A module that is not listed imports
none. A new entry is a decision to record here, not something to slip in.
"""

READ_BACK_USES = {"model_data", "package", "safety", "calendar_file"}
"""
The Studio modules the read-back may load. They hold plain data, the package
container and the input limits. None of them builds or checks a model.
"""
MODEL_SDKS = {"aas_core3", "aas_core3_1"}
"""The SDKs that write a model. The read-back uses a different one on purpose."""
READ_BACK_CALLERS = {"product_checks"}
"""The one place where what was written is compared with what was read back."""

NETWORK = {
    "socket", "ssl", "http.client", "http.server", "urllib.request", "ftplib",
    "smtplib", "poplib", "imaplib", "telnetlib", "xmlrpc", "socketserver",
    "asyncio", "select", "selectors", "webbrowser", "logging.handlers",
    "logging.config", "syslog", "wsgiref", "asyncore", "_socket", "_ssl",
    "httpx", "requests", "aiohttp", "urllib3", "websockets", "grpc", "anyio",
    "celery", "redis", "anthropic", "openai", "fastapi", "starlette", "uvicorn",
}  # fmt: skip
STORAGE = {
    "sqlite3", "_sqlite3", "dbm", "shelve", "tempfile", "shutil", "pickle", "marshal",
    "sqlalchemy", "pymongo", "psycopg", "psycopg2", "diskcache",
}  # fmt: skip
PROCESS = {
    "subprocess", "multiprocessing", "concurrent.futures", "os", "posix", "nt",
    "_posixsubprocess", "ctypes", "pty",
}  # fmt: skip
"""
Other programs, and the environment and file system through ``os``. The
modules under ``os`` and ``subprocess`` are listed here, and those under
``socket``, ``ssl`` and ``sqlite3`` on their lists: they offer the same
under another name.
"""

WRITES = {
    "write_text", "write_bytes", "unlink", "mkdir", "rmdir", "touch", "symlink_to",
    "hardlink_to", "link_to", "rename", "chmod", "lchmod", "copy_into", "move",
    "move_into", "extractall", "extract",
}  # fmt: skip
"""
Methods that change a file whatever they are given: those of a path, and the
two of an archive that unpack it to disk. A call of one of these names is
reported whatever the object is, since the scan cannot tell what a name
holds. ``copy`` is not among them: a path copies itself to the place it is
given, a dictionary copies itself and is given nothing. The scan tells the
two apart by the argument, as it does for ``replace``, and reads the mode
of ``open``.
"""
OS_WRITES = {"remove", "makedirs", "rmtree"}
"""
Three functions of ``os`` and ``shutil``, reported when they are called on
one of those two modules. A list and a set have a ``remove`` of their own.
"""
PATH_READS = {
    "absolute", "anchor", "as_posix", "as_uri", "cwd", "drive", "exists",
    "expanduser", "from_uri", "full_match", "glob", "group", "home", "info",
    "is_absolute", "is_block_device", "is_char_device", "is_dir", "is_fifo",
    "is_file", "is_junction", "is_mount", "is_relative_to", "is_reserved",
    "is_socket", "is_symlink", "iterdir", "joinpath", "lstat", "match", "name",
    "owner", "parent", "parents", "parser", "parts", "read_bytes", "read_text",
    "readlink", "relative_to", "resolve", "rglob", "root", "samefile", "stat",
    "stem", "suffix", "suffixes", "walk", "with_name", "with_segments",
    "with_stem", "with_suffix",
}  # fmt: skip
"""
What a path offers that changes no file, on Python 3.11 to 3.15. Every other
public name of a path is in ``WRITES`` or is ``open``, ``copy`` or ``replace``.
"""
FILES = {"ZipFile", "TarFile", "GzipFile", "BZ2File", "LZMAFile", "FileIO"}
"""Classes that write the file they are given when their mode says so."""
BUFFERS = {"BytesIO", "StringIO"}
"""What holds bytes or text in memory. Written there, nothing is a file."""
LIBRARY_WRITERS = {
    "AASXWriter": (0, "file"),
    "write_aas_json_file": (0, "file"),
    "write_aas_xml_file": (0, "file"),
    "save_workbook": (1, "filename"),
}
"""
Four writers of the libraries Studio uses that take a file name or a file,
each with the place of that argument. A list, not every writer they have.
"""


def in_studio(name: str) -> bool:
    return name == STUDIO or name.startswith(STUDIO + ".")


def short(name: str) -> str:
    return name[len(STUDIO) + 1 :] if name.startswith(STUDIO + ".") else name


def imports(project: ig.Project, name: str) -> list[ig.Import]:
    return ig.imports_of(
        name, project[name], is_package=name in ig.packages_of(project)
    )


def matches(module: str, listed: set[str]) -> bool:
    """Whether a dotted name is one of the listed modules or lies inside one."""
    return any(module == entry or module.startswith(entry + ".") for entry in listed)


def named(entry: ig.Import) -> list[str]:
    """Each dotted name an import may load: ``http.client`` for ``from http import client``."""
    return [entry.module, *(f"{entry.module}.{name}" for name in entry.names)]


def studio_leaves(project: ig.Project) -> list[str]:
    """Studio modules that import the application outside Studio."""
    found = set()
    for name in project:
        if not in_studio(name):
            continue
        for entry in imports(project, name):
            reached = ig.targets(project, entry) or [entry.module]
            for target in reached:
                if matches(target, {"app"}) and not in_studio(target):
                    found.add(f"{short(name)} -> {target}")
    return sorted(found)


def studio_reaches(project: ig.Project) -> list[str]:
    """
    The application modules outside Studio that Studio loads, with the chain.

    Follows imports through every module in between and through the packages
    above Studio, which Python loads first.
    """
    edges = ig.graph(project)
    found = set()
    for name in project:
        if not in_studio(name):
            continue
        chain = ig.path_to(
            edges, name, lambda step: not in_studio(step) and step not in ABOVE
        )
        if chain:
            found.add(" -> ".join(short(step) for step in chain))
    return sorted(found)


def into_studio(project: ig.Project, allowed: str = ROUTER) -> list[str]:
    """Modules outside Studio that import it, apart from the routes."""
    found = set()
    for name in project:
        if in_studio(name) or name == allowed:
            continue
        for entry in imports(project, name):
            for target in ig.targets(project, entry) or [entry.module]:
                if in_studio(target):
                    found.add(f"{name} -> {short(target)}")
    return sorted(found)


def libraries(project: ig.Project) -> dict[str, set[str]]:
    """The libraries each Studio module imports, leaving out the standard library."""
    found: dict[str, set[str]] = {}
    for name in project:
        if not in_studio(name):
            continue
        for entry in imports(project, name):
            outside = ig.outside(project, entry)
            if outside is None or matches(outside, {"app"}):
                continue
            if ig.top(outside) not in STDLIB:
                found.setdefault(short(name), set()).add(ig.top(outside))
    return found


def uses(project: ig.Project, listed: set[str]) -> list[str]:
    """Studio modules that import one of the listed modules themselves."""
    found = set()
    for name in project:
        if not in_studio(name):
            continue
        for entry in imports(project, name):
            if ig.targets(project, entry):
                continue
            for listing in listed:
                if any(matches(module, {listing}) for module in named(entry)):
                    found.add(f"{short(name)} uses {listing}")
    return sorted(found)


def reaches(project: ig.Project, listed: set[str]) -> list[str]:
    """Studio modules that load a module which imports one of the listed modules."""
    edges = ig.graph(project)
    direct = {
        name
        for name in project
        if any(
            matches(module, listed)
            for entry in imports(project, name)
            if not entry.typing_only and not ig.targets(project, entry)
            for module in named(entry)
        )
    }
    found = set()
    for name in project:
        if not in_studio(name):
            continue
        chain = (
            [name] if name in direct else ig.path_to(edges, name, direct.__contains__)
        )
        if chain:
            found.add(" -> ".join(short(step) for step in chain))
    return sorted(found)


def _mode_writes(modes: list[ast.expr]) -> bool:
    """Whether a mode is one that writes, or cannot be read from the source."""
    return any(
        not isinstance(mode, ast.Constant) or _text_writes(str(mode.value))
        for mode in modes
    )


def _text_writes(mode: str) -> bool:
    # ``r:xz`` and ``r|gz`` read an archive: what follows the mark names a
    # compression, not a mode.
    return bool(set(re.split("[:|]", mode)[0]) & {*"wax+"})


MODE = re.compile("[rwaxbt+]{1,3}")
"""A text that may be the mode of a file. ``data.xml`` is the name of one."""


def _choices(node: ast.expr) -> list[ast.expr]:
    """Each value an argument may be: itself, or those it chooses between."""
    if isinstance(node, ast.IfExp):
        return _choices(node.body) + _choices(node.orelse)
    if isinstance(node, ast.BoolOp):
        return [choice for value in node.values for choice in _choices(value)]
    return [node]


def _is_text(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _is_number(node: ast.expr) -> bool:
    if isinstance(node, ast.UnaryOp):
        node = node.operand
    return isinstance(node, ast.Constant) and not isinstance(node.value, str)


def _open_modes(node: ast.Call) -> list[ast.expr]:
    """
    What the mode of an ``open`` method may be, as far as the call shows.

    The mode is the argument given by name. Otherwise it is the second of
    two arguments, ``gzip.open(path, "w")``, or the first when the second is
    a number, ``path.open("w", 1024)``. A choice, ``"a" if more else "w"``,
    counts as each of its values. One argument alone may be a mode or a
    path to read, so only a text that looks like a mode is taken for one
    there. Arguments unpacked from a name hide the mode: they are returned
    as they are, which counts as a mode that cannot be read.
    """
    hidden = [arg for arg in node.args if isinstance(arg, ast.Starred)]
    hidden += [k.value for k in node.keywords if k.arg is None]
    if hidden:
        return hidden
    named = [k.value for k in node.keywords if k.arg == "mode"]
    if named:
        return [choice for mode in named for choice in _choices(mode)]
    if len(node.args) >= 2:
        return _choices(node.args[0 if _is_number(node.args[1]) else 1])
    return [
        choice
        for arg in node.args
        for choice in _choices(arg)
        if _is_text(choice) and MODE.fullmatch(choice.value)
    ]


def _in_memory(tree: ast.Module) -> set[tuple[int, str]]:
    """
    The names that hold bytes in memory, each with the function it belongs to.

    A name counts when its function gives it a value once, and that value is
    a new ``BytesIO`` or ``StringIO``. An archive written there is not a file. Anything else
    that gives the name a value takes it off the list: an argument of the
    function or of a ``lambda`` in it, a loop, a ``with``, an import, an
    ``except``, a ``match``, a function or class of that name, and a
    ``global`` or ``nonlocal`` anywhere in the file.
    """
    found = set()
    shared = {
        name
        for node in ast.walk(tree)
        if isinstance(node, ast.Global | ast.Nonlocal)
        for name in node.names
    }
    scopes = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef)
    ]
    for scope in scopes:
        stored: dict[str, int] = {}
        buffers: dict[str, int] = {}
        # The arguments of the function are among its own nodes.
        for node in _own(scope):
            for name in _bound(node):
                stored[name] = stored.get(name, 0) + 1
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and _is_buffer(node.value)
            ):
                buffers[node.targets[0].id] = buffers.get(node.targets[0].id, 0) + 1
        for name, count in buffers.items():
            if count == stored[name] == 1 and name not in shared:
                found.add((id(scope), name))
    return found


def _bound(node: ast.AST) -> list[str]:
    """The names one node gives a value to."""
    if isinstance(node, ast.Name):
        return [node.id] if isinstance(node.ctx, ast.Store) else []
    if isinstance(node, ast.arg):
        return [node.arg]
    if isinstance(node, ast.alias):
        return [node.asname or node.name.partition(".")[0]]
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return [node.name]
    if isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar):
        return [node.name] if node.name else []
    if isinstance(node, ast.MatchMapping):
        return [node.rest] if node.rest else []
    return []


def _own(scope: ast.AST):
    """The nodes of a function, leaving out the functions defined inside it."""
    pending = list(ast.iter_child_nodes(scope))
    while pending:
        node = pending.pop()
        yield node
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            pending.extend(ast.iter_child_nodes(node))


def _is_buffer(node: ast.expr | None) -> bool:
    return isinstance(node, ast.Call) and ig.called(node.func) in BUFFERS


def writes(project: ig.Project) -> list[str]:
    """
    Calls in Studio that open or change a file by name.

    A scan of the names in the source, not of what runs: it knows the names
    listed above and nothing of a writer kept under another name, or of one
    that is not on the lists.
    """
    return sorted(
        f"{short(name)} {report}"
        for name, source in project.items()
        if in_studio(name)
        for report in _writes_of(source)
    )


@lru_cache(maxsize=256)
def _writes_of(source: str) -> frozenset[str]:
    # The scan runs on the same tree many times with one module changed.
    found = set()
    tree = ast.parse(source)
    memory = _in_memory(tree)
    scope_of: dict[int, int] = {}
    for scope in ast.walk(tree):
        if isinstance(scope, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef):
            for node in _own(scope):
                scope_of[id(node)] = id(scope)

    def kept_in_memory(node: ast.Call, target: ast.expr | None) -> bool:
        if _is_buffer(target):
            return True
        return (
            isinstance(target, ast.Name) and (scope_of[id(node)], target.id) in memory
        )

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        function = node.func
        called = ig.called(function)
        modes = [k.value for k in node.keywords if k.arg == "mode"]
        if isinstance(function, ast.Name) and function.id == "open":
            found.add("calls open")
        elif isinstance(function, ast.Attribute) and function.attr in WRITES:
            found.add(f"calls {function.attr}")
        elif (
            isinstance(function, ast.Attribute)
            and function.attr in OS_WRITES
            and ig.called(function.value) in {"os", "shutil"}
        ):
            # ``os.remove(path)``, also as ``pathlib.os.remove(path)``.
            found.add(f"calls {function.attr}")
        elif isinstance(function, ast.Attribute) and function.attr == "open":
            # ``path.open("w")`` and ``gzip.open(path, "w")``. A mode that
            # is not a text cannot be read, and counts as one that writes.
            if _mode_writes(_open_modes(node)):
                found.add("opens a file to write")
        elif called in FILES:
            # ``ZipFile(target, "w")``: the mode is the second argument.
            target = ig.argument(node, 0, "fileobj")
            if _mode_writes(modes or node.args[1:2]) and not kept_in_memory(
                node, target
            ):
                found.add(f"writes a {called}")
        elif called in LIBRARY_WRITERS:
            # ``AASXWriter(target)``: a package written by the read-back's library.
            if not kept_in_memory(node, ig.argument(node, *LIBRARY_WRITERS[called])):
                found.add(f"calls {called}")
        elif called is not None and called.endswith("FileHandler"):
            found.add(f"calls {called}")
        elif isinstance(function, ast.Attribute) and function.attr == "save":
            # A workbook, an image or a document written by its library.
            if not kept_in_memory(node, node.args[0] if node.args else None):
                found.add("calls save")
        elif (
            isinstance(function, ast.Attribute)
            and function.attr == "replace"
            and len(node.args) == 1
            and not node.keywords
        ):
            # Text is replaced with two arguments. A path takes one.
            found.add("calls replace as a path does")
        elif (
            isinstance(function, ast.Attribute)
            and function.attr == "copy"
            and (node.args or node.keywords)
            and ig.called(function.value) != "copy"
        ):
            # A path is copied to the place given. ``copy.copy(value)`` copies a value.
            found.add("calls copy as a path does")
    return frozenset(found)


def read_back_loads(project: ig.Project) -> set[str]:
    """The Studio modules loaded by importing the read-back, itself left out."""
    reached = ig.reachable(ig.graph(project), READER)
    return {short(name) for name in reached if in_studio(name)} - {"reader", STUDIO}


def read_back_meets_writer(project: ig.Project) -> list[str]:
    """Modules the read-back loads that import an SDK the writer uses."""
    used = libraries(project)
    return sorted(
        f"{name} uses {sdk}"
        for name in read_back_loads(project) | {"reader"}
        for sdk in used.get(name, set()) & MODEL_SDKS
    )


def read_back_callers(project: ig.Project) -> set[str]:
    """Studio modules that import the read-back themselves."""
    return {
        short(name)
        for name in project
        if in_studio(name)
        and any(
            READER in ig.targets(project, entry) for entry in imports(project, name)
        )
    }


def studio_circles(project: ig.Project) -> list[list[str]]:
    """Studio modules that import each other, imports inside functions included."""
    edges = ig.graph(project, parents=False)
    return [
        [short(name) for name in group]
        for group in ig.cycles(edges)
        if any(in_studio(name) for name in group)
    ]


def with_(changes: dict[str, str]) -> dict[str, str]:
    return {**REAL, **changes}


def adding(module: str, text: str) -> dict[str, str]:
    """The real tree with ``text`` added at the end of one module."""
    name = module if module in REAL else f"{STUDIO}.{module}"
    return with_({name: f"{REAL[name]}\n{text}\n"})


def test_the_source_tree_was_read():
    studio = [name for name in REAL if in_studio(name)]
    assert len(REAL) > 150 and len(studio) > 25
    for name in (STUDIO, READER, ROUTER, *ABOVE, f"{STUDIO}.model_codecs"):
        assert name in REAL, name
    assert all(REAL[name].strip() for name in studio if name != STUDIO)


def test_studio_imports_nothing_of_the_application_outside_itself():
    assert studio_leaves(REAL) == []


def test_importing_studio_loads_nothing_of_the_application_outside_itself():
    assert studio_reaches(REAL) == []
    edges = ig.graph(REAL)
    for name in ABOVE:
        # The packages above Studio are loaded with it and must load nothing.
        assert edges[name] <= set(ABOVE), name


def test_the_application_reaches_studio_only_through_its_routes():
    assert into_studio(REAL) == []
    assert {
        target
        for entry in imports(REAL, ROUTER)
        for target in ig.targets(REAL, entry)
        if in_studio(target)
    } >= {f"{STUDIO}.delivery", f"{STUDIO}.requirements"}


def test_verifier_distribution_includes_only_its_dependency_closure():
    metadata = tomllib.loads((BACKEND.parent / "pyproject.toml").read_text())
    build = metadata["tool"]["hatch"]["build"]
    assert build["targets"]["wheel"]["sources"] == {"backend/app/services/studio": "idta_smt"}
    reached = ig.reachable(ig.graph(REAL), f"{STUDIO}.__main__")
    modules = {
        "__init__" if name == STUDIO else short(name)
        for name in reached if in_studio(name)
    }
    assert {"inspection", "reader", "verifier", "cli", "received", "__main__"} <= modules
    assert modules.isdisjoint({"delivery", "handoff", "backup", "sources"})
    files = {f"{module}.py" for module in modules} | {"resources", "inspection.schema.json"}
    assert set(build["only-include"]) == {f"backend/app/services/studio/{file}" for file in files}


def test_each_studio_module_imports_only_the_libraries_recorded_for_it():
    assert libraries(REAL) == LIBRARIES


def test_no_studio_module_reaches_the_network_storage_or_another_program():
    assert uses(REAL, NETWORK | STORAGE | PROCESS) == []
    assert reaches(REAL, NETWORK) == []
    assert reaches(REAL, STORAGE) == []
    assert reaches(REAL, PROCESS) == []
    assert writes(REAL) == []


def test_the_read_back_stays_apart_from_the_code_that_writes():
    assert read_back_loads(REAL) == READ_BACK_USES
    assert read_back_meets_writer(REAL) == []
    assert read_back_callers(REAL) == READ_BACK_CALLERS
    assert {name for name, used in LIBRARIES.items() if "basyx" in used} == {"reader"}
    codecs = ig.reachable(ig.graph(REAL), f"{STUDIO}.model_codecs")
    assert READER not in codecs


def test_no_modules_import_each_other_in_a_circle():
    assert studio_circles(REAL) == []
    # Across the whole application, for imports that run when a module loads.
    assert ig.cycles(ig.graph(REAL, deferred=False, parents=False)) == []


# --- The real tree with one fault ---------------------------------------------

EAGER_SERVICES = '''"""Backend services."""

from app.services.fetcher import TemplateFetcherService
from app.services.hydrator import HydratorService
from app.services.parser import ParserService

__all__ = ["TemplateFetcherService", "ParserService", "HydratorService"]
'''
"""How ``app/services/__init__.py`` loaded its three services before."""


def test_the_earlier_services_package_made_studio_load_the_classic_editor():
    # This is the import the rule was written for: no Studio module names the
    # classic editor, yet each one loaded its GitHub client, parser and writer.
    before = with_({"app.services": EAGER_SERVICES})
    assert studio_leaves(before) == []
    found = studio_reaches(before)
    assert "buyer_schema -> app.services -> app.services.fetcher" in found
    assert len(found) == len([name for name in REAL if in_studio(name)])
    assert "buyer_schema -> app.services -> app.services.fetcher" in reaches(
        before, {"httpx"}
    )


CLASSIC_IMPORTS = [
    "import app.services.fetcher",
    "import app.services.fetcher as client",
    "import json, app.services.fetcher as client",
    "from app.services import fetcher",
    "from app.services import fetcher as client",
    "from app.services.fetcher import TemplateFetcherService",
    "from app.services.fetcher import TemplateFetcherService as Client",
    "from app.services.fetcher import *",
    "from .. import fetcher",
    "from ..fetcher import TemplateFetcherService",
    "from ...services.fetcher import TemplateFetcherService",
    "def later():\n    from app.services.fetcher import TemplateFetcherService",
    "class Later:\n    from ..fetcher import TemplateFetcherService",
    "try:\n    from ..fetcher import TemplateFetcherService\nexcept ImportError:\n    pass",
    "import importlib\nclient = importlib.import_module('app.services.fetcher')",
    "from importlib import import_module\nclient = import_module('app.services.fetcher')",
    "import importlib\nclient = importlib.import_module('..fetcher', __package__)",
    "import importlib\nclient = importlib.import_module('..fetcher', package='app.services.studio')",
    "client = __import__('app.services.fetcher')",
    "import importlib\nclient = importlib.import_module(name='app.services.fetcher')",
    "import importlib\nclient = importlib.import_module(package=__package__, name='..fetcher')",
    "from importlib import import_module as load\nclient = load('app.services.fetcher')",
    "import importlib\nload = importlib.import_module\nclient = load('app.services.fetcher')",
    "load = __import__\nclient = load('app.services.fetcher')",
    "client = __import__(name='app.services.fetcher')",
    "client = __import__('fetcher', globals(), locals(), [], 2)",
    "client = __import__('fetcher', level=2)",
    "client = __import__('services', globals(), locals(), ['fetcher'], 3)",
    "client = __import__('app.services', fromlist=('fetcher',))",
    "import runpy\nrunpy.run_module('app.services.fetcher')",
    "from runpy import run_module as run\nrun(mod_name='app.services.fetcher')",
    "def later(client=__import__('app.services.fetcher')):\n    pass",
    "try:\n    import json\nexcept ImportError:\n    from .. import fetcher",
    "try:\n    pass\nfinally:\n    from .. import fetcher",
    "with open(__file__) as text:\n    from .. import fetcher",
]


@pytest.mark.parametrize("statement", CLASSIC_IMPORTS)
def test_a_studio_module_that_imports_the_classic_client_is_reported(statement):
    project = adding("material", statement)
    assert studio_leaves(project) == ["material -> app.services.fetcher"]
    assert "material -> app.services.fetcher" in studio_reaches(project)
    assert "material -> app.services.fetcher" in reaches(project, NETWORK)
    # And every module that loads this one now reaches the network with it.
    assert "delivery -> material -> app.services.fetcher" in reaches(project, NETWORK)


def test_an_import_for_type_checking_is_a_dependency_but_loads_nothing():
    project = adding(
        "material",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n"
        "    from app.services.fetcher import TemplateFetcherService",
    )
    assert studio_leaves(project) == ["material -> app.services.fetcher"]
    assert studio_reaches(project) == []
    assert reaches(project, NETWORK) == []


def test_a_classic_module_reached_through_others_is_reported_with_the_chain():
    # Through a second Studio module and through a classic one in between.
    project = with_(
        {
            f"{STUDIO}.material": REAL[f"{STUDIO}.material"]
            + "\nfrom . import calendar_file\n",
            f"{STUDIO}.calendar_file": REAL[f"{STUDIO}.calendar_file"]
            + "\nfrom app.utils import xsd_mapping\n",
        }
    )
    assert studio_leaves(project) == ["calendar_file -> app.utils.xsd_mapping"]
    found = studio_reaches(project)
    assert "calendar_file -> app.utils" in found
    assert "material -> calendar_file -> app.utils" in found


def test_a_classic_import_in_the_studio_package_itself_reaches_every_module():
    # A re-export in ``__init__`` is loaded by everything below it.
    project = adding(STUDIO, "from app.services.parser import ParserService")
    assert studio_leaves(project) == [f"{STUDIO} -> app.services.parser"]
    found = studio_reaches(project)
    assert f"buyer_schema -> {STUDIO} -> app.services.parser" in found
    assert len(found) == len([name for name in REAL if in_studio(name)])


def test_a_name_of_the_application_that_is_not_a_module_is_still_reported():
    assert studio_leaves(adding("material", "import app.no_such_module")) == [
        "material -> app.no_such_module"
    ]
    assert studio_leaves(adding("material", "from app import version")) == [
        "material -> app"
    ]


@pytest.mark.parametrize(
    "statement",
    [
        "from app.services.studio import material",
        "from app.services.studio.material import MATERIALS",
        "import app.services.studio.material as material",
        "from .studio import material",
        "from .studio.material import MATERIALS",
        "def later():\n    from app.services.studio.models import catalogue",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from .studio.models import Draft",
        "import importlib\nstudio = importlib.import_module('app.services.studio.models')",
    ],
)
def test_a_classic_module_that_imports_studio_is_reported(statement):
    found = into_studio(adding("app.services.parser", statement))
    assert len(found) == 1 and found[0].startswith("app.services.parser -> ")


def test_the_routes_are_the_only_exception_and_only_by_name():
    assert into_studio(REAL, allowed="app.routers.editor") == sorted(
        {
            f"{ROUTER} -> {short(target)}"
            for entry in imports(REAL, ROUTER)
            for target in ig.targets(REAL, entry)
            if in_studio(target)
        }
    )


@pytest.mark.parametrize(
    ("statement", "library"),
    [
        ("import httpx", "httpx"),
        ("import yaml as settings", "yaml"),
        ("from lxml import etree", "lxml"),
        ("from basyx.aas import model", "basyx"),
        ("def later():\n    import requests", "requests"),
        ("import importlib\nimportlib.import_module('numpy.linalg')", "numpy"),
        ("from scripts import build_studio_guides", "scripts"),
        ("from tests import studio_buyer", "tests"),
    ],
)
def test_a_library_that_is_not_recorded_for_a_module_is_reported(statement, library):
    found = libraries(adding("material", statement))
    assert found == {**LIBRARIES, "material": {library}}


def test_a_library_is_recorded_by_its_name_and_not_by_its_parts():
    # A limit: the part of a recorded library that talks to a database passes.
    found = libraries(adding("reader", "from basyx.aas.backend import couchdb"))
    assert found == LIBRARIES
    assert uses(adding("reader", "import basyx.aas.backend.couchdb"), NETWORK) == []


def test_a_recorded_library_in_another_module_is_reported():
    # ``basyx`` is recorded for the read-back alone, ``aas_core3`` for the codecs.
    found = libraries(adding("model_codecs", "from basyx.aas import model"))
    assert found["model_codecs"] == {"aas_core3", "aas_core3_1", "basyx"}
    assert libraries(adding("reader", "import aas_core3"))["reader"] == {
        "basyx",
        "aas_core3",
    }


BANNED = [
        ("import socket", "socket", NETWORK),
        ("import http.client", "http.client", NETWORK),
        ("from http import client", "http.client", NETWORK),
        ("from urllib import request", "urllib.request", NETWORK),
        ("from urllib.request import urlopen", "urllib.request", NETWORK),
        ("import urllib.request as web", "urllib.request", NETWORK),
        ("def later():\n    import asyncio", "asyncio", NETWORK),
        ("import httpx", "httpx", NETWORK),
        ("from starlette.requests import Request", "starlette", NETWORK),
        ("import logging.handlers", "logging.handlers", NETWORK),
        ("from logging import handlers", "logging.handlers", NETWORK),
        ("from logging.handlers import SocketHandler", "logging.handlers", NETWORK),
        ("import sqlite3", "sqlite3", STORAGE),
        ("from tempfile import NamedTemporaryFile", "tempfile", STORAGE),
        ("import shutil", "shutil", STORAGE),
        ("import pickle", "pickle", STORAGE),
        ("import subprocess", "subprocess", PROCESS),
        ("import os", "os", PROCESS),
        ("from os import environ", "os", PROCESS),
        ("import os.path", "os", PROCESS),
        ("__import__('subprocess')", "subprocess", PROCESS),
        ("import pty", "pty", PROCESS),
        ("spawn = __import__\nspawn('pty')", "pty", PROCESS),
        ("from concurrent.futures import ProcessPoolExecutor", "concurrent.futures", PROCESS),
        ("from concurrent import futures", "concurrent.futures", PROCESS),
        ("import logging.config", "logging.config", NETWORK),
        ("from logging import config", "logging.config", NETWORK),
        *(
            (f"import {name}", name, NETWORK)
            for name in (
                "ssl", "http.server", "ftplib", "smtplib", "poplib", "imaplib",
                "telnetlib", "xmlrpc", "socketserver", "select", "selectors",
                "webbrowser", "syslog", "wsgiref", "asyncore", "_socket", "_ssl", "requests",
                "aiohttp", "urllib3", "websockets", "grpc", "anyio", "celery",
                "redis", "anthropic", "openai", "fastapi", "uvicorn",
            )
        ),
        *(
            (f"import {name}", name, STORAGE)
            for name in (
                "_sqlite3", "dbm", "shelve", "marshal", "sqlalchemy", "pymongo",
                "psycopg", "psycopg2", "diskcache",
            )
        ),
        *(
            (f"import {name}", name, PROCESS)
            for name in ("multiprocessing", "ctypes", "posix", "nt", "_posixsubprocess")
        ),
]  # fmt: skip
"""An import of each listed module, and of some in more than one way."""


def test_every_listed_module_has_an_import_that_is_reported():
    # No name is on a list without a case below that it reports.
    for kind in (NETWORK, STORAGE, PROCESS):
        assert {module for _, module, listed in BANNED if listed is kind} == kind


@pytest.mark.parametrize(("statement", "module", "kind"), BANNED)
def test_a_network_storage_or_process_module_in_studio_is_reported(
    statement, module, kind
):
    project = adding("guide_bindings", statement)
    assert uses(project, kind) == [f"guide_bindings uses {module}"]
    found = reaches(project, kind)
    assert "guide_bindings" in found
    # Every module that loads it is reported with the way there.
    assert "published -> guide_bindings" in found
    assert any(chain.endswith(" -> published -> guide_bindings") for chain in found)


def test_the_parts_of_the_standard_library_studio_does_use_are_not_reported():
    for statement in (
        "from urllib.parse import urlsplit",
        "from http import HTTPStatus",
        "import zipfile, gzip, io, json, hashlib, pathlib, logging",
        "from importlib import metadata",
    ):
        project = adding("guide_bindings", statement)
        assert uses(project, NETWORK | STORAGE | PROCESS) == [], statement
        assert reaches(project, NETWORK | STORAGE | PROCESS) == [], statement


def test_a_listed_part_reached_through_its_package_is_not_reported():
    # A limit: the statement names the package, and the part is there only if
    # something else has loaded it. The rules read what is imported.
    for statement in (
        "import urllib\nurllib.request.urlopen('http://127.0.0.1:9/')",
        "import logging\nlogging.handlers.HTTPHandler('127.0.0.1:9', '/')",
        "import http\nhttp.client.HTTPConnection('127.0.0.1', 9)",
        # The same for a listed module that another module has imported.
        "import pathlib\npathlib.os.getcwd()",
        "from pathlib import os",
    ):
        project = adding("guide_bindings", statement)
        assert uses(project, NETWORK | STORAGE | PROCESS) == [], statement
        assert reaches(project, NETWORK | STORAGE | PROCESS) == [], statement


WRITTEN = [
        ("open('notes.txt', 'w').write('x')", "calls open"),
        ("open('notes.txt').read()", "calls open"),
        ("RESOURCES.joinpath('x').write_text('x')", "calls write_text"),
        ("RESOURCES.joinpath('x').write_bytes(b'x')", "calls write_bytes"),
        ("RESOURCES.joinpath('x').unlink()", "calls unlink"),
        ("RESOURCES.joinpath('x').mkdir()", "calls mkdir"),
        ("RESOURCES.joinpath('x').open('w')", "opens a file to write"),
        ("RESOURCES.joinpath('x').open(mode='ab')", "opens a file to write"),
        ("RESOURCES.joinpath('x').open(mode=chosen)", "opens a file to write"),
        ("gzip.open(RESOURCES / 'x', 'wb')", "opens a file to write"),
        ("RESOURCES.joinpath('x').rename('y')", "calls rename"),
        ("RESOURCES.joinpath('x').chmod(0o600)", "calls chmod"),
        ("RESOURCES.joinpath('x').lchmod(0o600)", "calls lchmod"),
        ("RESOURCES.joinpath('x').rmdir()", "calls rmdir"),
        ("RESOURCES.joinpath('x').touch()", "calls touch"),
        ("RESOURCES.joinpath('x').symlink_to('y')", "calls symlink_to"),
        ("RESOURCES.joinpath('x').hardlink_to('y')", "calls hardlink_to"),
        ("RESOURCES.joinpath('x').link_to(RESOURCES / 'y')", "calls link_to"),
        ("RESOURCES.joinpath('x').open('r+')", "opens a file to write"),
        ("RESOURCES.joinpath('x').open('rb+')", "opens a file to write"),
        ("RESOURCES.joinpath('x').open('w+')", "opens a file to write"),
        ("RESOURCES.joinpath('x').open('a' if chosen else 'r')", "opens a file to write"),
        ("RESOURCES.joinpath('x').open('r' if chosen else 'x')", "opens a file to write"),
        ("RESOURCES.joinpath('x').open(chosen or 'w')", "opens a file to write"),
        ("gzip.open(RESOURCES / 'x', 'rb' if chosen else 'wb')", "opens a file to write"),
        # The second of two arguments is the mode, whatever the first is.
        ("gzip.open(RESOURCES / 'x', chosen or 'rb')", "opens a file to write"),
        ("io.open(chosen, 'rb' if chosen else chosen)", "opens a file to write"),
        ("io.open('bundle.zip', chosen)", "opens a file to write"),
        ("io.open('bundle.zip', 'wb')", "opens a file to write"),
        ("tarfile.open(chosen, chosen or 'r')", "opens a file to write"),
        ("codecs.open(chosen, chosen or 'r', 'utf-8')", "opens a file to write"),
        ("gzip.open('notes.gz', mode=chosen or 'rb')", "opens a file to write"),
        ("tarfile.open('x.tar', 'x:xz')", "opens a file to write"),
        # Arguments unpacked from a name may hold a mode.
        ("RESOURCES.joinpath('x').open(*chosen)", "opens a file to write"),
        ("gzip.open(RESOURCES / 'x', **chosen)", "opens a file to write"),
        # A number after the mode is the size of the buffer.
        ("RESOURCES.joinpath('x').open('w', 1024)", "opens a file to write"),
        ("RESOURCES.joinpath('x').open(chosen, -1)", "opens a file to write"),
        # An archive unpacked to disk, whatever it was opened from.
        ("zipfile.ZipFile(io.BytesIO(b'')).extractall(RESOURCES)", "calls extractall"),
        ("zipfile.ZipFile(io.BytesIO(b'')).extract('a', RESOURCES)", "calls extract"),
        ("tarfile.open(fileobj=io.BytesIO(b'')).extractall(RESOURCES)", "calls extractall"),
        ("tarfile.open(fileobj=io.BytesIO(b'')).extract('a')", "calls extract"),
        ("archive.extractall()", "calls extractall"),
        ("shutil.rmtree(RESOURCES)", "calls rmtree"),
        ("os.makedirs('x')", "calls makedirs"),
        ("os.remove('x')", "calls remove"),
        ("pathlib.os.remove('x')", "calls remove"),
        ("shutil.os.makedirs('x')", "calls makedirs"),
        # What a path can do from Python 3.14.
        ("RESOURCES.joinpath('x').copy_into(RESOURCES)", "calls copy_into"),
        ("RESOURCES.joinpath('x').move(RESOURCES / 'y')", "calls move"),
        ("RESOURCES.joinpath('x').move_into(RESOURCES)", "calls move_into"),
        ("RESOURCES.joinpath('x').copy(RESOURCES / 'y')", "calls copy as a path does"),
        ("RESOURCES.joinpath('x').copy(target=chosen)", "calls copy as a path does"),
        ("gzip.open(RESOURCES / 'x', chosen)", "opens a file to write"),
        ("archive.open(chosen, chosen)", "opens a file to write"),
        ("RESOURCES.joinpath('x').replace(RESOURCES / 'y')", "calls replace as a path does"),
        ("zipfile.ZipFile(RESOURCES / 'x', 'w')", "writes a ZipFile"),
        ("zipfile.ZipFile('x.zip', mode='a')", "writes a ZipFile"),
        ("zipfile.ZipFile('x.zip', chosen)", "writes a ZipFile"),
        ("ZipFile(chosen, 'x')", "writes a ZipFile"),
        ("tarfile.TarFile('x.tar', 'w')", "writes a TarFile"),
        ("gzip.GzipFile('x.gz', 'wb')", "writes a GzipFile"),
        ("gzip.GzipFile(fileobj=chosen, mode='wb')", "writes a GzipFile"),
        ("bz2.BZ2File('x.bz2', 'w')", "writes a BZ2File"),
        ("lzma.LZMAFile('x.xz', 'w')", "writes a LZMAFile"),
        ("io.FileIO('x', 'w')", "writes a FileIO"),
        ("tarfile.open('x.tar', 'w:gz')", "opens a file to write"),
        ("logging.FileHandler('x.log')", "calls FileHandler"),
        ("RotatingFileHandler('x.log')", "calls RotatingFileHandler"),
        ("workbook.save('x.xlsx')", "calls save"),
        ("workbook.save(chosen)", "calls save"),
        ("workbook.save()", "calls save"),
        ("aasx.AASXWriter('x.aasx')", "calls AASXWriter"),
        ("AASXWriter(file=chosen)", "calls AASXWriter"),
        ("write_aas_json_file('x.json', store)", "calls write_aas_json_file"),
        ("write_aas_xml_file(data=store, file=chosen)", "calls write_aas_xml_file"),
        ("save_workbook(workbook, 'x.xlsx')", "calls save_workbook"),
        ("save_workbook(io.BytesIO(), chosen)", "calls save_workbook"),
        # A buffer that is not this function's own, or not only a buffer.
        ("buffer = chosen\n    zipfile.ZipFile(buffer, 'w')", "writes a ZipFile"),
        (
            "buffer = io.BytesIO()\n    buffer = chosen\n    zipfile.ZipFile(buffer, 'w')",
            "writes a ZipFile",
        ),
        (
            "buffer = io.BytesIO()\n    for buffer in [chosen]:\n"
            "        zipfile.ZipFile(buffer, 'w')",
            "writes a ZipFile",
        ),
        (
            "def inner():\n        held = io.BytesIO()\n    zipfile.ZipFile(held, 'w')",
            "writes a ZipFile",
        ),
        (
            "buffer = io.BytesIO()\n    def inner(buffer):\n"
            "        zipfile.ZipFile(buffer, 'w')",
            "writes a ZipFile",
        ),
        (
            "buffer = SpooledTemporaryFile()\n    zipfile.ZipFile(buffer, 'w')",
            "writes a ZipFile",
        ),
        # A buffer only when the caller gave nothing: the caller may give a file.
        (
            "if chosen == 'w':\n        chosen = io.BytesIO()\n"
            "    zipfile.ZipFile(chosen, 'w')",
            "writes a ZipFile",
        ),
        # A buffer whose name is given another value in a way that is not an assignment.
        (
            "output = io.BytesIO()\n    keep = lambda output: zipfile.ZipFile(output, 'w')",
            "writes a ZipFile",
        ),
        (
            "output = io.BytesIO()\n    def swap():\n        nonlocal output\n"
            "        output = chosen\n    swap()\n    zipfile.ZipFile(output, 'w')",
            "writes a ZipFile",
        ),
        (
            "output = io.BytesIO()\n    match chosen:\n        case str() as output:\n"
            "            pass\n    zipfile.ZipFile(output, 'w')",
            "writes a ZipFile",
        ),
        (
            "output = io.BytesIO()\n    match chosen:\n        case [*output]:\n"
            "            pass\n    zipfile.ZipFile(output, 'w')",
            "writes a ZipFile",
        ),
        (
            "output = io.BytesIO()\n    match chosen:\n        case {**output}:\n"
            "            pass\n    zipfile.ZipFile(output, 'w')",
            "writes a ZipFile",
        ),
        (
            "output = io.BytesIO()\n    from .model_data import TARGET as output\n"
            "    zipfile.ZipFile(output, 'w')",
            "writes a ZipFile",
        ),
        (
            "output = io.BytesIO()\n    import output\n    zipfile.ZipFile(output, 'w')",
            "writes a ZipFile",
        ),
        (
            "output = io.BytesIO()\n    try:\n        pass\n    except OSError as output:\n"
            "        pass\n    zipfile.ZipFile(output, 'w')",
            "writes a ZipFile",
        ),
        (
            "output = io.BytesIO()\n    def output():\n        pass\n"
            "    zipfile.ZipFile(output, 'w')",
            "writes a ZipFile",
        ),
        (
            "output = io.BytesIO()\n    class output:\n        pass\n"
            "    zipfile.ZipFile(output, 'w')",
            "writes a ZipFile",
        ),
        (
            "output = io.BytesIO()\n    with chosen as output:\n"
            "        zipfile.ZipFile(output, 'w')",
            "writes a ZipFile",
        ),
]  # fmt: skip
"""A statement that writes a file, and what the scan says of it."""


@pytest.mark.parametrize(("statement", "report"), WRITTEN)
def test_a_file_written_by_studio_is_reported(statement, report):
    project = adding("model_sources", f"def save(chosen='w'):\n    {statement}")
    assert writes(project) == [f"model_sources {report}"]


def test_every_listed_way_to_write_a_file_has_a_case_that_is_reported():
    reports = {report for _, report in WRITTEN}
    assert {f"calls {name}" for name in WRITES | OS_WRITES} <= reports
    assert {f"writes a {name}" for name in FILES} <= reports
    assert {f"calls {name}" for name in LIBRARY_WRITERS} <= reports


def test_every_public_name_of_a_path_is_known_to_write_or_to_read():
    # On the Python that runs the tests. A name added by a later version
    # fails here until it is put on one list or the other.
    public = {name for name in dir(Path) if not name.startswith("_")}
    assert public - WRITES - PATH_READS == {"open", "copy", "replace"} & public
    assert not WRITES & PATH_READS
    # The names are not all on every version, and each list has some here.
    assert {"write_text", "touch", "rename"} <= public & WRITES
    assert {"read_text", "exists", "joinpath"} <= public & PATH_READS


def test_a_file_written_outside_any_function_is_reported():
    project = adding("model_sources", "PACKED = zipfile.ZipFile('x.zip', 'w')")
    assert writes(project) == ["model_sources writes a ZipFile"]
    buffered = "BUFFER = io.BytesIO()\ndef save():\n    zipfile.ZipFile(BUFFER, 'w')"
    # The buffer belongs to the module. The function could be given another.
    assert writes(adding("model_sources", buffered)) == [
        "model_sources writes a ZipFile"
    ]
    # Written where it was made, it is a buffer, until a function may change it.
    own = "BUFFER = io.BytesIO()\nzipfile.ZipFile(BUFFER, 'w')"
    assert writes(adding("model_sources", own)) == []
    changed = own + "\ndef swap(target):\n    global BUFFER\n    BUFFER = target"
    assert writes(adding("model_sources", changed)) == [
        "model_sources writes a ZipFile"
    ]


def test_reading_a_resource_is_not_reported_as_writing():
    project = adding(
        "model_sources",
        "def load(text, old, new):\n    gzip.open(RESOURCES / 'x').read()\n"
        "    RESOURCES.joinpath('x').open().read()\n"
        "    RESOURCES.joinpath('x').open('rb').read()\n"
        "    RESOURCES.joinpath('x').read_bytes()\n"
        "    zipfile.ZipFile(RESOURCES / 'x').read('a')\n"
        "    zipfile.ZipFile(RESOURCES / 'x', 'r').read('a')\n"
        "    tarfile.TarFile('x.tar', mode='r')\n"
        "    gzip.GzipFile(fileobj=io.BytesIO(text), mode='rb')\n"
        "    text.replace(old, new)\n"
        "    text.replace(old, new, 1)\n"
        "    stamp.replace(tzinfo=None)\n"
        "    dataclasses.replace(text, name=new)\n"
        "    RESOURCES.joinpath('x').open('rb', 1024)\n"
        "    archive.open(old)\n"
        "    archive.open(old, 'r')\n"
        "    RESOURCES.joinpath('x').open('r' if old else 'rb')\n"
        "    RESOURCES.joinpath('x').open('rb', -1)\n"
        "    RESOURCES.joinpath('x').open('r', -1, 'utf-8')\n"
        "    io.open('package.aasx', 'rb')\n"
        "    io.open('package.aasx', 'r' if old else 'rb')\n"
        "    gzip.open('package.aasx', mode='rb')\n"
        # One text that does not look like a mode is the name of what is read.
        "    archive.open('data.xml')\n"
        "    archive.open('[Content_Types].xml')\n"
        "    Image.open('avatar.png')\n"
        # What follows the mark in the mode of an archive names a compression.
        "    tarfile.open('x.tar', 'r:xz')\n"
        "    tarfile.open('x.tar', 'r|xz')\n"
        "    gzip.open('package.aasx', mode='r' if old else 'rb')\n"
        "    tarfile.open('x.tar', mode='r:*')\n"
        "    archive.extractfile(old).read()\n"
        "    page.extract_text()\n"
        "    {'a': text}.copy()\n"
        # A list and a set remove an item, not a file.
        "    [old].remove(old)\n"
        "    seen = {old}\n"
        "    seen.remove(old)\n"
        "    self.pending.remove(old)\n"
        "    copy.copy(text)\n"
        "    copy.deepcopy(text)\n",
    )
    assert writes(project) == []


def test_an_archive_built_in_memory_is_not_reported_as_a_file():
    # ``package.py`` builds its container this way and returns the bytes.
    assert 'zipfile.ZipFile(output, "w")' in REAL[f"{STUDIO}.package"]
    # The read-back asks the SDK for a string, without opening a file.
    assert (
        "basyx_json.object_store_to_json(store, encoder=_ReaderEncoder)" in REAL[READER]
    )
    assert "write_aas_json_file(" not in REAL[READER]
    project = adding(
        "model_sources",
        "def pack():\n    output = io.BytesIO()\n"
        "    with zipfile.ZipFile(output, 'w') as package:\n        pass\n"
        "    zipfile.ZipFile(io.BytesIO(), 'w')\n"
        "    gzip.GzipFile(fileobj=output, mode='wb')\n"
        "    workbook.save(output)\n"
        "    workbook.save(io.BytesIO())\n"
        "    aasx.AASXWriter(output)\n"
        "    write_aas_json_file(io.BytesIO(), store)\n"
        "    write_aas_xml_file(file=output, data=store)\n"
        "    save_workbook(workbook, output)\n"
        "    aasx.AASXWriter(file=io.BytesIO())\n"
        "    write_aas_json_file(data=store, file=output)\n"
        "    save_workbook(workbook, filename=output)\n"
        "    rendered = io.StringIO()\n"
        "    basyx_json.write_aas_json_file(rendered, store)\n"
        "    return output.getvalue()\n"
        "async def pack_later():\n    held = BytesIO()\n"
        "    zipfile.ZipFile(held, mode='w')\n"
        # A function inside has a name of its own, which changes nothing here.
        "def pack_apart():\n    output = io.BytesIO()\n"
        "    def inner():\n        output = None\n"
        "    zipfile.ZipFile(output, 'w')\n",
    )
    assert writes(project) == []


def test_what_the_scan_for_written_files_cannot_see():
    # The scan knows names. These write a file and pass it.
    for statement in (
        "keep = RESOURCES.joinpath('x').write_text\n    keep('x')",
        "getattr(RESOURCES.joinpath('x'), 'write_text')('x')",
        "RESOURCES.joinpath('x').replace(target=RESOURCES / 'y')",
        "Archive = zipfile.ZipFile\n    Archive('x.zip', 'w')",
        "ET.ElementTree(ET.Element('a')).write('x.xml')",
        "LocalFileObjectStore('folder').add(chosen)",
        "json.dump({}, chosen)",
        # One argument that is not a text may be a path to read or a mode to write.
        "RESOURCES.joinpath('x').open(chosen)",
        "RESOURCES.joinpath('x').open(chosen.lower())",
        "RESOURCES.joinpath('x').open(chosen or 'r')",
        "logging.basicConfig(filename='x.log')",
        "fileinput.input('x', inplace=True)",
    ):
        project = adding("model_sources", f"def save(chosen='w'):\n    {statement}")
        assert writes(project) == [], statement


@pytest.mark.parametrize(
    "statement",
    [
        "from .model_codecs import parse_model",
        "from . import model_codecs",
        "from . import model_codecs as codecs",
        "from app.services.studio import model_codecs",
        "import app.services.studio.model_codecs",
        "def later():\n    from .model_codecs import parse_model",
        "import importlib\nimportlib.import_module('.model_codecs', __package__)",
    ],
)
def test_a_read_back_that_imports_the_codecs_is_reported(statement):
    project = adding("reader", statement)
    assert read_back_loads(project) == READ_BACK_USES | {
        "model_codecs",
        "guide_integers",
        "aas_verification",
    }
    assert read_back_meets_writer(project) == [
        "aas_verification uses aas_core3",
        "aas_verification uses aas_core3_1",
        "guide_integers uses aas_core3_1",
        "model_codecs uses aas_core3",
        "model_codecs uses aas_core3_1",
    ]


def test_a_read_back_that_reaches_the_writer_through_a_shared_module_is_reported():
    # The plain data module is shared. If it grew an SDK import, the read-back
    # would load the writer's SDK without a line of it changing.
    project = adding("model_data", "from .guide_integers import integer_limits")
    assert read_back_loads(project) == READ_BACK_USES | {"guide_integers"}
    assert read_back_meets_writer(project) == ["guide_integers uses aas_core3_1"]
    direct = adding("model_data", "import aas_core3")
    assert read_back_meets_writer(direct) == ["model_data uses aas_core3"]
    # Through the package itself, which every module loads.
    package = adding(STUDIO, "from .model_codecs import parse_model")
    assert "model_codecs" in read_back_loads(package)


def test_a_codec_that_imports_the_read_back_or_a_second_caller_is_reported():
    project = adding("model_codecs", "from .reader import read")
    assert read_back_callers(project) == READ_BACK_CALLERS | {"model_codecs"}
    assert READER in ig.reachable(ig.graph(project), f"{STUDIO}.model_codecs")
    assert read_back_callers(adding("delivery", "from . import reader")) == (
        READ_BACK_CALLERS | {"delivery"}
    )
    later = adding("delivery", "def later():\n    from . import reader")
    assert read_back_callers(later) == READ_BACK_CALLERS | {"delivery"}


@pytest.mark.parametrize(
    ("module", "statement", "circle"),
    [
        ("safety", "from .package import Part", ["package", "safety"]),
        ("safety", "from . import package", ["package", "safety"]),
        ("safety", "import app.services.studio.package", ["package", "safety"]),
        ("safety", "def later():\n    from .package import Part", ["package", "safety"]),
        ("safety", "from . import safety", ["safety"]),
        (
            "calendar_file",
            "from .model_sources import quick_start",
            ["calendar_file", "model_codecs", "model_data", "model_sources", "package",
             "published", "releases", "safety"],
        ),
    ],
)  # fmt: skip
def test_modules_that_import_each_other_are_reported(module, statement, circle):
    assert studio_circles(adding(module, statement)) == [circle]


def test_a_circle_through_a_name_the_package_re_exports_is_reported():
    # ``__init__`` loads a module that asks ``__init__`` for a name it has not set yet.
    project = with_(
        {
            STUDIO: REAL[STUDIO] + "\nfrom .safety import StudioError\n",
            f"{STUDIO}.safety": REAL[f"{STUDIO}.safety"]
            + "\nfrom app.services.studio import StudioError\n",
        }
    )
    assert studio_circles(project) == [[STUDIO, "safety"]]
    # The same when the statement also names a module of the package.
    mixed = with_(
        {
            STUDIO: REAL[STUDIO] + "\nfrom .safety import StudioError\n",
            f"{STUDIO}.safety": REAL[f"{STUDIO}.safety"]
            + "\nfrom app.services.studio import calendar_file, StudioError\n",
        }
    )
    assert studio_circles(mixed) == [[STUDIO, "safety"]]


def test_a_circle_in_the_classic_editor_is_reported_when_it_runs_on_import():
    eager = adding("app.utils.xsd_mapping", "from app.services import parser")
    found = ig.cycles(ig.graph(eager, deferred=False, parents=False))
    assert len(found) == 1 and {"app.utils.xsd_mapping", "app.services.parser"} <= set(
        found[0]
    )
    late = adding(
        "app.utils.xsd_mapping", "def later():\n    from app.services import parser"
    )
    assert ig.cycles(ig.graph(late, deferred=False, parents=False)) == []


# --- The macOS service --------------------------------------------------------

MACOS = BACKEND.parent / "desktop" / "macos"
MACOS_COPIES = {
    "app.config": "cp backend/app/{config,errors}.py",
    "app.errors": "cp backend/app/{config,errors}.py",
    "app.routers.studio": "cp backend/app/routers/studio.py",
    "app.utils.upload_security": "cp backend/app/utils/upload_security.py",
}
"""
The classic-side modules the macOS build copies next to the Studio package.
It copies ``upload_security`` although nothing in the service loads it.
"""
MACOS_EMPTY = {"app", "app.routers", "app.services", "app.utils"}
"""The packages it creates empty, which leaves the classic editor out."""


def missing_from_macos(project: ig.Project, server: str) -> list[str]:
    """What the macOS service would load and its build does not copy."""
    staged = {**project, **dict.fromkeys(MACOS_EMPTY, ""), "server": server}
    reached = ig.reachable(ig.graph(staged), "server")
    return sorted(
        name
        for name in reached
        if name != "server"
        and not in_studio(name)
        and name not in MACOS_EMPTY
        and name not in MACOS_COPIES
    )


def test_the_macos_service_copies_every_module_its_routes_load():
    script = (MACOS / "build-service.sh").read_text(encoding="utf-8")
    server = (MACOS / "server.py").read_text(encoding="utf-8")
    for line in (*MACOS_COPIES.values(), "cp -R backend/app/services/studio"):
        assert line in script, line
    # Nothing else of the application is copied, and the packages start empty.
    assert script.count("cp ") == len(set(MACOS_COPIES.values())) + 2
    for package in MACOS_EMPTY:
        folder = package.replace(".", "/")
        assert f'"$stage/{folder}/__init__.py"' in script, package
    assert missing_from_macos(REAL, server) == []
    assert ROUTER in ig.reachable(ig.graph({**REAL, "server": server}), "server")


@pytest.mark.parametrize(
    ("module", "statement", "missing"),
    [
        (ROUTER, "from app.dependencies import get_fetcher", "app.dependencies"),
        (ROUTER, "def later():\n    from app import metrics", "app.metrics"),
        ("app.config", "from app.utils import xsd_mapping", "app.utils.xsd_mapping"),
        ("app.errors", "from app import metrics", "app.metrics"),
        (
            f"{STUDIO}.material",
            "from app.services import fetcher",
            "app.services.fetcher",
        ),
    ],
)
def test_a_module_the_macos_build_does_not_copy_is_reported(module, statement, missing):
    server = (MACOS / "server.py").read_text(encoding="utf-8")
    assert missing in missing_from_macos(adding(module, statement), server)
    late = server + "\nfrom app.services.parser import ParserService\n"
    assert "app.services.parser" in missing_from_macos(REAL, late)


# --- Reading imports ----------------------------------------------------------


def test_every_form_of_import_is_read_with_relative_names_made_absolute():
    source = "\n".join(
        [
            "import a",
            "import a.b as c, d",
            "from a import b",
            "from a.b import c as d, e",
            "from . import f",
            "from .g import h",
            "from .. import i",
            "from ..j import k",
            "from a import *",
            "def later():",
            "    import m",
            "    lambda: __import__('n')",
            "async def much_later():",
            "    from . import o",
            "class Body:",
            "    import p",
            "if TYPE_CHECKING:",
            "    import q",
            "else:",
            "    import r",
            "if typing.TYPE_CHECKING:",
            "    from . import s",
            "import_module('t.u')",
            "importlib.import_module('.v', __package__)",
            "importlib.import_module('..w', package='x.y')",
            "importlib.import_module(name)",
            "importlib.import_module('.z')",
            "# import commented",
            "text = 'import quoted'",
        ]
    )
    found = [
        (e.module, e.names, e.deferred, e.typing_only, e.dynamic)
        for e in ig.imports_of("pkg.sub.mod", source)
    ]
    assert found == [
        ("a", (), False, False, False),
        ("a.b", (), False, False, False),
        ("d", (), False, False, False),
        ("a", ("b",), False, False, False),
        ("a.b", ("c", "e"), False, False, False),
        ("pkg.sub", ("f",), False, False, False),
        ("pkg.sub.g", ("h",), False, False, False),
        ("pkg", ("i",), False, False, False),
        ("pkg.j", ("k",), False, False, False),
        ("a", ("*",), False, False, False),
        ("m", (), True, False, False),
        ("n", (), True, False, True),
        ("pkg.sub", ("o",), True, False, False),
        ("p", (), False, False, False),
        ("q", (), False, True, False),
        ("r", (), False, False, False),
        ("pkg.sub", ("s",), False, True, False),
        ("t.u", (), False, False, True),
        ("pkg.sub.v", (), False, False, True),
        ("x.w", (), False, False, True),
    ]


def test_an_import_is_read_in_every_branch_of_a_statement():
    source = "\n".join(
        [
            "try:",
            "    import a",
            "except ImportError:",
            "    import b",
            "except (KeyError, ValueError) as error:",
            "    from . import c",
            "else:",
            "    import d",
            "finally:",
            "    import e",
            "with open(path) as text:",
            "    import f",
            "for item in items:",
            "    import g",
            "else:",
            "    import h",
            "while waiting:",
            "    import i",
            "match item:",
            "    case 1:",
            "        import j",
            "if item:",
            "    import k",
            "elif other:",
            "    import l",
            "else:",
            "    import m",
            "values = [__import__('n') for item in items]",
            "value = __import__('o') if item else __import__('p')",
        ]
    )
    found = ig.imports_of("pkg.mod", source)
    assert [entry.module for entry in found] == [*"ab", "pkg", *"defghijklmnop"]
    assert not any(entry.deferred or entry.typing_only for entry in found)


def test_an_import_under_a_test_that_type_checking_is_off_runs():
    # Only ``if TYPE_CHECKING:`` itself never runs. Its opposite always does.
    source = "\n".join(
        [
            "if not TYPE_CHECKING:",
            "    import a",
            "else:",
            "    import b",
            "if TYPE_CHECKING and other:",
            "    import c",
            "if TYPE_CHECKING:",
            "    import d",
            "elif other:",
            "    import e",
        ]
    )
    found = {e.module: e.typing_only for e in ig.imports_of("pkg.mod", source)}
    assert found == {"a": False, "b": False, "c": False, "d": True, "e": False}


def test_a_decorator_and_a_default_value_run_when_the_function_is_defined():
    source = "\n".join(
        [
            "@__import__('a').decorator",
            "def first(x=__import__('b'), *, y=__import__('c')) -> __import__('d'):",
            "    import e",
            "    def inner(z=__import__('f')):",
            "        pass",
            "@importlib.import_module('g').decorator",
            "async def second(x: __import__('h') = None):",
            "    import i",
            "third = lambda x=__import__('j'): __import__('k')",
            "@__import__('l').decorator",
            "class Fourth(__import__('m').Base):",
            "    def method(self, x=__import__('n')):",
            "        import o",
        ]
    )
    found = {e.module: e.deferred for e in ig.imports_of("pkg.mod", source)}
    assert found == {
        "a": False, "b": False, "c": False, "d": False, "e": True, "f": True,
        "g": False, "h": False, "i": True, "j": False, "k": True, "l": False,
        "m": False, "n": False, "o": True,
    }  # fmt: skip
    # An annotation runs then too, unless the file makes annotations wait.
    waiting = "from __future__ import annotations\n" + source
    found = {e.module: e.deferred for e in ig.imports_of("pkg.mod", waiting)}
    assert [name for name in "abcdefghijklmno" if found[name]] == [*"defhiko"]
    later = "def outer():\n    def inner(x: __import__('a')) -> __import__('b'):\n        pass"
    assert all(e.deferred for e in ig.imports_of("pkg.mod", later))
    # So a default value is part of what loads with the module.
    project = {
        "mod": "def later(x=__import__('other')):\n    import late",
        "other": "",
        "late": "",
    }
    assert ig.graph(project, deferred=False)["mod"] == {"other"}
    assert ig.graph(project)["mod"] == {"other", "late"}


def test_a_loading_function_is_read_however_its_arguments_are_given():
    def read(source: str, importer: str = "pkg.sub.mod", **options) -> list[tuple]:
        return [
            (entry.module, entry.names, entry.dynamic)
            for entry in ig.imports_of(importer, source, **options)
        ]

    for source, module, names in (
        ("import_module('a.b')", "a.b", ()),
        ("import_module(name='a.b')", "a.b", ()),
        ("import_module('.c', 'x.y')", "x.y.c", ()),
        ("import_module(package='x.y', name='..c')", "x.c", ()),
        ("import_module(name='.c', package=__package__)", "pkg.sub.c", ()),
        ("__import__('a.b')", "a.b", ()),
        ("__import__(name='a.b')", "a.b", ()),
        ("__import__('c', globals(), locals(), [], 1)", "pkg.sub.c", ()),
        ("__import__('c', globals(), locals(), [], 2)", "pkg.c", ()),
        ("__import__('c', level=1)", "pkg.sub.c", ()),
        ("__import__('c', level=2)", "pkg.c", ()),
        ("__import__('c', level=0)", "c", ()),
        ("__import__('', globals(), locals(), ['c'], 1)", "pkg.sub", ("c",)),
        ("__import__('a', globals(), locals(), ['b', 'c'])", "a", ("b", "c")),
        ("__import__('a', fromlist=('b',))", "a", ("b",)),
        ("__import__('a', fromlist=['b', other])", "a", ("b",)),
        ("__import__('a', fromlist=names)", "a", ()),
        ("importlib.__import__('a')", "a", ()),
        ("builtins.__import__('a')", "a", ()),
        ("run_module('a.b')", "a.b", ()),
        ("runpy.run_module(mod_name='a.b', run_name='__main__')", "a.b", ()),
    ):
        assert read(source) == [(module, names, True)], source
    # In a package, a relative name starts one level lower.
    assert read("__import__('c', level=1)", "pkg.sub", is_package=True) == [
        ("pkg.sub.c", (), True)
    ]
    assert read("import_module('.c', __package__)", "pkg.sub", is_package=True) == [
        ("pkg.sub.c", (), True)
    ]
    # A level that is computed is read as none.
    assert read("__import__('c', level=depth)") == [("c", (), True)]


def test_a_loading_function_under_another_name_is_followed_in_one_step():
    for source in (
        "from importlib import import_module as load\nload('a.b')",
        "from runpy import run_module as load\nload('a.b')",
        "from builtins import __import__ as load\nload('a.b')",
        "load = importlib.import_module\nload('a.b')",
        "load = import_module\nload('a.b')",
        "load = __import__\nload('a.b')",
        "def later():\n    load('a.b')\nload = runpy.run_module",
    ):
        found = [e.module for e in ig.imports_of("x", source) if e.dynamic]
        assert found == ["a.b"], source
    for source in (
        "from importlib import import_module\nload('a.b')",
        "from importlib import reload as load\nload('a.b')",
        "load = importlib.reload\nload('a.b')",
        "load, other = __import__, None\nload('a.b')",
        "keep = load = __import__\nload('a.b')",
        "load = importlib.import_module\nother.load('a.b')",
        "run('a.b')",
    ):
        assert [e for e in ig.imports_of("x", source) if e.dynamic] == [], source


def test_a_relative_import_in_a_package_starts_from_the_package_itself():
    inside = ig.imports_of(
        "pkg.sub", "from . import a\nfrom .. import b", is_package=True
    )
    assert [(e.module, e.names) for e in inside] == [
        ("pkg.sub", ("a",)),
        ("pkg", ("b",)),
    ]
    module = ig.imports_of("pkg.sub", "from . import a\nfrom .. import b")
    assert [(e.module, e.names) for e in module] == [("pkg", ("a",)), ("", ("b",))]


def test_an_import_loads_the_module_named_and_the_packages_above_it():
    project = {
        "pkg": "from .a import one",
        "pkg.a": "",
        "pkg.b": "from . import a, missing\nfrom pkg import one\nimport other",
        "pkg.c": "import pkg.a",
        # One statement that names a module and a name the package holds.
        "pkg.e": "from pkg import c, one",
        "pkg.f": "from pkg import c",
        "pkg.deep": "",
        "pkg.deep.d": "from .. import b",
        "lone": "def later():\n    import pkg.deep.d",
    }
    assert ig.graph(project, parents=False) == {
        "pkg": {"pkg.a"},
        "pkg.a": set(),
        "pkg.b": {"pkg", "pkg.a"},
        "pkg.c": {"pkg.a"},
        "pkg.e": {"pkg", "pkg.c"},
        "pkg.f": {"pkg.c"},
        "pkg.deep": set(),
        "pkg.deep.d": {"pkg.b"},
        "lone": {"pkg.deep.d"},
    }
    with_parents = ig.graph(project)
    assert with_parents["pkg.c"] == {"pkg", "pkg.a"}
    assert with_parents["lone"] == {"pkg", "pkg.deep", "pkg.deep.d"}
    assert ig.graph(project, deferred=False)["lone"] == set()
    assert ig.reachable(with_parents, "lone") == {
        "lone", "pkg", "pkg.a", "pkg.b", "pkg.deep", "pkg.deep.d",
    }  # fmt: skip
    assert ig.cycles(ig.graph(project, parents=False)) == []
    assert ig.path_to(with_parents, "lone", lambda name: name == "pkg.a") == [
        "lone",
        "pkg",
        "pkg.a",
    ]
    assert ig.path_to(with_parents, "pkg.a", lambda name: name == "lone") is None
    outside = [ig.outside(project, e) for e in ig.imports_of("pkg.b", project["pkg.b"])]
    assert outside == [None, None, "other"]


def test_an_import_that_names_nothing_still_loads_the_packages_on_the_way():
    # Python imports ``pkg`` and ``pkg.deep`` before it fails on the last name.
    project = {
        "pkg": "",
        "pkg.deep": "",
        "lost": "import pkg.deep.missing",
        "taken": "from pkg.deep.missing import name",
        "apart": "import other.deep.missing",
    }
    edges = ig.graph(project)
    assert edges["lost"] == edges["taken"] == {"pkg", "pkg.deep"}
    assert edges["apart"] == set()
    assert ig.graph(project, parents=False)["lost"] == set()


def test_what_the_reading_cannot_see_is_a_name_that_is_computed():
    for source in (
        "name = 'app.services.fetcher'\nimportlib.import_module(name)",
        "importlib.import_module('app.services.' + 'fetcher')",
        "__import__(name)",
        "__import__(name=name)",
        "importlib.import_module(*names)",
        "exec('import app.services.fetcher')",
        "sys.modules['app.services.fetcher']",
        "getattr(importlib, 'import_module')('app.services.fetcher')",
        "loaders = [importlib.import_module]\nloaders[0]('app.services.fetcher')",
        "pkgutil.resolve_name('app.services.fetcher')",
        "importlib.util.find_spec('app.services.fetcher').loader.load_module()",
        "importlib.import_module('.fetcher', package=anchor)",
        "runpy.run_module(name)",
        "runpy.run_path('app/services/fetcher.py')",
        "importlib.import_module(f'app.services.fetcher')",
    ):
        assert ig.imports_of("x", source) == [], source


def test_circles_are_found_whatever_their_size_and_shape():
    def found(edges: dict[str, set[str]]) -> list[list[str]]:
        return ig.cycles(edges)

    assert found({"a": {"b"}, "b": {"c"}, "c": set()}) == []
    assert found({"a": {"b"}, "b": {"a"}}) == [["a", "b"]]
    assert found({"a": {"a"}}) == [["a"]]
    assert found({"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"a"}}) == [["a", "b", "c"]]
    assert found({"a": {"b"}, "b": {"a"}, "c": {"d"}, "d": {"c"}, "e": {"a", "c"}}) == [
        ["a", "b"],
        ["c", "d"],
    ]
    assert found({"a": {"missing"}}) == []
    # Two circles that share a module are one group.
    assert found({"a": {"b", "c"}, "b": {"a"}, "c": {"a"}}) == [["a", "b", "c"]]
    # Longer than Python's own recursion allows.
    size = 5000
    chain = {f"m{i:04}": {f"m{(i + 1) % size:04}"} for i in range(size)}
    assert [len(group) for group in found(chain)] == [size]
    del chain[f"m{size - 1:04}"]
    assert found(chain) == []


# --- Loading the modules ------------------------------------------------------

WATCHED = (
    "socket.connect", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname",
    "socket.sendto", "socket.sendmsg", "subprocess.Popen", "os.system", "os.exec",
    "os.fork", "os.posix_spawn", "os.spawn", "sqlite3.connect", "urllib.Request",
    "os.remove", "os.rename", "os.mkdir", "os.rmdir", "os.symlink", "os.link",
    "os.chmod", "os.chown", "os.truncate", "os.utime", "os.putenv", "os.unsetenv",
    "shutil.rmtree", "shutil.copyfile", "shutil.move", "tempfile.mkstemp",
    "tempfile.mkdtemp", "webbrowser.open",
)  # fmt: skip
"""The audit events of the interpreter that mean a module did something."""

PROBE = r"""
import importlib, json, os, sys

events = []
WATCHED = @WATCHED@
CHANGING = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND

def hook(event, args):
    if event in WATCHED:
        events.append(event)
    elif event == "open":
        # The interpreter gives the flags of every file it opens, whatever
        # the mode was written as: ``r+`` arrives as ``O_RDWR``.
        flags = (list(args) + [None, None, None])[2]
        if isinstance(flags, int) and flags & CHANGING:
            events.append("open to write")

sys.addaudithook(hook)
before = set(sys.modules)
by = {}
for name in sys.argv[1:]:
    start = len(events)
    importlib.import_module(name)
    by[name] = events[start:]
print(json.dumps({"loaded": sorted(set(sys.modules) - before), "events": events, "by": by}))
""".replace("@WATCHED@", repr(WATCHED))
"""
Imports the modules named and reports what was loaded and what they did, as
a whole and for each module named.
"""

MUST_NOT_LOAD = {
    "httpx", "requests", "aiohttp", "urllib3", "websockets", "anyio",
    "fastapi", "starlette", "uvicorn", "celery", "redis", "anthropic", "openai",
    "asyncio", "ssl", "http.client", "urllib.request", "sqlite3",
    "multiprocessing",
}  # fmt: skip
"""
Modules that no Studio module and no library of Studio's loads. ``socket``,
``subprocess``, ``tempfile`` and ``shutil`` are not listed: the libraries
load them without using them, which the events below show.
"""


def probe(modules: list[str], *more_paths: Path) -> dict:
    result = subprocess.run(
        [sys.executable, "-c", PROBE, *modules],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=BACKEND,
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join(str(path) for path in (BACKEND, *more_paths)),
            "PYTHONDONTWRITEBYTECODE": "1",
        },
    )
    assert result.returncode == 0, result.stderr[-2000:]
    return json.loads(result.stdout.splitlines()[-1])


def not_for_studio(loaded: list[str]) -> list[str]:
    """What was loaded that Studio must not load: the classic editor and a client."""
    return sorted(
        name
        for name in loaded
        if name in MUST_NOT_LOAD
        or (matches(name, {"app"}) and not in_studio(name) and name not in ABOVE)
    )


STUDIO_MODULES = sorted(name for name in REAL if in_studio(name))


def test_loading_every_studio_module_loads_no_classic_module_and_no_client():
    report = probe(STUDIO_MODULES)
    loaded = report["loaded"]
    assert set(STUDIO_MODULES) <= set(loaded)
    assert not_for_studio(loaded) == []
    # Nothing was connected to, started or written while they loaded.
    assert report["events"] == []


def test_loading_one_plain_studio_module_loads_no_sdk_at_all():
    loaded = probe([f"{STUDIO}.buyer_schema"])["loaded"]
    assert not_for_studio(loaded) == []
    tops = {ig.top(name) for name in loaded}
    assert not tops & {"basyx", "aas_core3", "aas_core3_1", "lxml", "httpx", "PIL"}
    assert "pydantic" in tops


def test_the_three_services_still_come_from_the_services_package():
    code = (
        "import sys, app.services as services\n"
        "assert 'app.services.fetcher' not in sys.modules\n"
        "from app.services import HydratorService, ParserService, TemplateFetcherService\n"
        "from app.services.fetcher import TemplateFetcherService as direct\n"
        "assert TemplateFetcherService is direct is services.TemplateFetcherService\n"
        "assert services.__all__ == ['TemplateFetcherService', 'ParserService', 'HydratorService']\n"
        "assert set(services.__all__) <= set(dir(services))\n"
        "scope = {}\n"
        "exec('from app.services import *', scope)\n"
        "assert scope['ParserService'] is ParserService\n"
        "assert scope['HydratorService'].__module__ == 'app.services.hydrator'\n"
        "try:\n    services.NoSuchService\nexcept AttributeError as error:\n"
        "    assert 'NoSuchService' in str(error)\nelse:\n    raise SystemExit('no error')\n"
        "from app.services import settings_service\n"
        "print('ok')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        cwd=BACKEND,
        env={**os.environ, "PYTHONPATH": str(BACKEND)},
    )
    assert result.returncode == 0, result.stderr[-2000:]
    assert result.stdout.strip() == "ok"


FAULTS = {
    "connects": "import socket\ntry:\n    socket.create_connection(('127.0.0.1', 9), 0.2)\nexcept OSError:\n    pass\n",
    "resolves": "import socket\ntry:\n    socket.getaddrinfo('localhost', 80)\nexcept OSError:\n    pass\n",
    "starts": "import subprocess, sys\nsubprocess.run([sys.executable, '-c', 'pass'], check=False)\n",
    "writes": "from pathlib import Path\nPath(__file__).with_name('written.txt').write_text('x')\n",
    "appends": "from pathlib import Path\nwith open(Path(__file__).with_name('log.txt'), 'a') as log:\n    log.write('x')\n",
    "stores": "import sqlite3\nsqlite3.connect(':memory:').close()\n",
    "removes": "import os\ntry:\n    os.remove(__file__ + '.missing')\nexcept OSError:\n    pass\n",
    "creates": "import os\nos.close(os.open(__file__ + '.made', os.O_CREAT | os.O_RDONLY))\n",
    "links": "import os\ntry:\n    os.symlink(__file__, __file__ + '.link')\nexcept OSError:\n    pass\n",
    "permits": "import os\nos.chmod(__file__, 0o600)\n",
    "sets": "import os\nos.environ['STUDIO_PROBE'] = '1'\n",
    "updates": "open(__file__, 'r+').close()\n",
    "claims": "try:\n    open(__file__ + '.new', 'x').close()\nexcept OSError:\n    pass\n",
    # A file that is not there is opened with one flag that would change it.
    **{
        f"opens_{flag[2:].lower()}": "import os\ntry:\n"
        f"    os.close(os.open(__file__ + '.none', os.O_RDONLY | os.{flag}))\n"
        "except OSError:\n    pass\n"
        for flag in ("O_WRONLY", "O_RDWR", "O_TRUNC", "O_APPEND")
    },
    "classic": "import app.services.fetcher\n",
    "settings": "import app.config\n",
    "mapping": "from app.utils import xsd_mapping\n",
    "offered": "from app.services import ParserService\n",
    "client": "import httpx\n",
    "serves": "def later():\n    import app.services.fetcher\n\nimport asyncio\n",
    "loads": "import ssl, http.client, urllib.request, sqlite3, multiprocessing\nimport anyio, fastapi, httpx, starlette, uvicorn\n",
    "binds": "import socket\nwith socket.socket() as server:\n    server.bind(('127.0.0.1', 0))\n",
    "names": "import socket\ntry:\n    socket.gethostbyname('localhost')\nexcept OSError:\n    pass\n",
    "sends": "import socket\nwith socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:\n    for send in (lambda: sender.sendto(b'x', ('127.0.0.1', 9)), lambda: sender.sendmsg([b'x'], [], 0, ('127.0.0.1', 9))):\n        try:\n            send()\n        except OSError:\n            pass\n",
    # Asked directly, whatever proxy the machine that runs the tests is set to use.
    "asks": "import urllib.request\ndirect = urllib.request.build_opener(urllib.request.ProxyHandler({}))\ntry:\n    direct.open('http://127.0.0.1:9/', timeout=0.2)\nexcept OSError:\n    pass\n",
    "shells": "import os\nos.system('exit 0')\n",
    "forks": "import os\nchild = os.fork()\nif child == 0:\n    os._exit(0)\nos.waitpid(child, 0)\n",
    "spawns": "import os, sys\nos.waitpid(os.posix_spawn(sys.executable, [sys.executable, '-c', 'pass'], os.environ), 0)\n",
    "changes": "import os\nmade = __file__ + '.made'\nopen(made, 'w').close()\nfor change in (\n    lambda: os.rename(made, made + '.2'),\n    lambda: os.mkdir(made + '.d'),\n    lambda: os.rmdir(made + '.d'),\n    lambda: os.link(made + '.2', made + '.3'),\n    lambda: os.truncate(made + '.2', 0),\n    lambda: os.utime(made + '.2'),\n    lambda: os.chown(made + '.2', -1, -1),\n    lambda: os.environ.update(STUDIO_GONE='1'),\n    lambda: os.environ.pop('STUDIO_GONE'),\n):\n    try:\n        change()\n    except OSError:\n        pass\n",
    "copies": "import os, shutil, tempfile\nhere = os.path.dirname(__file__)\nhandle, made = tempfile.mkstemp(dir=here)\nos.close(handle)\nfolder = tempfile.mkdtemp(dir=here)\nshutil.copyfile(made, made + '.2')\nshutil.move(made + '.2', made + '.3')\nshutil.rmtree(folder)\n",
    # These three are announced, not done: one replaces the interpreter, one
    # opens a browser and one is raised on Windows alone.
    "announces": "import sys\nfor event in ('os.exec', 'os.spawn', 'webbrowser.open'):\n    sys.audit(event, 'x')\n",
    "quiet": "import os, socket, subprocess, tempfile\nfrom pathlib import Path\nTEXT = Path(__file__).read_text()\nos.close(os.open(__file__, os.O_RDONLY))\nopen(__file__, 'rb').close()\n\ndef later():\n    socket.create_connection(('127.0.0.1', 9), 0.2)\n",
    "through": "from . import connects\n",
}
"""Modules that do something when imported, and one that only could."""


@pytest.fixture(scope="module")
def faulty(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("import-effects")
    package = root / "effects"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    for name, source in FAULTS.items():
        (package / f"{name}.py").write_text(source, encoding="utf-8")
    return root


@pytest.mark.parametrize(
    ("module", "events"),
    [
        ("connects", ["socket.connect"]),
        ("resolves", ["socket.getaddrinfo"]),
        ("starts", ["subprocess.Popen"]),
        ("writes", ["open to write"]),
        ("appends", ["open to write"]),
        ("stores", ["sqlite3.connect"]),
        ("removes", ["os.remove"]),
        ("creates", ["open to write"]),
        ("updates", ["open to write"]),
        ("claims", ["open to write"]),
        ("opens_wronly", ["open to write"]),
        ("opens_rdwr", ["open to write"]),
        ("opens_trunc", ["open to write"]),
        ("opens_append", ["open to write"]),
        ("links", ["os.symlink"]),
        ("permits", ["os.chmod"]),
        ("sets", ["os.putenv"]),
        ("through", ["socket.connect"]),
        ("quiet", []),
    ],
)
def test_the_probe_reports_what_a_module_does_when_it_is_imported(
    faulty, module, events
):
    report = probe([f"effects.{module}"], faulty)
    assert [event for event in report["events"] if event in events] == events
    if not events:
        assert report["events"] == []
        assert {"socket", "subprocess", "tempfile"} <= set(report["loaded"])
    if module == "stores":
        assert "sqlite3" in report["loaded"]


@pytest.mark.parametrize(
    ("module", "found"),
    [
        ("classic", "app.services.fetcher"),
        ("offered", "app.services.parser"),
        ("settings", "app.config"),
        ("mapping", "app.utils.xsd_mapping"),
        ("client", "httpx"),
        ("serves", "asyncio"),
        ("quiet", None),
    ],
)
def test_the_probe_reports_a_classic_module_or_a_client_that_was_loaded(
    faulty, module, found
):
    # The filters that pass the real tree are run on modules that must not pass.
    reported = not_for_studio(probe([f"effects.{module}"], faulty)["loaded"])
    if found is None:
        assert reported == []
    else:
        assert found in reported
    if module == "serves":
        # What a function would import later was not loaded.
        assert "app.services.fetcher" not in reported


RAISES = {
    "socket.connect": "connects", "socket.getaddrinfo": "resolves",
    "socket.bind": "binds", "socket.gethostbyname": "names",
    "socket.sendto": "sends", "socket.sendmsg": "sends",
    "urllib.Request": "asks", "subprocess.Popen": "starts",
    "os.system": "shells", "os.fork": "forks", "os.posix_spawn": "spawns",
    "sqlite3.connect": "stores", "os.remove": "removes", "os.symlink": "links",
    "os.chmod": "permits", "os.putenv": "sets", "os.rename": "changes",
    "os.mkdir": "changes", "os.rmdir": "changes", "os.link": "changes",
    "os.truncate": "changes", "os.utime": "changes", "os.chown": "changes",
    "os.unsetenv": "changes", "shutil.copyfile": "copies", "shutil.move": "copies",
    "shutil.rmtree": "copies", "tempfile.mkstemp": "copies",
    "tempfile.mkdtemp": "copies", "os.exec": "announces", "os.spawn": "announces",
    "webbrowser.open": "announces",
}  # fmt: skip
"""Each watched event with the module above that raises it when it is imported."""


def test_every_watched_event_is_reported_for_the_module_that_raises_it(faulty):
    # No event is watched without a module that shows it is reported, under
    # the name the interpreter gives it.
    assert set(RAISES) == set(WATCHED)
    modules = sorted({*RAISES.values(), "quiet"})
    report = probe([f"effects.{module}" for module in modules], faulty)
    for event, module in RAISES.items():
        assert event in report["by"][f"effects.{module}"], event
    assert set(WATCHED) <= set(report["events"])
    # Each module answers for itself: one that does nothing has no events.
    assert report["by"]["effects.quiet"] == []


LOADED = (
    "anyio", "asyncio", "fastapi", "http.client", "httpx", "multiprocessing",
    "sqlite3", "ssl", "starlette", "urllib.request", "uvicorn",
)  # fmt: skip
"""What the module ``loads`` above imports: the listed modules installed here."""
NOT_LOADED = (
    "aiohttp", "anthropic", "celery", "openai", "redis", "requests", "urllib3",
    "websockets",
)  # fmt: skip
"""The other listed modules, which the tests do not need installed."""


def test_every_module_studio_must_not_load_is_reported_when_it_is_loaded(faulty):
    assert set(LOADED) | set(NOT_LOADED) == MUST_NOT_LOAD
    reported = not_for_studio(probe(["effects.loads"], faulty)["loaded"])
    assert [name for name in LOADED if name not in reported] == []
    # Under the name each is loaded by, with nothing else taken for one of them.
    assert not_for_studio([*NOT_LOADED, "json", "http", "urllib.parse"]) == sorted(
        NOT_LOADED
    )


def test_the_application_still_loads_the_three_services_when_it_starts():
    # They are loaded on first use, and the application uses them at once:
    # the first request does not pay for them.
    loaded = probe(["app.main"])["loaded"]
    assert {
        "app.services.fetcher",
        "app.services.parser",
        "app.services.hydrator",
    } <= set(loaded)
