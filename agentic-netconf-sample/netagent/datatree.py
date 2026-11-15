"""Schema-driven data trees: XML <-> tree conversion, validation, diffing.

Data tree representation (plain Python, deep-copyable):

* the root is a ``dict`` mapping top-level node names to their data;
* a container is a ``dict`` mapping child names to child data;
* a list is a ``dict`` mapping key values to entry dicts (each entry dict
  also contains its key leaf);
* a leaf is its typed value (``int``, ``bool`` or ``str``).

Only explicitly configured values are stored; defaults are applied on read
via :func:`effective`. Empty containers and lists are pruned.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple
from xml.etree import ElementTree as ET

from . import BASE_NS
from .yang.schema import Schema, SchemaNode, Value

ET.register_namespace("nc", BASE_NS)

Tree = dict
Step = Tuple[str, Optional[Value]]  # (node name, key value for list entries)


class DataError(Exception):
    """A data/model error that maps onto a NETCONF <rpc-error>."""

    def __init__(self, tag: str, message: str, path: Optional[str] = None,
                 app_tag: Optional[str] = None, bad_element: Optional[str] = None,
                 error_type: str = "application"):
        super().__init__(message)
        self.tag = tag
        self.message = message
        self.path = path
        self.app_tag = app_tag
        self.bad_element = bad_element
        self.error_type = error_type

    def __str__(self) -> str:
        loc = f" at {self.path}" if self.path else ""
        return f"{self.tag}{loc}: {self.message}"


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

def split_tag(tag: str) -> Tuple[Optional[str], str]:
    if tag.startswith("{"):
        ns, local = tag[1:].split("}", 1)
        return ns, local
    return None, tag


def format_path(schema: Schema, steps: Iterable[Step], prefixed: bool = False) -> str:
    """Format an instance path, e.g. ``/interfaces/interface[name='eth1']/mtu``.

    With ``prefixed=True`` the module prefix is added to every step, as used
    in NETCONF ``<error-path>`` values.
    """
    out = []
    node: Optional[SchemaNode] = None
    p = f"{schema.prefix}:" if prefixed else ""
    for name, key in steps:
        node = schema.roots[name] if node is None else node.children[name]
        seg = f"/{p}{name}"
        if node.kind == "list" and key is not None:
            seg += f"[{p}{node.key}='{node.children[node.key].type.to_text(key)}']"
        out.append(seg)
    return "".join(out) or "/"


# ---------------------------------------------------------------------------
# XML -> tree (plain data, no NETCONF operations)
# ---------------------------------------------------------------------------

def child_schema(schema: Schema, parent: Optional[SchemaNode], el: ET.Element,
                 path: str) -> SchemaNode:
    """Resolve the schema node for XML element *el* below *parent*."""
    ns, local = split_tag(el.tag)
    if ns != schema.namespace:
        raise DataError("unknown-namespace",
                        f"element <{local}> is in namespace {ns!r}, expected {schema.namespace!r}",
                        path=path, bad_element=local, error_type="protocol")
    siblings = schema.roots if parent is None else parent.children
    node = siblings.get(local)
    if node is None or parent is not None and parent.kind == "leaf":
        where = "top level" if parent is None else parent.schema_path
        raise DataError("unknown-element",
                        f"element <{local}> does not exist in the data model at {where}",
                        path=path, bad_element=local)
    return node


def parse_leaf(schema: Schema, node: SchemaNode, el: ET.Element, path: str) -> Value:
    if len(el):
        raise DataError("invalid-value", f"leaf <{node.name}> must not contain child elements",
                        path=path, bad_element=node.name)
    try:
        return node.type.parse(el.text or "")
    except ValueError as exc:
        raise DataError("invalid-value", f"invalid value for {node.name}: {exc}",
                        path=path, bad_element=node.name) from None


def find_key(schema: Schema, node: SchemaNode, el: ET.Element, steps: List[Step]) -> Value:
    """Return the key value of list entry element *el*."""
    found = [c for c in el if split_tag(c.tag) == (schema.namespace, node.key)]
    path = format_path(schema, steps + [(node.name, None)], prefixed=True)
    if not found:
        raise DataError("missing-element",
                        f"list entry <{node.name}> is missing its key <{node.key}>",
                        path=path, bad_element=node.key, error_type="protocol")
    if len(found) > 1:
        raise DataError("bad-element", f"key <{node.key}> appears more than once",
                        path=path, bad_element=node.key)
    return parse_leaf(schema, node.children[node.key], found[0], path)


def parse_data(schema: Schema, elements: Iterable[ET.Element], include_state: bool = True) -> Tree:
    """Convert data XML elements (e.g. the children of ``<data>``) to a tree."""
    tree: Tree = {}
    for el in elements:
        node = child_schema(schema, None, el, "/")
        if not node.config and not include_state:
            raise DataError("invalid-value", f"<{node.name}> is config false",
                            path=format_path(schema, [(node.name, None)], True),
                            bad_element=node.name)
        _parse_into(schema, node, el, tree, [])
    return prune(tree)


def _parse_into(schema: Schema, node: SchemaNode, el: ET.Element, parent: dict,
                steps: List[Step], errors: Optional[List[DataError]] = None) -> None:
    def record(exc: DataError) -> None:
        if errors is None:
            raise exc
        errors.append(exc)

    here = steps + [(node.name, None)]
    if node.kind == "leaf":
        path = format_path(schema, here, prefixed=True)
        if node.name in parent:
            record(DataError("bad-element", f"leaf <{node.name}> appears more than once",
                             path=path, bad_element=node.name))
            return
        try:
            parent[node.name] = parse_leaf(schema, node, el, path)
        except DataError as exc:
            record(exc)
        return
    if node.kind == "container":
        data = parent.setdefault(node.name, {})
        for c in el:
            try:
                cn = child_schema(schema, node, c, format_path(schema, here, True))
                _parse_into(schema, cn, c, data, here, errors)
            except DataError as exc:
                record(exc)
        return
    try:
        key = find_key(schema, node, el, steps)
    except DataError as exc:
        record(exc)
        return
    entry_steps = steps + [(node.name, key)]
    entries = parent.setdefault(node.name, {})
    entry = entries.setdefault(key, {node.key: key})
    for c in el:
        try:
            cn = child_schema(schema, node, c, format_path(schema, entry_steps, True))
            if cn.is_key:
                continue
            _parse_into(schema, cn, c, entry, entry_steps, errors)
        except DataError as exc:
            record(exc)


# ---------------------------------------------------------------------------
# tree -> XML
# ---------------------------------------------------------------------------

def _sort_key(v: Value):
    return (0, v, "") if isinstance(v, int) and not isinstance(v, bool) else (1, 0, str(v))


def build_xml(schema: Schema, tree: Tree, parent: Optional[ET.Element] = None) -> List[ET.Element]:
    """Convert *tree* to XML elements in schema order (lists sorted by key).

    If *parent* is given the elements are appended to it as well.
    """
    def q(name: str) -> str:
        return f"{{{schema.namespace}}}{name}"

    def emit(node: SchemaNode, data, into: ET.Element) -> None:
        if node.kind == "leaf":
            ET.SubElement(into, q(node.name)).text = node.type.to_text(data)
        elif node.kind == "container":
            el = ET.SubElement(into, q(node.name))
            for cname, cnode in node.children.items():
                if cname in data:
                    emit(cnode, data[cname], el)
        else:
            for key in sorted(data, key=_sort_key):
                entry = data[key]
                el = ET.SubElement(into, q(node.name))
                for cname, cnode in node.children.items():
                    if cname in entry:
                        emit(cnode, entry[cname], el)

    holder = ET.Element("holder")
    for name, node in schema.roots.items():
        if name in tree:
            emit(node, tree[name], holder)
    result = list(holder)
    if parent is not None:
        parent.extend(result)
    return result


def to_xml_string(el: ET.Element, default_namespace: Optional[str] = None) -> str:
    """Pretty-print *el* (on a copy) as a unicode XML string."""
    copy = ET.fromstring(ET.tostring(el))
    ET.indent(copy, space="  ")
    return ET.tostring(copy, encoding="unicode", default_namespace=default_namespace)


def tree_to_xml_string(schema: Schema, tree: Tree, wrapper: str = "data") -> str:
    """Render *tree* inside a ``<wrapper>`` element in the NETCONF namespace."""
    root = ET.Element(f"{{{BASE_NS}}}{wrapper}")
    build_xml(schema, tree, root)
    return to_xml_string(root)


# ---------------------------------------------------------------------------
# Tree utilities
# ---------------------------------------------------------------------------

def prune(tree: Tree) -> Tree:
    """Remove empty containers/lists in place and return *tree*."""
    def walk(d: dict) -> None:
        for k in list(d):
            v = d[k]
            if isinstance(v, dict):
                walk(v)
                if not v:
                    del d[k]
    walk(tree)
    return tree


def effective(node: SchemaNode, data: Optional[dict], leaf: str) -> Optional[Value]:
    """Value of child *leaf* of container/entry *data*, applying defaults."""
    if data is not None and leaf in data:
        return data[leaf]
    return node.children[leaf].default


def iter_leaves(schema: Schema, tree: Tree):
    """Yield ``(steps, schema_node, value)`` for every leaf in *tree*."""
    def walk(node: SchemaNode, data, steps: List[Step]):
        if node.kind == "leaf":
            yield steps + [(node.name, None)], node, data
        elif node.kind == "container":
            for cname, cnode in node.children.items():
                if cname in data:
                    yield from walk(cnode, data[cname], steps + [(node.name, None)])
        else:
            for key, entry in data.items():
                for cname, cnode in node.children.items():
                    if cname in entry:
                        yield from walk(cnode, entry[cname], steps + [(node.name, key)])

    for name, node in schema.roots.items():
        if name in tree:
            yield from walk(node, tree[name], [])


def iter_entries(schema: Schema, tree: Tree):
    """Yield ``(steps, list_schema_node, entry)`` for every list entry."""
    def walk(node: SchemaNode, data, steps: List[Step]):
        if node.kind == "container":
            for cname, cnode in node.children.items():
                if cname in data:
                    yield from walk(cnode, data[cname], steps + [(node.name, None)])
        elif node.kind == "list":
            for key, entry in data.items():
                here = steps + [(node.name, key)]
                yield here, node, entry
                for cname, cnode in node.children.items():
                    if cname in entry and cnode.kind != "leaf":
                        yield from walk(cnode, entry[cname], here)

    for name, node in schema.roots.items():
        if name in tree:
            yield from walk(node, tree[name], [])


def instance_values(schema: Schema, tree: Tree, target: SchemaNode) -> Set[Value]:
    return {v for _, n, v in iter_leaves(schema, tree) if n is target}


# ---------------------------------------------------------------------------
# Validation (RFC 7950, Section 8: mandatory, leafref, must)
# ---------------------------------------------------------------------------

def validate_tree(schema: Schema, tree: Tree) -> List[DataError]:
    """Check datastore-level constraints of a configuration tree."""
    errors: List[DataError] = []

    def walk(node: SchemaNode, data: Optional[dict], steps: List[Step]) -> None:
        """*data* is the data of container/entry *node* (None if absent)."""
        here_path = format_path(schema, steps, prefixed=True)
        for cname, cnode in node.children.items():
            if not cnode.config:
                continue
            present = data is not None and cname in data
            if cnode.kind == "leaf":
                if cnode.mandatory and not present:
                    errors.append(DataError(
                        "data-missing", f"mandatory leaf '{cname}' is missing",
                        path=here_path, bad_element=cname))
                elif present and cnode.type.base == "leafref":
                    value = data[cname]
                    if value not in instance_values(schema, tree, cnode.type.target):
                        errors.append(DataError(
                            "data-missing",
                            f"{cname} = {cnode.type.to_text(value)} refers to a non-existent "
                            f"instance of {cnode.type.path}",
                            path=format_path(schema, steps + [(cname, None)], True),
                            app_tag="instance-required"))
            elif cnode.kind == "container":
                # A non-presence container's mandatory descendants are required
                # whenever its parent exists, so we walk it even if absent.
                walk(cnode, data.get(cname) if present else None, steps + [(cname, None)])
            elif present:
                for key, entry in data[cname].items():
                    walk(cnode, entry, steps + [(cname, key)])
        if data is not None:
            for must in node.musts:
                if not must.check(data):
                    errors.append(DataError(
                        "operation-failed",
                        must.error_message or f"must constraint violated: {must.expression}",
                        path=here_path, app_tag="must-violation"))

    for name, node in schema.roots.items():
        if not node.config:
            if name in tree:
                errors.append(DataError("invalid-value", f"<{name}> is config false",
                                        path=f"/{schema.prefix}:{name}"))
            continue
        if node.kind == "container":
            walk(node, tree.get(name), [(name, None)])
        elif node.kind == "list":
            for key, entry in tree.get(name, {}).items():
                walk(node, entry, [(name, key)])
        elif node.mandatory and name not in tree:
            errors.append(DataError("data-missing", f"mandatory leaf '{name}' is missing", path="/"))
    return errors


# ---------------------------------------------------------------------------
# Diff
# ---------------------------------------------------------------------------

@dataclass
class Change:
    op: str                      # 'create' | 'delete' | 'modify'
    steps: List[Step]
    path: str                    # unprefixed, human readable
    is_entry: bool               # True for whole list entries
    old: Optional[Value] = None
    new: Optional[Value] = None

    def __str__(self) -> str:
        if self.is_entry:
            return f"{'+' if self.op == 'create' else '-'} {self.path}"
        if self.op == "create":
            return f"+ {self.path} = {_fmt(self.new)}"
        if self.op == "delete":
            return f"- {self.path} (was {_fmt(self.old)})"
        return f"~ {self.path}: {_fmt(self.old)} -> {_fmt(self.new)}"

    def to_dict(self) -> dict:
        return {"op": self.op, "path": self.path, "is_entry": self.is_entry,
                "old": self.old, "new": self.new}


def _fmt(v: Optional[Value]) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return repr(v) if isinstance(v, str) else str(v)


def diff_trees(schema: Schema, old: Tree, new: Tree) -> List[Change]:
    """Compute the explicit-value differences between two config trees."""
    def entries(t: Tree) -> Dict[str, List[Step]]:
        return {format_path(schema, s): s for s, _, _ in iter_entries(schema, t)}

    def leaves(t: Tree) -> Dict[str, Tuple[List[Step], Value]]:
        return {format_path(schema, s): (s, v) for s, n, v in iter_leaves(schema, t)
                if not n.is_key and n.config}

    changes: List[Change] = []
    oe, ne = entries(old), entries(new)
    for p in sorted(set(ne) - set(oe)):
        changes.append(Change("create", ne[p], p, True))
    for p in sorted(set(oe) - set(ne)):
        changes.append(Change("delete", oe[p], p, True))
    ol, nl = leaves(old), leaves(new)
    for p in sorted(set(ol) | set(nl)):
        if p in ol and p in nl:
            if ol[p][1] != nl[p][1]:
                changes.append(Change("modify", nl[p][0], p, False, ol[p][1], nl[p][1]))
        elif p in nl:
            changes.append(Change("create", nl[p][0], p, False, None, nl[p][1]))
        else:
            changes.append(Change("delete", ol[p][0], p, False, ol[p][1], None))
    return changes

