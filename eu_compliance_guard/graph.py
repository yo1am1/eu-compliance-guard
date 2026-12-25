"""Project graph (2.0 bolt 012): files, classes and functions of a Python project, with the
imports and calls between them and the concepts each touches.

Built only by parsing (the standard library `ast`): no project code is imported or run. Files are
read like `ground` reads them (no symlinks, bounded, dependency folders skipped). The same files
always give a byte-identical graph. Static parsing misses dynamic calls, so every path through the
graph is a possible path, and an empty graph never shows compliance.
"""
from __future__ import annotations

import ast
import builtins
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
import functools
import hashlib
import json
from pathlib import Path
import warnings

from . import grounding, models as m

MAX_AMBIGUOUS = 5
DATA = ("personal_data", "special_category", "children")
SINKS = ("ai", "tracking", "third_party", "marketing")
MAX_FLOW_DEPTH = 6
# A call the parser cannot resolve links every function of that name; a route through more than
# one such guess is mostly noise on real projects, so it is not followed.
MAX_AMBIGUOUS_HOPS = 1
MAX_FLOWS = 200


# Methods of Python's own strings, lists, dicts and sets. `row.get(…)` or `names.join(…)` almost always
# reaches one of them, so it is never linked to project code by name alone (as in Rust, STD_METHODS).
BUILTIN_METHODS = frozenset(name for kind in (str, bytes, list, dict, set) for name in dir(kind) if name[0] != "_")
BUILTINS = frozenset(dir(builtins))


def node_id(path: str, name: str = "") -> str:
    return "node-" + hashlib.sha256(f"{path}::{name}".encode("utf-8")).hexdigest()[:24]


def _module(path: str) -> str:
    parts = path[:-3].split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


# Modules whose name alone does not show a request (`requests` is also a list of them), but whose import does.
HTTP_MODULES = ("requests", "urllib3", "pycurl", "http.client", "urllib.request")


def _line_concepts(text: str) -> list[list[str]]:
    """What each line touches, by pr-check's rule, so each definition only joins its own lines."""
    return [grounding.concepts_in(line) for line in grounding._lines(text)]


def _concepts(lines: list[list[str]], modules: Iterable[str] = ()) -> list[str]:
    """The concepts of a run of lines, and of the outside packages or crates used in it (by name:
    `openai`, `async_openai`). Two weak terms count only on one line: `model` and `complete` at both
    ends of a class are not AI."""
    found = set().union(*lines, *(grounding.concepts_in(name.partition(".")[0]) for name in modules))
    if any(f"{name}.".startswith(f"{module}.") for name in modules for module in HTTP_MODULES):
        found.add("third_party")
    return [key for key in grounding.CONCEPTS if key in found]


# Kinds of data, recognised from identifiers and short string keys only (never comments or
# docstrings), as whole word sequences within one identifier: `birth_date`, `emailAddress`,
# `row["phone"]`. Generic words such as `user`, `name`, `account`, `child` or `age` are not
# enough on their own: in code they mostly mean something technical (child spans, JWT `kid`,
# `max_age`), which real repositories showed. "health" alone is mostly a check or a release-health
# metric, so it counts only with a data word ("health_data", "health_record").
DATA_PHRASES = {
    "personal_data": (("email",), ("e", "mail"), ("phone",), ("mobile", "number"), ("first", "name"), ("last", "name"),
                      ("full", "name"), ("given", "name"), ("family", "name"), ("surname",), ("street",),
                      ("postal", "code"), ("zip", "code"), ("postcode",), ("home", "address"), ("postal", "address"),
                      ("billing", "address"), ("shipping", "address"), ("ip", "address"), ("date", "of", "birth"),
                      ("birth", "date"), ("birthdate",), ("birthday",), ("dob",), ("gender",), ("geolocation",),
                      ("latitude",), ("longitude",), ("passport",), ("ssn",), ("national", "id"), ("iban",),
                      ("credit", "card"), ("card", "number"), ("social", "security")),
    "special_category": (("health", "data"), ("health", "record"), ("health", "records"), ("health", "condition"),
                         ("health", "conditions"), ("health", "information"), ("health", "status", "of"),
                         ("medical",), ("diagnosis",), ("biometric",), ("biometrics",), ("pregnancy",),
                         ("religion",), ("religious",), ("ethnicity",), ("ethnic",), ("sexual",), ("disability",),
                         ("bmi",), ("heart", "rate"), ("blood", "pressure"), ("weight", "kg"), ("weight", "lbs"),
                         ("body", "weight"), ("allergy",), ("allergies",), ("medication",)),
    "children": (("parental",), ("guardian",), ("coppa",), ("is", "minor"), ("minor", "user"), ("under", "13"),
                 ("under", "16"), ("age", "verification"), ("age", "gate"), ("age", "check"), ("child", "account"),
                 ("child", "profile"), ("child", "user"), ("kids", "mode")),
}
# The same phrases by their first word, so an identifier is compared only with those it can hold.
_PHRASES: dict[str, list[tuple[tuple[str, ...], str]]] = {}
for _kind, _phrases in DATA_PHRASES.items():
    for _phrase in _phrases:
        _PHRASES.setdefault(_phrase[0], []).append((_phrase, _kind))
MAX_KEY = 40  # a string constant this short without spaces reads as a key, not prose


@functools.lru_cache(maxsize=65536)
def _identifier_data(identifier: str) -> frozenset[str]:
    """The kinds of data one identifier names; cached, since identifiers repeat across a project."""
    words = [word.lower() for word in grounding._words(identifier)]
    return frozenset(kind for at, word in enumerate(words) for phrase, kind in _PHRASES.get(word, ())
                     if tuple(words[at:at + len(phrase)]) == phrase)


def _data(identifiers: set[str]) -> list[str]:
    kinds = set()
    for identifier in identifiers:
        kinds |= _identifier_data(identifier)
    return [kind for kind in DATA if kind in kinds]


def _called(call: ast.Call) -> tuple[str | None, str] | None:
    """(qualifier, name): `f()` -> (None, "f"); `module.f()` -> ("module", "f"); `a.b.f()` -> ("a.b", "f");
    `super().f()` -> ("super()", "f"); `x().f()` -> ("", "f"). Only a bare name is looked up as this
    file's own function."""
    if isinstance(call.func, ast.Name):
        return None, call.func.id
    if isinstance(call.func, ast.Attribute):
        owner = call.func.value
        if isinstance(owner, ast.Call) and isinstance(owner.func, ast.Name) and owner.func.id == "super":
            return "super()", call.func.attr
        return (_dotted(call.func.value) or ""), call.func.attr
    return None


def _dotted(node) -> str | None:
    """'a.b' for the expression `a.b`; None for anything but names joined by dots."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else None


class _FileVisitor(ast.NodeVisitor):
    """Definitions, calls and imports of one file; qualified names follow nesting."""

    def __init__(self, path: str, text: str):
        self.path = path
        # Split once, at the line ends the parser counts (\n, \r\n, \r): a form feed stays inside its line.
        self.lines = _line_concepts(text.replace("\r\n", "\n").replace("\r", "\n"))
        self.scope = [(node_id(path), "")]
        # Names, attributes, parameters, keyword names and short string keys, per open definition:
        # gathered in the one walk of the file, so nested definitions are not walked again.
        self.identifiers: list[set[str]] = [set()]
        self.classes: dict[str, list[str]] = {}  # qualname -> the dotted names of its base classes
        self.definitions: list[tuple] = []  # id, kind, qualname, line, end line, concepts, data, parent
        self.calls: list[tuple[str, str, str | None, str, int]] = []  # caller id and qualname, qualifier, name, line
        self.imports: list[tuple[str, int, int]] = []  # module, level, line
        self.symbols: list[tuple[str, str, str, int]] = []  # local name, module, imported name, level
        self.aliases: list[tuple[str, str, int]] = []  # local name, module, level

    def _define(self, node, kind: str) -> None:
        parent, prefix = self.scope[-1]
        qualname = f"{prefix}.{node.name}" if prefix else node.name
        identity = node_id(self.path, qualname)
        slot = len(self.definitions)  # definitions stay in source order, outer before inner
        self.definitions.append(())
        self.scope.append((identity, qualname))
        self.identifiers.append({node.name})
        self.generic_visit(node)
        self.scope.pop()
        found = self.identifiers.pop()
        self.identifiers[-1] |= found  # a definition's identifiers include those of the ones inside it
        used = {module for local, module, level in self.aliases if not level and local in found}
        self.definitions[slot] = (identity, kind, qualname, node.lineno, node.end_lineno or node.lineno,
                                  _concepts(self.lines[node.lineno - 1:node.end_lineno or node.lineno], used), _data(found), parent)

    def visit_ClassDef(self, node):
        prefix = self.scope[-1][1]
        self.classes[f"{prefix}.{node.name}" if prefix else node.name] = [base for item in node.bases if (base := _dotted(item))]
        self._define(node, "class")

    def visit_FunctionDef(self, node):
        self._define(node, "function")

    def visit_AsyncFunctionDef(self, node):
        self._define(node, "function")

    def visit_Name(self, node):
        self.identifiers[-1].add(node.id)

    def visit_Attribute(self, node):
        self.identifiers[-1].add(node.attr)
        self.generic_visit(node)

    def visit_arg(self, node):
        self.identifiers[-1].add(node.arg)
        self.generic_visit(node)

    def visit_keyword(self, node):
        if node.arg:
            self.identifiers[-1].add(node.arg)
        self.generic_visit(node)

    def visit_Constant(self, node):
        value = node.value
        if isinstance(value, str) and value and len(value) <= MAX_KEY and not any(char.isspace() for char in value):
            self.identifiers[-1].add(value)

    def visit_Call(self, node):
        called = _called(node)
        if called is not None:
            self.calls.append((*self.scope[-1], *called, node.lineno))
        self.generic_visit(node)

    def visit_Import(self, node):
        for alias in node.names:
            self.imports.append((alias.name, 0, node.lineno))
            # `import a.b as c` binds the module a.b; `import a.b` binds only its top package a.
            module = alias.name if alias.asname else alias.name.split(".")[0]
            self.aliases.append((alias.asname or module, module, 0))

    def visit_ImportFrom(self, node):
        base = node.module or ""
        self.imports.append((base, node.level, node.lineno))
        for alias in node.names:
            local = alias.asname or alias.name
            # `from package import name` names a submodule or a symbol; both readings are kept.
            submodule = f"{base}.{alias.name}" if base else alias.name
            self.imports.append((submodule, node.level, node.lineno))
            self.aliases.append((local, submodule, node.level))
            self.symbols.append((local, base, alias.name, node.level))


def _guess(candidates: list[str]) -> tuple[list[str], bool]:
    """(targets, guessed) for a call known by name only, in Python and Rust alike: a name the project
    defines once is that definition; otherwise the first MAX_AMBIGUOUS candidates are guesses.
    A name defined twice in one place (cfg, if/else) is one node."""
    targets = sorted(set(candidates))
    return (targets, False) if len(targets) == 1 else (targets[:MAX_AMBIGUOUS], True)


def _absolute(path: str, module: str, level: int) -> str:
    """The dotted module an import in the file at path names, with its leading dots resolved."""
    if level:
        package = _module(path).split(".")
        package = package[:len(package) - level + (1 if path.endswith("__init__.py") else 0)]
        module = ".".join([*package, module] if module else package)
    return module


@dataclass
class _Scope:
    """What the names of one Python file mean."""
    definitions: dict[str, str]  # qualname -> node id
    classes: dict[str, list[str]]  # qualname -> base classes, as written
    symbols: dict[str, tuple[str, str]] = field(default_factory=dict)  # local name -> (module, name there)
    modules: dict[str, str] = field(default_factory=dict)  # local name -> the module it is bound to
    external: set[str] = field(default_factory=set)  # names imported from outside the project


MAX_REEXPORTS = 8  # imports followed from file to file (`from .user import User` in an __init__.py)


class _Names:
    """Python's own lookup order over the project's files, without a guess."""

    def __init__(self, modules: dict[str, str], scopes: dict[str, _Scope]):
        self.modules, self.scopes = modules, scopes

    def symbol(self, path: str, name: str) -> tuple[str, str] | None:
        """(file, top-level name) that a bare name means in the file at path."""
        for _ in range(MAX_REEXPORTS):
            scope = self.scopes.get(path)
            if scope is None:
                return None
            if name in scope.definitions:
                return path, name
            if name not in scope.symbols:
                return None
            module, name = scope.symbols[name]
            path = self.modules.get(module, "")
        return None

    def module(self, path: str, owner: str) -> str | None:
        """The project file an owner names: an imported module, or a dotted path below one (`app.storage`)."""
        root, _, rest = owner.partition(".")
        bound = self.scopes[path].modules.get(root)
        return self.modules.get(f"{bound}.{rest}" if rest else bound) if bound else None

    def owned(self, path: str, dotted: str) -> tuple[str, str] | None:
        """(file, top-level name) of `Name` or `module.Name`."""
        owner, _, name = dotted.rpartition(".")
        if not owner:
            return self.symbol(path, name)
        source = self.module(path, owner)
        return self.symbol(source, name) if source else None

    def method(self, path: str, owner: str, name: str, *, inherited: bool = False) -> str | None:
        """The method of a class, or of its nearest project base class (only of a base when inherited)."""
        queue, seen = [(path, owner)], set()
        for path, owner in queue:  # breadth first; bases are appended below
            if (path, owner) in seen:
                continue
            seen.add((path, owner))
            scope = self.scopes[path]
            found = scope.definitions.get(f"{owner}.{name}")
            if found and not (inherited and len(seen) == 1):
                return found
            queue += [base for item in scope.classes.get(owner, []) if (base := self.owned(path, item))]
        return None

    def call(self, path: str, caller: str, qualifier: str | None, name: str) -> tuple[str | None, bool]:
        """(node id, settled): what a call reaches; settled when its names say where it goes, so that
        a call that then reaches nothing in the project (`json.dumps()`) must not be guessed."""
        scope = self.scopes[path]
        if qualifier is None:
            enclosing = caller
            while enclosing:  # a function defined inside the calling one, or beside it in the same function
                if enclosing not in scope.classes and f"{enclosing}.{name}" in scope.definitions:
                    return scope.definitions[f"{enclosing}.{name}"], True
                enclosing = enclosing.rpartition(".")[0]
            found = self.symbol(path, name)
            return (self.scopes[found[0]].definitions[found[1]], True) if found else (
                None, name in scope.external or name in BUILTINS)
        if qualifier in ("self", "cls", "super()"):
            owner = caller
            while owner and owner not in scope.classes:
                owner = owner.rpartition(".")[0]
            found = self.method(path, owner, name, inherited=qualifier == "super()") if owner else None
            return found, bool(found) or qualifier == "super()" or name in BUILTIN_METHODS
        source = self.module(path, qualifier)
        if source:
            found = self.symbol(source, name)
            return (self.scopes[found[0]].definitions[found[1]] if found else None), True
        owner = self.owned(path, qualifier)
        if owner and owner[1] in self.scopes[owner[0]].classes:
            return self.method(*owner, name), True  # `User.create()`
        return None, qualifier.partition(".")[0] in scope.external or (
            name in BUILTIN_METHODS and not self.offers(path, name))

    def offers(self, path: str, name: str) -> bool:
        """Whether a class the file defines, imports or imports an instance beside has this method: then
        `client.get()` may be that method, not a dict's."""
        scope = self.scopes[path]
        if any(f"{owner}.{name}" in scope.definitions for owner in scope.classes):
            return True
        for local, (module, _) in scope.symbols.items():
            found = self.symbol(path, local)
            if found and found[1] in self.scopes[found[0]].classes:
                if self.method(*found, name):
                    return True
            elif not found and (source := self.scopes.get(self.modules.get(module, ""))):
                # Not a class or function there, so it may be an instance: `from crm import client`.
                if any(f"{owner}.{name}" in source.definitions for owner in source.classes):
                    return True
        return False


def _rust_graph(files) -> tuple[dict, set, int, int, list]:
    """Nodes and edges of the project's Rust files (see rust_graph.py), kept apart from Python's
    names so a Python call never links to a Rust function or the other way round."""
    from . import rust_graph as rg
    rust = [(path, raw, text) for path, raw, text in files if path.endswith(".rs")]
    read, skipped = {}, 0
    for path, _, text in rust:
        try:
            read[path] = (rg.read_file(path, text), text)
        except (ValueError, RecursionError, MemoryError, IndexError):
            skipped += 1
    by_module = {rg.module_path(path): path for path in read}
    # `#[cfg(test)] mod fixtures;` makes fixtures.rs, and every module below it, test code.
    tested = {(crate, (*here, name)) for path, (result, _) in read.items()
              for crate, here in [rg.module_path(path)] for name in result["test_modules"]}
    for (crate, module), path in by_module.items():
        if any((crate, module[:size]) in tested for size in range(1, len(module) + 1)):
            read[path][0].update(items=[], calls=[], uses=[], modules=[])
    nodes: dict[str, m.GraphNode] = {}
    edges: set[tuple[str, str, str, str, int]] = set()
    by_name: dict[str, list[str]] = {}
    by_qualname: dict[str, list[str]] = {}
    items_of: dict[str, dict[str, str]] = {}  # path -> qualname -> node id
    symbols: dict[str, dict[str, tuple[str, str]]] = {}  # path -> local name -> (file, qualname there)
    module_aliases: dict[str, dict[str, str]] = {}  # path -> local name -> module file
    external: dict[str, dict[str, str]] = {}  # path -> local name -> external crate

    def module_file(path: str, segments: list[str]) -> tuple[str | None, list[str]]:
        """The file a `use` path's module part names, and the rest of the path inside it."""
        crate, here = rg.module_path(path)
        if not segments:
            return None, []
        head, rest = segments[0], segments[1:]
        if head == "crate":
            base = ()
        elif head == "self":
            base = here
        elif head == "super":
            base, rest = here[:-1], rest
            while rest[:1] == ["super"]:
                base, rest = base[:-1], rest[1:]
        elif (crate, (*here, head)) in by_module:
            base, rest = here, segments
        elif (crate, (head,)) in by_module:
            base, rest = (), segments
        else:
            return None, segments  # an external crate
        module = base
        while rest and (crate, (*module, rest[0])) in by_module:
            module, rest = (*module, rest[0]), rest[1:]
        return by_module.get((crate, module)), rest

    for path, (result, text) in sorted(read.items()):
        lines = _line_concepts(text)  # split at \n only, as the tokenizer counts
        file_id = node_id(path)
        nodes[file_id] = m.GraphNode(id=file_id, kind="file", path=path, name=path, line=1,
                                     end_line=max(1, len(lines)), concepts=_concepts(lines), data=[])
        symbols[path], module_aliases[path], external[path] = {}, {}, {}
        for local, segments, name in result["uses"]:
            target, rest = module_file(path, segments + ([name] if name and name != "*" else []))
            if target is None:
                root = (segments or [name])[0]
                if root not in ("crate", "self", "super") and local != "*":
                    external[path][local] = root
                continue
            if target != path:
                edges.add((file_id, "imports", node_id(target), "extracted", 1))
            if name == "*" or not rest:
                if local != "*":
                    module_aliases[path][local] = target
                continue
            symbols[path][local] = (target, ".".join(rest))
        crate, here = rg.module_path(path)
        for name in result["modules"]:
            child = by_module.get((crate, (*here, name)))
            if child is not None:
                edges.add((file_id, "imports", node_id(child), "extracted", 1))
                module_aliases[path][name] = child
        items_of[path] = {}
        tokens = result["tokens"]
        for item in result["items"]:
            identity = node_id(path, item["qualname"])
            words = rg.item_words(tokens, item)
            crates = {external[path][word] for word in words if word in external[path]}
            nodes[identity] = m.GraphNode(id=identity, kind=item["kind"], path=path, name=item["qualname"],
                                          line=item["line"], end_line=max(item["line"], item["end_line"]),
                                          concepts=_concepts(lines[item["line"] - 1:item["end_line"]], crates),
                                          data=_data(set(words)))
            items_of[path][item["qualname"]] = identity
            by_name.setdefault(item["qualname"].rsplit(".", 1)[-1], []).append(identity)
            by_qualname.setdefault(item["qualname"], []).append(identity)
        for item in result["items"]:
            identity = items_of[path][item["qualname"]]
            owner = item["qualname"].rsplit(".", 1)[0] if "." in item["qualname"] else ""
            edges.add((items_of[path].get(owner, file_id), "defines", identity, "extracted", item["line"]))

    def lookup(path: str, caller: str, qualifier: str | None, name: str) -> tuple[list[str], bool]:
        """(targets, guessed): Rust's lookup order, then a unique project name, else candidates."""
        own = items_of.get(path, {})
        if qualifier is None:
            scope = caller.rsplit(".", 1)[0] if "." in caller else ""
            for candidate in ([f"{scope}.{name}"] if scope else []) + [name]:
                if candidate in own:
                    return [own[candidate]], False
            if name in symbols.get(path, {}):
                target, qualname = symbols[path][name]
                found = items_of.get(target, {}).get(qualname)
                return ([found], False) if found else ([], False)
            if name in external.get(path, {}):
                return [], False
        elif qualifier.split("::")[0] in ("crate", "self", "super"):
            target, rest = module_file(path, [*qualifier.split("::"), name])
            found = items_of.get(target, {}).get(".".join(rest)) if target else None
            return ([found], False) if found else ([], False)
        elif qualifier == ".":
            # A method call: only its name is known, and only a method (Type.name) can answer it.
            return _guess([target for target in by_name.get(name, []) if "." in nodes[target].name])
        else:
            if qualifier in module_aliases.get(path, {}):
                found = items_of.get(module_aliases[path][qualifier], {}).get(name)
                return ([found], False) if found else ([], False)
            if qualifier in external.get(path, {}):
                return [], False  # an external crate's type or function: no guess
            if f"{qualifier}.{name}" in own:
                return [own[f"{qualifier}.{name}"]], False
            if qualifier in symbols.get(path, {}):
                target, qualname = symbols[path][qualifier]
                found = items_of.get(target, {}).get(f"{qualname}.{name}")
                if found:
                    return [found], False
            return _guess(by_qualname.get(f"{qualifier}.{name}", []))
        return _guess(by_name.get(name, []))

    for path, (result, _) in sorted(read.items()):
        for caller, qualifier, name, line in result["calls"]:
            source = items_of[path].get(caller)
            if source is None:
                continue
            targets, guessed = lookup(path, caller, qualifier, name)
            for target in targets:
                if target != source:
                    edges.add((source, "calls", target, "ambiguous" if guessed else "extracted", line))
    return nodes, edges, len(read), skipped, rust


def build_graph(root: Path, exclude: frozenset[str] = frozenset(),
                project: tuple[list[tuple[str, bytes, str]], int] | None = None) -> m.ProjectGraph:
    """The graph of the project below root; `project` is what `read_project` returned, when already read."""
    files, skipped = project or grounding.read_project(Path(root), exclude)
    python = [(path, raw, text) for path, raw, text in files if path.endswith(".py")]
    modules = {_module(path): path for path, _, _ in python}
    # shortcut: only a top-level src/ folder is a source root (src/app/x.py is also `app.x`); a project
    # with other roots keeps name guesses, until a root can be declared.
    for name, path in list(modules.items()):
        if name.startswith("src."):
            modules.setdefault(name[4:], path)
    nodes: dict[str, m.GraphNode] = {}
    edges: set[tuple[str, str, str, str, int]] = set()  # source, kind, target, provenance, line
    by_name: dict[str, list[str]] = {}
    methods: dict[str, list[str]] = {}  # the part of by_name defined in a class
    pending_calls: list[tuple[str, tuple]] = []  # path, the visitor's call
    scopes: dict[str, _Scope] = {}
    # An import whose first part names no file or folder here comes from outside the project.
    here = {part.removesuffix(".py") for path, _, _ in python for part in path.split("/")}
    parsed = 0
    for path, _, text in python:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # "invalid escape sequence" is about the project, not for our stderr
                tree = ast.parse(text, filename=path)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            skipped += 1
            continue
        parsed += 1
        visitor = _FileVisitor(path, text)
        try:
            visitor.visit(tree)
        except RecursionError:
            skipped += 1
            continue
        nodes[node_id(path)] = m.GraphNode(id=node_id(path), kind="file", path=path, name=path, line=1,
                                           end_line=max(1, len(visitor.lines)), concepts=_concepts(visitor.lines), data=[])
        for identity, kind, qualname, line, end, concepts, data, parent in visitor.definitions:
            nodes[identity] = m.GraphNode(id=identity, kind=kind, path=path, name=qualname, line=line, end_line=end,
                                          concepts=concepts, data=data)
            edges.add((parent, "defines", identity, "extracted", line))
            owner, _, name = qualname.rpartition(".")
            by_name.setdefault(name, []).append(identity)
            if owner in visitor.classes:
                methods.setdefault(name, []).append(identity)
        pending_calls += [(path, call) for call in visitor.calls]
        scope = scopes[path] = _Scope({item[2]: item[0] for item in visitor.definitions}, visitor.classes)
        for local, module, level in visitor.aliases:
            scope.modules[local] = _absolute(path, module, level)
            if not level and module.partition(".")[0] not in here:
                scope.external.add(local)
        for local, module, name, level in visitor.symbols:
            scope.symbols.setdefault(local, (_absolute(path, module, level), name))
        for module, level, line in visitor.imports:
            target = modules.get(_absolute(path, module, level))
            if target is not None and target != path:
                edges.add((node_id(path), "imports", node_id(target), "extracted", line))

    names = _Names(modules, scopes)
    for path, (caller, qualname, qualifier, name, line) in pending_calls:
        found, settled = names.call(path, qualname, qualifier, name)
        # On a value whose type is unknown (`row.save()`), only a method can answer, never a function.
        by_value = qualifier is not None and qualifier.partition(".")[0] not in scopes[path].modules
        candidates = [] if settled else (methods if by_value else by_name).get(name, [])
        targets, guessed = ([found], False) if found else _guess(candidates)
        guessed = guessed or not found and name in BUILTIN_METHODS  # it may still be a dict's or a string's
        for target in targets:
            edges.add((caller, "calls", target, "ambiguous" if guessed else "extracted", line))
    rust_nodes, rust_edges, rust_parsed, rust_skipped, rust = _rust_graph(files)
    nodes.update(rust_nodes)
    edges |= rust_edges
    parsed += rust_parsed
    skipped += rust_skipped
    digest = m.content_digest(json.dumps(sorted((path, m.content_digest(raw)) for path, raw, _ in [*python, *rust])).encode("utf-8"))
    ordered = sorted(edges, key=lambda edge: (edge[0], edge[1], edge[2], edge[4], edge[3]))
    unique: dict[tuple, tuple] = {}
    for edge in ordered:
        # One edge per (source, kind, target, line): an extracted reading wins over an ambiguous one.
        unique.setdefault((edge[0], edge[1], edge[2], edge[4]), edge)
    kept_nodes = sorted(nodes)[:m.MAX_GRAPH_NODES]
    known = set(kept_nodes)
    kept = [edge for edge in unique.values() if edge[0] in known and edge[2] in known]
    if len(kept) > m.MAX_GRAPH_EDGES:
        # Over the limit: keep every extracted edge first, then as many ambiguous ones as fit, in order.
        chosen = set(sorted(range(len(kept)), key=lambda at: (kept[at][3] != "extracted", at))[:m.MAX_GRAPH_EDGES])
        kept = [edge for at, edge in enumerate(kept) if at in chosen]
    return m.ProjectGraph(
        schema_version=1, graph_version=1, files=len(python) + len(rust), parsed=parsed, skipped=skipped, digest=digest,
        nodes=[nodes[key] for key in kept_nodes],
        edges=[m.GraphEdge(source=s, kind=k, target=t, provenance=p, line=n) for s, k, t, p, n in kept],
        notice=m.GRAPH_NOTICE, omitted_nodes=len(nodes) - len(kept_nodes), omitted_edges=len(unique) - len(kept))


def flows(graph: m.ProjectGraph, max_depth: int = MAX_FLOW_DEPTH) -> list[dict]:
    """Shortest call paths from a function that handles personal data to one that reaches an AI model,
    tracking, a third party or marketing. A flow through an ambiguous call is labelled ambiguous.
    Flows never start in test code.

    These are possible paths found by static parsing; they show where to look, never a finding.
    """
    nodes = {node.id: node for node in graph.nodes}
    sinks_of = {node.id: [concept for concept in node.concepts if concept in SINKS] for node in graph.nodes}
    calls: dict[str, list[tuple[str, str]]] = {}
    for edge in graph.edges:
        if edge.kind == "calls":
            calls.setdefault(edge.source, []).append((edge.target, edge.provenance))
    for targets in calls.values():
        targets.sort(key=lambda item: (item[1] != "extracted", item))  # extracted calls are followed first
    found = []
    for start in sorted(node.id for node in graph.nodes
                        if node.kind == "function" and node.data and not grounding.is_test_file(node.path)):
        previous: dict[str, tuple[str, str] | None] = {start: None}
        guesses = {start: 0}
        frontier = [start]
        for _ in range(max_depth + 1):
            following = []
            for current in frontier:
                sinks = sinks_of[current]
                if sinks:
                    hops, cursor, provenance = [], current, "extracted"
                    while cursor is not None:
                        hops.append(cursor)
                        step = previous[cursor]
                        if step is not None and step[1] == "ambiguous":
                            provenance = "ambiguous"
                        cursor = step[0] if step else None
                    hops.reverse()
                    found.append({"data": nodes[start].data, "sinks": sinks, "provenance": provenance,
                                  "hops": [{"name": nodes[hop].name, "location": f"{nodes[hop].path}:{nodes[hop].line}",
                                            "end_line": nodes[hop].end_line} for hop in hops]})
                    continue  # the first sink on a route ends it; what it calls is the sink's own detail
                for target, provenance in calls.get(current, []):
                    count = guesses[current] + (provenance == "ambiguous")
                    # A function first reached through a guess is taken again by a route with fewer
                    # guesses: that route may go on where the guessed one had to stop.
                    if count <= MAX_AMBIGUOUS_HOPS and (target not in previous
                                                        or (count < guesses[target] and not sinks_of[target])):
                        previous[target] = (current, provenance)
                        guesses[target] = count
                        following.append(target)
            frontier = following
    # Extracted routes first, then the shortest: the cap keeps the most reliable flows.
    found.sort(key=lambda flow: (flow["provenance"] != "extracted", len(flow["hops"]),
                                 flow["hops"][0]["location"], flow["hops"][-1]["location"]))
    return found[:MAX_FLOWS]


def covers(flow: dict, refs: set[str]) -> bool:
    """A flow is accounted for when a pinned `path:line` lies inside any of its functions."""
    for hop in flow["hops"]:
        path, _, start = hop["location"].rpartition(":")
        for ref in refs:
            ref_path, _, number = ref.rpartition(":")
            if ref_path == path and number.isdigit() and int(start) <= int(number) <= hop["end_line"]:
                return True
    return False


def facts_by_evidence(declared: m.RevalidationInput) -> dict[str, set[str]]:
    """Evidence id -> ids of the facts that cite it."""
    found: dict[str, set[str]] = {}
    for fact in m.scope_facts(declared.scope):
        for evidence in fact.evidence_ids:
            found.setdefault(evidence, set()).add(fact.id)
    return found


def facts_on(flow: dict, declared: m.RevalidationInput, by_evidence: dict[str, set[str]]) -> list[str]:
    """Ids of the facts whose pinned evidence lies inside one of the flow's functions."""
    return sorted({fact for item in declared.evidence if covers(flow, set(item.evidence.source_refs))
                   for fact in by_evidence.get(item.evidence.id, ())})


def describe_flow(flow: dict) -> str:
    """'special_category → ai: app/coach.py:5 plan_meals → app/llm.py:1 ask_model (extracted)'."""
    route = " → ".join(f"{hop['location']} {hop['name']}" for hop in flow["hops"])
    return f"{', '.join(flow['data'])} → {', '.join(flow['sinks'])}: {route} ({flow['provenance']})"


def to_json(graph: m.ProjectGraph) -> bytes:
    return (json.dumps(graph.model_dump(mode="json"), indent=2, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")


def format_graph(graph: m.ProjectGraph, top: int = 10) -> str:
    kinds = Counter(node.kind for node in graph.nodes)
    calls = [edge for edge in graph.edges if edge.kind == "calls"]
    ambiguous = sum(edge.provenance == "ambiguous" for edge in calls)
    omitted = (f" · the project is larger than the graph's limits: {graph.omitted_nodes} definitions and "
               f"{graph.omitted_edges} links left out, ambiguous calls first" if graph.omitted_nodes or graph.omitted_edges else "")
    skipped = f"{graph.skipped} skipped" + (": unreadable, unparsable or over the reading limits" if graph.skipped else "")
    lines = [f"{graph.parsed} of {graph.files} Python and Rust files parsed ({skipped}) · digest {graph.digest[:19]}…" + omitted,
             f"{kinds['class']} classes · {kinds['function']} functions · {len(calls)} calls ({ambiguous} ambiguous) · "
             f"{sum(edge.kind == 'imports' for edge in graph.edges)} imports"]
    tagged = Counter(concept for node in graph.nodes if node.kind != "file" for concept in node.concepts)
    if tagged:
        lines.append("concepts in functions and classes: " + ", ".join(f"{name} {count}" for name, count in sorted(tagged.items())))
    sensitive = [node for node in graph.nodes if node.kind == "function" and node.concepts]
    for node in sorted(sensitive, key=lambda item: (grounding.is_test_file(item.path), -len(item.concepts), item.path, item.line))[:top]:
        lines.append(f"  {node.path}:{node.line}  {node.name}  [{', '.join(node.concepts)}]")
    lines.append(graph.notice)
    return "\n".join(lines)
