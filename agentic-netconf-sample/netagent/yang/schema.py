"""Compile a parsed YANG module into a schema tree.

Only the YANG 1.1 subset used by ``models/sample-net.yang`` is supported:
``container``, ``list`` (single key), ``leaf``, top-level ``typedef``,
built-in types ``string``/``boolean``/``enumeration``/``leafref``/integers,
restrictions ``range``/``length``/``pattern``, and the substatements
``key``, ``default``, ``mandatory``, ``config``, ``must`` and ``units``.

Any other statement raises :class:`UnsupportedYangError`, so a change to the
model can never be silently ignored by the prototype.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple, Union

from .must import lookup_must
from .parser import Statement, parse_yang

Value = Union[int, bool, str]


class UnsupportedYangError(ValueError):
    """Raised for YANG constructs outside the supported subset."""


_INT_BOUNDS = {
    "int8": (-(2**7), 2**7 - 1),
    "int16": (-(2**15), 2**15 - 1),
    "int32": (-(2**31), 2**31 - 1),
    "int64": (-(2**63), 2**63 - 1),
    "uint8": (0, 2**8 - 1),
    "uint16": (0, 2**16 - 1),
    "uint32": (0, 2**32 - 1),
    "uint64": (0, 2**64 - 1),
}
_BUILTINS = set(_INT_BOUNDS) | {"string", "boolean", "enumeration", "leafref"}
_INT_RE = re.compile(r"[+-]?[0-9]+")

# Whitelists of substatements per statement (anything else is rejected).
_META = {"description", "reference"}
_ALLOWED = {
    "module": _META | {"yang-version", "namespace", "prefix", "organization",
                       "contact", "revision", "typedef", "container", "list", "leaf"},
    "revision": _META,
    "typedef": _META | {"type", "units"},
    "container": _META | {"config", "must", "container", "list", "leaf"},
    "list": _META | {"key", "config", "must", "container", "list", "leaf"},
    "leaf": _META | {"type", "default", "mandatory", "units", "config", "must"},
    "must": _META | {"error-message", "error-app-tag"},
    "type": {"range", "length", "pattern", "enum", "path"},
    "enum": _META,
    "pattern": _META | {"error-message", "error-app-tag"},
    "range": _META | {"error-message", "error-app-tag"},
    "length": _META | {"error-message", "error-app-tag"},
}


def _check_substmts(stmt: Statement) -> None:
    allowed = _ALLOWED.get(stmt.keyword)
    if allowed is None:
        raise UnsupportedYangError(
            f"line {stmt.line}: statement '{stmt.keyword}' is not supported")
    for sub in stmt.substmts:
        if sub.keyword not in allowed:
            raise UnsupportedYangError(
                f"line {sub.line}: '{sub.keyword}' inside '{stmt.keyword}' "
                f"is not supported by this prototype")


def _parse_intervals(expr: str, lo_bound: int, hi_bound: int, line: int) -> List[Tuple[int, int]]:
    """Parse a YANG range/length expression such as ``1..10 | 20 | min..max``."""
    def num(tok: str) -> int:
        tok = tok.strip()
        if tok == "min":
            return lo_bound
        if tok == "max":
            return hi_bound
        if not _INT_RE.fullmatch(tok):
            raise UnsupportedYangError(f"line {line}: bad range/length value {tok!r}")
        return int(tok)

    intervals = []
    for part in expr.split("|"):
        if ".." in part:
            a, b = part.split("..", 1)
            lo, hi = num(a), num(b)
        else:
            lo = hi = num(part)
        if lo > hi or lo < lo_bound or hi > hi_bound:
            raise UnsupportedYangError(f"line {line}: invalid interval {part.strip()!r}")
        intervals.append((lo, hi))
    return intervals


def _fmt_intervals(intervals: List[Tuple[int, int]]) -> str:
    return " | ".join(str(a) if a == b else f"{a}..{b}" for a, b in intervals)


@dataclass
class YangType:
    name: str                      # typedef name or built-in name
    base: str                      # built-in base type
    ranges: Optional[List[Tuple[int, int]]] = None
    lengths: Optional[List[Tuple[int, int]]] = None
    patterns: List[Tuple[str, "re.Pattern[str]"]] = field(default_factory=list)
    enums: List[str] = field(default_factory=list)
    path: Optional[str] = None     # leafref path (as written)
    target: Optional["SchemaNode"] = None  # resolved leafref target

    def parse(self, text: Optional[str]) -> Value:
        """Convert the lexical *text* to a value, or raise ValueError."""
        if text is None:
            text = ""
        if self.base == "leafref":
            assert self.target is not None and self.target.type is not None
            return self.target.type.parse(text)
        if self.base in _INT_BOUNDS:
            t = text.strip()
            if not _INT_RE.fullmatch(t):
                raise ValueError(f"{text!r} is not a valid {self.base}")
            v = int(t)
            lo, hi = _INT_BOUNDS[self.base]
            if not lo <= v <= hi:
                raise ValueError(f"{v} is out of the {self.base} range {lo}..{hi}")
            if self.ranges and not any(a <= v <= b for a, b in self.ranges):
                raise ValueError(f"{v} is outside the allowed range {_fmt_intervals(self.ranges)}")
            return v
        if self.base == "boolean":
            t = text.strip()
            if t not in ("true", "false"):
                raise ValueError(f"{text!r} is not a valid boolean (use true/false)")
            return t == "true"
        if self.base == "enumeration":
            t = text.strip()
            if t not in self.enums:
                raise ValueError(f"{text!r} is not one of {', '.join(self.enums)}")
            return t
        if self.base == "string":
            if self.lengths and not any(a <= len(text) <= b for a, b in self.lengths):
                raise ValueError(
                    f"length {len(text)} is outside the allowed length {_fmt_intervals(self.lengths)}")
            for raw, rx in self.patterns:
                if not rx.fullmatch(text):
                    raise ValueError(f"{text!r} does not match pattern '{raw}'")
            return text
        raise AssertionError(f"unhandled base type {self.base}")

    @staticmethod
    def to_text(value: Value) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    def describe(self) -> str:
        """Human-readable description including restrictions (for prompts)."""
        if self.base == "leafref":
            return f"leafref -> {self.path}"
        bits = [self.name if self.name == self.base else f"{self.name} ({self.base})"]
        if self.ranges:
            bits.append(f"range {_fmt_intervals(self.ranges)}")
        if self.lengths:
            bits.append(f"length {_fmt_intervals(self.lengths)}")
        if self.enums:
            bits.append("enum {" + ", ".join(self.enums) + "}")
        if self.patterns and self.name == self.base:
            bits.append("pattern " + " & ".join(f"'{p}'" for p, _ in self.patterns))
        return ", ".join(bits)


@dataclass
class Must:
    expression: str
    error_message: Optional[str]
    check: Callable[[dict], bool]


@dataclass(eq=False)
class SchemaNode:
    kind: str                      # 'container' | 'list' | 'leaf'
    name: str
    ns: str
    parent: Optional["SchemaNode"]
    config: bool = True
    description: str = ""
    children: Dict[str, "SchemaNode"] = field(default_factory=dict)
    key: Optional[str] = None      # list only
    type: Optional[YangType] = None  # leaf only
    default: Optional[Value] = None
    mandatory: bool = False
    units: Optional[str] = None
    musts: List[Must] = field(default_factory=list)

    @property
    def schema_path(self) -> str:
        parts = []
        node: Optional[SchemaNode] = self
        while node is not None:
            parts.append(node.name)
            node = node.parent
        return "/" + "/".join(reversed(parts))

    @property
    def is_key(self) -> bool:
        return (self.kind == "leaf" and self.parent is not None
                and self.parent.kind == "list" and self.parent.key == self.name)


@dataclass
class Schema:
    module: str
    namespace: str
    prefix: str
    revision: Optional[str]
    roots: Dict[str, SchemaNode]
    source: str

    def find(self, schema_path: str) -> SchemaNode:
        """Find a node by an unprefixed absolute schema path."""
        parts = [p for p in schema_path.split("/") if p]
        if not parts or parts[0] not in self.roots:
            raise KeyError(schema_path)
        node = self.roots[parts[0]]
        for p in parts[1:]:
            node = node.children[p]
        return node

    def tree_text(self) -> str:
        """Render the schema in the style of ``pyang -f tree`` (RFC 8340)."""
        lines = [f"module: {self.module}"]

        def label(n: SchemaNode) -> str:
            if n.kind == "list":
                return f"{n.name}*"
            if n.kind == "leaf" and not n.is_key and not n.mandatory:
                return f"{n.name}?"
            return n.name

        def type_label(n: SchemaNode) -> str:
            assert n.type is not None
            if n.type.base == "leafref":
                return "-> " + "/".join(p.split(":")[-1] for p in n.type.path.split("/"))
            return n.type.name

        def walk(nodes: List[SchemaNode], prefix: str) -> None:
            # pyang reserves one column for the optional-marker '?'.
            width = max([len(n.name) + 1 for n in nodes if n.kind == "leaf"] or [0])
            for i, n in enumerate(nodes):
                flags = "rw" if n.config else "ro"
                text = f"{prefix}+--{flags} {label(n)}"
                if n.kind == "leaf":
                    text = f"{prefix}+--{flags} {label(n).ljust(width + 3)}{type_label(n)}"
                elif n.kind == "list":
                    text += f" [{n.key}]"
                lines.append(text)
                if n.children:
                    last = i == len(nodes) - 1
                    walk(list(n.children.values()), prefix + ("   " if last else "|  "))

        walk(list(self.roots.values()), "  ")
        return "\n".join(lines) + "\n"


class _Compiler:
    def __init__(self, module: Statement, source: str):
        if module.keyword != "module":
            raise UnsupportedYangError("only 'module' is supported (no submodules)")
        _check_substmts(module)
        self.module = module
        self.source = source
        self.namespace = module.arg_of("namespace")
        self.prefix = module.arg_of("prefix")
        if not self.namespace or not self.prefix:
            raise UnsupportedYangError("module must define namespace and prefix")
        if module.arg_of("yang-version") not in ("1.1", None):
            raise UnsupportedYangError("only YANG 1.1 modules are supported")
        self.typedefs: Dict[str, Statement] = {}
        for td in module.find_all("typedef"):
            _check_substmts(td)
            self.typedefs[td.arg] = td
        self.leafrefs: List[SchemaNode] = []

    def compile(self) -> Schema:
        roots: Dict[str, SchemaNode] = {}
        for stmt in self.module.substmts:
            if stmt.keyword in ("container", "list", "leaf"):
                node = self.data_node(stmt, None, True)
                roots[node.name] = node
        revisions = self.module.find_all("revision")
        schema = Schema(
            module=self.module.arg,
            namespace=self.namespace,
            prefix=self.prefix,
            revision=revisions[0].arg if revisions else None,
            roots=roots,
            source=self.source,
        )
        for leaf in self.leafrefs:
            self.resolve_leafref(schema, leaf)
        # Defaults are parsed after leafrefs are resolved.
        self._parse_defaults(list(roots.values()))
        return schema

    def _parse_defaults(self, nodes: List[SchemaNode]) -> None:
        for n in nodes:
            if n.kind == "leaf" and n.default is not None:
                try:
                    n.default = n.type.parse(n.default)
                except ValueError as exc:
                    raise UnsupportedYangError(f"{n.schema_path}: invalid default: {exc}") from None
            self._parse_defaults(list(n.children.values()))

    def data_node(self, stmt: Statement, parent: Optional[SchemaNode], parent_config: bool) -> SchemaNode:
        _check_substmts(stmt)
        config_arg = stmt.arg_of("config")
        if config_arg not in (None, "true", "false"):
            raise UnsupportedYangError(f"line {stmt.line}: bad config value")
        config = parent_config and config_arg != "false"
        if parent_config is False and config_arg == "true":
            raise UnsupportedYangError(f"line {stmt.line}: config true under config false")
        node = SchemaNode(
            kind=stmt.keyword,
            name=stmt.arg,
            ns=self.namespace,
            parent=parent,
            config=config,
            description=" ".join((stmt.arg_of("description") or "").split()),
        )
        for m in stmt.find_all("must"):
            _check_substmts(m)
            node.musts.append(Must(
                expression=" ".join(m.arg.split()),
                error_message=m.arg_of("error-message"),
                check=lookup_must(m.arg),
            ))
        if stmt.keyword == "leaf":
            if node.musts:
                raise UnsupportedYangError(f"line {stmt.line}: 'must' on leaves is not supported")
            tstmt = stmt.find("type")
            if tstmt is None:
                raise UnsupportedYangError(f"line {stmt.line}: leaf without type")
            node.type = self.make_type(tstmt)
            node.units = stmt.arg_of("units")
            node.mandatory = stmt.arg_of("mandatory") == "true"
            node.default = stmt.arg_of("default")  # parsed later
            if node.mandatory and node.default is not None:
                raise UnsupportedYangError(f"line {stmt.line}: mandatory leaf with default")
            if node.type.base == "leafref":
                self.leafrefs.append(node)
            return node
        for sub in stmt.substmts:
            if sub.keyword in ("container", "list", "leaf"):
                child = self.data_node(sub, node, config)
                if child.name in node.children:
                    raise UnsupportedYangError(f"line {sub.line}: duplicate node {child.name}")
                node.children[child.name] = child
        if stmt.keyword == "list":
            key = stmt.arg_of("key")
            if node.config and not key:
                raise UnsupportedYangError(f"line {stmt.line}: config list without key")
            if key is None or len(key.split()) != 1:
                raise UnsupportedYangError(f"line {stmt.line}: only single-key lists are supported")
            node.key = key.strip()
            keynode = node.children.get(node.key)
            if keynode is None or keynode.kind != "leaf":
                raise UnsupportedYangError(f"line {stmt.line}: key leaf '{node.key}' not found")
            if keynode.default is not None:
                raise UnsupportedYangError(f"line {stmt.line}: key leaf must not have a default")
            # Move the key leaf to the front (it is always encoded first).
            node.children = {node.key: keynode,
                             **{k: v for k, v in node.children.items() if k != node.key}}
        return node

    def make_type(self, tstmt: Statement) -> YangType:
        _check_substmts(tstmt)
        name = tstmt.arg
        if ":" in name:
            pfx, local = name.split(":", 1)
            if pfx != self.prefix:
                raise UnsupportedYangError(f"line {tstmt.line}: imported types are not supported")
            name = local
        if name in _BUILTINS:
            t = YangType(name=name, base=name)
        elif name in self.typedefs:
            base = self.make_type(self.typedefs[name].find("type"))
            t = YangType(name=name, base=base.base, ranges=base.ranges, lengths=base.lengths,
                         patterns=list(base.patterns), enums=list(base.enums), path=base.path)
        else:
            raise UnsupportedYangError(f"line {tstmt.line}: unknown type '{tstmt.arg}'")

        rng = tstmt.find("range")
        if rng is not None:
            if t.base not in _INT_BOUNDS:
                raise UnsupportedYangError(f"line {rng.line}: range on non-integer type")
            lo, hi = _INT_BOUNDS[t.base]
            t.ranges = _parse_intervals(rng.arg, lo, hi, rng.line)
        ln = tstmt.find("length")
        if ln is not None:
            if t.base != "string":
                raise UnsupportedYangError(f"line {ln.line}: length on non-string type")
            t.lengths = _parse_intervals(ln.arg, 0, 2**64 - 1, ln.line)
        for p in tstmt.find_all("pattern"):
            if t.base != "string":
                raise UnsupportedYangError(f"line {p.line}: pattern on non-string type")
            if "\\p{" in p.arg or "-[" in p.arg:
                raise UnsupportedYangError(f"line {p.line}: XSD-only regex features are not supported")
            t.patterns.append((p.arg, re.compile(p.arg)))
        enums = tstmt.find_all("enum")
        if enums:
            if t.base != "enumeration":
                raise UnsupportedYangError(f"line {tstmt.line}: enum on non-enumeration type")
            t.enums = [e.arg for e in enums]
        elif t.base == "enumeration" and not t.enums:
            raise UnsupportedYangError(f"line {tstmt.line}: enumeration without enums")
        path = tstmt.find("path")
        if path is not None:
            if t.base != "leafref":
                raise UnsupportedYangError(f"line {path.line}: path on non-leafref type")
            t.path = path.arg
        elif t.base == "leafref" and not t.path:
            raise UnsupportedYangError(f"line {tstmt.line}: leafref without path")
        return t

    def resolve_leafref(self, schema: Schema, leaf: SchemaNode) -> None:
        path = leaf.type.path
        if not path.startswith("/"):
            raise UnsupportedYangError(f"{leaf.schema_path}: only absolute leafref paths are supported")
        parts = []
        for step in path.strip("/").split("/"):
            if ":" in step:
                pfx, step = step.split(":", 1)
                if pfx != self.prefix:
                    raise UnsupportedYangError(f"{leaf.schema_path}: foreign prefix in leafref path")
            if "[" in step:
                raise UnsupportedYangError(f"{leaf.schema_path}: predicates in leafref paths are not supported")
            parts.append(step)
        try:
            target = schema.find("/" + "/".join(parts))
        except KeyError:
            raise UnsupportedYangError(f"{leaf.schema_path}: leafref target {path} not found") from None
        if target.kind != "leaf" or target.type.base == "leafref":
            raise UnsupportedYangError(f"{leaf.schema_path}: leafref target must be a non-leafref leaf")
        leaf.type.target = target


def load_schema(path: Union[str, Path]) -> Schema:
    """Parse and compile the YANG module at *path*."""
    text = Path(path).read_text(encoding="utf-8")
    return _Compiler(parse_yang(text), text).compile()


DEFAULT_MODEL = Path(__file__).resolve().parents[2] / "models" / "sample-net.yang"
