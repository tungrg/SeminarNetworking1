"""A simulated NETCONF server (RFC 6241) for one device.

Implemented: <get>, <get-config>, <edit-config> (on <candidate>), <validate>,
<commit> incl. confirmed commit (:confirmed-commit:1.1), <cancel-commit>,
<discard-changes>, <lock>, <unlock>, <close-session>.

Simplifications (documented in the README):

* in-process transport, no SSH and no message framing;
* no <filter> support in <get>/<get-config>;
* <edit-config> is always atomic (rollback-on-error semantics), also when
  stop-on-error is requested;
* the "validation test" of test-option=test-then-set is a full YANG
  validation of the resulting candidate (mandatory, leafref, must);
* confirmed commits without <persist> only; the confirming commit or
  <cancel-commit> must come from the same session;
* time is simulated (:class:`Clock`) so that timeouts are deterministic.
"""

from __future__ import annotations

import copy
import ipaddress
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple
from xml.etree import ElementTree as ET

from . import BASE_NS
from .datatree import (
    DataError,
    Tree,
    build_xml,
    child_schema,
    effective,
    find_key,
    format_path,
    parse_data,
    parse_leaf,
    prune,
    split_tag,
    validate_tree,
    _parse_into,
)
from .yang.schema import Schema, SchemaNode

OP_ATTR = f"{{{BASE_NS}}}operation"
_OPS = {"merge", "replace", "create", "delete", "remove"}
_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
DEFAULT_CONFIRM_TIMEOUT = 600  # seconds, RFC 6241 Section 8.4.5.1


def _q(local: str) -> str:
    return f"{{{BASE_NS}}}{local}"


class Clock:
    """Simulated monotonic clock (seconds)."""

    def __init__(self, start: float = 0.0):
        self._t = float(start)

    def now(self) -> float:
        return self._t

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("time cannot go backwards")
        self._t += seconds


@dataclass
class _Pending:
    session: int
    deadline: float
    rollback: Tree


class _RpcFailure(Exception):
    def __init__(self, errors: List[DataError]):
        super().__init__("; ".join(str(e) for e in errors))
        self.errors = errors


def _fail(tag: str, message: str, error_type: str = "protocol", **kw) -> _RpcFailure:
    return _RpcFailure([DataError(tag, message, error_type=error_type, **kw)])


# ---------------------------------------------------------------------------
# edit-config semantics
# ---------------------------------------------------------------------------

def _no_nested_ops(el: ET.Element, op: str, schema: Schema, path: str) -> None:
    for d in el.iter():
        if d is el:
            continue
        nested = d.get(OP_ATTR)
        if nested is not None and nested != op:
            raise DataError("operation-not-supported",
                            f"nested operation '{nested}' inside '{op}' is not supported "
                            f"by this simulator", path=path, error_type="protocol")


def _check_op_attr(el: ET.Element, path: str) -> Optional[str]:
    op = el.get(OP_ATTR)
    if op is not None and op not in _OPS:
        raise DataError("bad-attribute", f"invalid operation attribute value {op!r}",
                        path=path, bad_element=split_tag(el.tag)[1], error_type="protocol")
    return op


def apply_edit(schema: Schema, tree: Tree, config_el: ET.Element,
               default_operation: str = "merge") -> Tree:
    """Apply the children of a NETCONF ``<config>`` element to a copy of *tree*.

    Implements the ``operation`` attribute (merge, replace, create, delete,
    remove) and ``default-operation`` (merge, replace, none) of RFC 6241,
    Section 7.2. Collects all ``DataError``s across sibling subtrees before
    failing; *tree* itself is never modified.
    """
    errors: List[DataError] = []
    if default_operation == "replace":
        new: Tree = {}
        for el in config_el:
            try:
                _no_nested_ops(el, "replace", schema, "/")
                if _check_op_attr(el, "/") not in (None, "replace"):
                    raise DataError("operation-not-supported",
                                    "operations other than replace are not supported together with "
                                    "default-operation 'replace'", error_type="protocol")
                node = child_schema(schema, None, el, "/")
                if not node.config:
                    raise DataError("invalid-value", f"<{node.name}> is config false",
                                    path=format_path(schema, [(node.name, None)], True),
                                    bad_element=node.name)
                _parse_into(schema, node, el, new, [], errors)
            except DataError as exc:
                errors.append(exc)
        if errors:
            if len(errors) == 1:
                raise errors[0]
            raise _RpcFailure(errors)
        return prune(new)

    new = copy.deepcopy(tree)
    for el in config_el:
        try:
            node = child_schema(schema, None, el, "/")
            if not node.config:
                raise DataError("invalid-value", f"<{node.name}> is config false and cannot be edited",
                                path=f"/{schema.prefix}:{node.name}", bad_element=node.name)
            _edit(schema, node, el, new, [], default_operation, errors)
        except DataError as exc:
            errors.append(exc)
    if errors:
        if len(errors) == 1:
            raise errors[0]
        raise _RpcFailure(errors)
    return prune(new)


def _edit(schema: Schema, node: SchemaNode, el: ET.Element, parent: dict,
          steps: list, inherited: str, errors: List[DataError]) -> None:
    if node.kind == "list":
        key = find_key(schema, node, el, steps)
        here = steps + [(node.name, key)]
    else:
        key = None
        here = steps + [(node.name, None)]
    path = format_path(schema, here, prefixed=True)
    explicit = _check_op_attr(el, path)
    op = explicit or inherited

    if node.kind == "leaf":
        if node.is_key:
            if explicit is not None:
                raise DataError("bad-attribute", "operation attribute on a list key is not allowed",
                                path=path, bad_element=node.name, error_type="protocol")
            return
        exists = node.name in parent
        if op in ("delete", "remove"):
            if not exists:
                if op == "delete":
                    raise DataError("data-missing", f"cannot delete {node.name}: it does not exist",
                                    path=path)
                return
            del parent[node.name]
            return
        if op == "none":
            return
        if op == "create" and exists:
            raise DataError("data-exists", f"cannot create {node.name}: it already exists", path=path)
        parent[node.name] = parse_leaf(schema, node, el, path)
        return

    if node.kind == "container":
        exists = bool(parent.get(node.name))
        if op in ("delete", "remove"):
            if not exists:
                if op == "delete":
                    raise DataError("data-missing", f"cannot delete {node.name}: it does not exist",
                                    path=path)
                return
            del parent[node.name]
            return
        if op in ("create", "replace"):
            if op == "create" and exists:
                raise DataError("data-exists", f"cannot create {node.name}: it already exists",
                                path=path)
            _no_nested_ops(el, op, schema, path)
            fresh: dict = {}
            _parse_into(schema, node, el, fresh, steps, errors)
            parent[node.name] = fresh[node.name]
            return
        data = parent.setdefault(node.name, {})
        for c in el:
            try:
                _edit(schema, child_schema(schema, node, c, path), c, data, here, op, errors)
            except DataError as exc:
                errors.append(exc)
        return

    # list entry
    entries = parent.get(node.name)
    exists = entries is not None and key in entries
    if op in ("delete", "remove"):
        if not exists:
            if op == "delete":
                raise DataError("data-missing", f"cannot delete {node.name} entry: it does not exist",
                                path=path)
            return
        del entries[key]
        return
    if op in ("create", "replace"):
        if op == "create" and exists:
            raise DataError("data-exists", f"cannot create {node.name} entry: it already exists",
                            path=path)
        _no_nested_ops(el, op, schema, path)
        fresh = {}
        _parse_into(schema, node, el, fresh, steps, errors)
        parent.setdefault(node.name, {})[key] = fresh[node.name][key]
        return
    if op == "none" and not exists:
        raise DataError("data-missing",
                        f"{node.name} entry does not exist (default-operation is 'none')", path=path)
    entry = parent.setdefault(node.name, {}).setdefault(key, {node.key: key})
    for c in el:
        try:
            _edit(schema, child_schema(schema, node, c, path), c, entry, here, op, errors)
        except DataError as exc:
            errors.append(exc)


# ---------------------------------------------------------------------------
# The device
# ---------------------------------------------------------------------------


class NetconfDevice:
    """In-memory NETCONF server with running and candidate datastores."""

    def __init__(self, schema: Schema, running: Tree, clock: Optional[Clock] = None,
                 mgmt_interface: str = "mgmt0", mgmt_station: str = "198.51.100.1",
                 link_down: Optional[Set[str]] = None, name: str = "sim-router-1"):
        errors = validate_tree(schema, running)
        if errors:
            raise ValueError("initial configuration is invalid: " + "; ".join(map(str, errors)))
        self.schema = schema
        ET.register_namespace(schema.prefix, schema.namespace)
        self.name = name
        self.clock = clock or Clock()
        self.mgmt_interface = mgmt_interface
        self.mgmt_station = ipaddress.ip_address(mgmt_station)
        self.link_down = set(link_down or ())
        self.running: Tree = copy.deepcopy(running)
        self.candidate: Tree = copy.deepcopy(running)
        self.locks: Dict[str, Optional[int]] = {"running": None, "candidate": None}
        self.sessions: Set[int] = set()
        self.pending: Optional[_Pending] = None
        self.events: List[Tuple[float, str]] = []
        self._next_sid = 1

    # -- capabilities / sessions ---------------------------------------------

    @property
    def capabilities(self) -> List[str]:
        s = self.schema
        return [
            "urn:ietf:params:netconf:base:1.0",
            "urn:ietf:params:netconf:base:1.1",
            "urn:ietf:params:netconf:capability:candidate:1.0",
            "urn:ietf:params:netconf:capability:confirmed-commit:1.1",
            "urn:ietf:params:netconf:capability:validate:1.1",
            "urn:ietf:params:netconf:capability:rollback-on-error:1.0",
            f"{s.namespace}?module={s.module}&revision={s.revision}",
        ]

    def open_session(self) -> Tuple[int, str]:
        """Open a session; returns ``(session_id, server <hello> XML)``."""
        sid = self._next_sid
        self._next_sid += 1
        self.sessions.add(sid)
        hello = ET.Element(_q("hello"))
        caps = ET.SubElement(hello, _q("capabilities"))
        for c in self.capabilities:
            ET.SubElement(caps, _q("capability")).text = c
        ET.SubElement(hello, _q("session-id")).text = str(sid)
        return sid, ET.tostring(hello, encoding="unicode")

    def close_session(self, sid: int) -> None:
        """Terminate a session and release everything it holds."""
        if sid not in self.sessions:
            return
        self.sessions.discard(sid)
        if self.pending is not None and self.pending.session == sid:
            self._rollback(f"session {sid} closed before confirming the commit")
        if self.locks["candidate"] == sid:
            # RFC 6241 7.5: changes to a locked candidate are discarded.
            self.candidate = copy.deepcopy(self.running)
        for ds, holder in self.locks.items():
            if holder == sid:
                self.locks[ds] = None

    # -- time ------------------------------------------------------------------

    def advance_time(self, seconds: float) -> None:
        self.clock.advance(seconds)
        self._check_timeout()

    def _check_timeout(self) -> None:
        if self.pending is not None and self.clock.now() >= self.pending.deadline:
            self._rollback("confirmed-commit timeout expired")

    def _rollback(self, reason: str) -> None:
        assert self.pending is not None
        self.running = self.pending.rollback
        self.candidate = copy.deepcopy(self.running)
        self.pending = None
        self.events.append((self.clock.now(), f"rollback: {reason}"))

    # -- state -----------------------------------------------------------------

    def compute_state(self) -> dict:
        """Operational state derived from the running configuration."""
        ifnode = self.schema.find("/interfaces/interface")
        ifaces = self.running.get("interfaces", {}).get("interface", {})
        st_if = {}
        connected = []  # (ifname, network, own address)
        for name, entry in ifaces.items():
            up = bool(effective(ifnode, entry, "enabled")) and name not in self.link_down
            st_if[name] = {"name": name, "oper-status": "up" if up else "down"}
            ipv4 = entry.get("ipv4", {})
            if up and "address" in ipv4 and "prefix-length" in ipv4:
                iface = ipaddress.ip_interface(f"{ipv4['address']}/{ipv4['prefix-length']}")
                connected.append((name, iface.network, iface.ip))
        routes = {}
        for prefix, r in self.running.get("routing", {}).get("static-route", {}).items():
            nh = ipaddress.ip_address(r["next-hop"])
            active = any(nh in net and nh != own for _, net, own in connected)
            routes[prefix] = {"prefix": prefix, "active": active}
        mgmt = any(n == self.mgmt_interface and self.mgmt_station in net and self.mgmt_station != own
                   for n, net, own in connected)
        state = {"management-reachable": mgmt}
        if st_if:
            state["interface"] = st_if
        if routes:
            state["static-route"] = routes
        return {"state": state}

    # -- RPC dispatch ------------------------------------------------------------

    def rpc(self, sid: int, message: str) -> str:
        """Handle one ``<rpc>`` message from session *sid*; return the reply XML."""
        if sid not in self.sessions:
            raise ValueError(f"session {sid} is not open")
        self._check_timeout()
        try:
            rpc_el = ET.fromstring(message)
        except ET.ParseError as exc:
            return self._reply({}, errors=[DataError("malformed-message", f"not well-formed XML: {exc}",
                                                      error_type="rpc")])
        attrs = dict(rpc_el.attrib)
        if rpc_el.tag != _q("rpc"):
            return self._reply(attrs, errors=[DataError(
                "unknown-element", "expected an <rpc> element in the NETCONF base namespace",
                error_type="rpc", bad_element=split_tag(rpc_el.tag)[1])])
        if "message-id" not in attrs:
            return self._reply(attrs, errors=[DataError(
                "missing-attribute", "<rpc> is missing the message-id attribute",
                error_type="rpc", bad_element="rpc")])
        if len(rpc_el) != 1:
            return self._reply(attrs, errors=[DataError(
                "malformed-message", "<rpc> must contain exactly one operation", error_type="rpc")])
        op_el = rpc_el[0]
        ns, op = split_tag(op_el.tag)
        handler = getattr(self, "_op_" + op.replace("-", "_"), None) if ns == BASE_NS else None
        if handler is None:
            return self._reply(attrs, errors=[DataError(
                "operation-not-supported", f"operation <{op}> is not supported",
                bad_element=op, error_type="protocol")])
        try:
            data = handler(sid, op_el)
        except _RpcFailure as f:
            return self._reply(attrs, errors=f.errors, sid=sid)
        except DataError as e:
            return self._reply(attrs, errors=[e], sid=sid)
        reply = self._reply(attrs, data=data)
        if op == "close-session":
            self.close_session(sid)
        return reply

    def _reply(self, attrs: dict, data: Optional[Tree] = None,
               errors: Optional[List[DataError]] = None, sid: Optional[int] = None) -> str:
        reply = ET.Element(_q("rpc-reply"), attrs)
        if errors:
            for e in errors:
                err = ET.SubElement(reply, _q("rpc-error"))
                ET.SubElement(err, _q("error-type")).text = e.error_type
                ET.SubElement(err, _q("error-tag")).text = e.tag
                ET.SubElement(err, _q("error-severity")).text = "error"
                if e.app_tag:
                    ET.SubElement(err, _q("error-app-tag")).text = e.app_tag
                if e.path:
                    p = ET.SubElement(err, _q("error-path"))
                    p.set(f"xmlns:{self.schema.prefix}", self.schema.namespace)
                    p.text = e.path
                ET.SubElement(err, _q("error-message"), {_XML_LANG: "en"}).text = e.message
                info = {}
                if e.bad_element:
                    info["bad-element"] = e.bad_element
                if e.tag == "lock-denied" and sid is not None:
                    holder = getattr(e, "holder", None)
                    info["session-id"] = str(holder if holder is not None else 0)
                if info:
                    ie = ET.SubElement(err, _q("error-info"))
                    for k, v in info.items():
                        ET.SubElement(ie, _q(k)).text = v
        elif data is None:
            ET.SubElement(reply, _q("ok"))
        else:
            d = ET.SubElement(reply, _q("data"))
            build_xml(self.schema, data, d)
        return ET.tostring(reply, encoding="unicode")

    # -- helpers ---------------------------------------------------------------

    @staticmethod
    def _datastore(parent: ET.Element, wrapper: str, allowed: Tuple[str, ...]) -> str:
        w = parent.find(_q(wrapper))
        if w is None or len(w) != 1:
            raise _fail("missing-element", f"<{wrapper}> with exactly one datastore is required",
                        bad_element=wrapper)
        ns, name = split_tag(w[0].tag)
        if ns != BASE_NS or name not in allowed:
            raise _fail("invalid-value", f"datastore <{name}> is not supported for this operation "
                        f"(supported: {', '.join(allowed)})", error_type="protocol",
                        bad_element=name)
        return name

    def _check_not_locked_by_other(self, sid: int, *datastores: str) -> None:
        for ds in datastores:
            holder = self.locks[ds]
            if holder is not None and holder != sid:
                raise _fail("in-use", f"the {ds} datastore is locked by session {holder}",
                            error_type="protocol")

    def _store(self, name: str) -> Tree:
        return self.running if name == "running" else self.candidate

    @staticmethod
    def _reject_unknown(op_el: ET.Element, allowed: Set[str]) -> None:
        for c in op_el:
            ns, name = split_tag(c.tag)
            if ns != BASE_NS or name not in allowed:
                if name == "filter":
                    raise _fail("operation-not-supported", "<filter> is not supported by this simulator",
                                bad_element="filter")
                raise _fail("unknown-element", f"unexpected parameter <{name}>", bad_element=name)

    # -- operations ------------------------------------------------------------

    def _op_get_config(self, sid: int, op_el: ET.Element) -> Tree:
        self._reject_unknown(op_el, {"source"})
        ds = self._datastore(op_el, "source", ("running", "candidate"))
        return copy.deepcopy(self._store(ds))

    def _op_get(self, sid: int, op_el: ET.Element) -> Tree:
        self._reject_unknown(op_el, set())
        data = copy.deepcopy(self.running)
        data.update(self.compute_state())
        return data

    def _op_edit_config(self, sid: int, op_el: ET.Element) -> None:
        self._reject_unknown(op_el, {"target", "default-operation", "test-option",
                                     "error-option", "config"})
        self._datastore(op_el, "target", ("candidate",))
        self._check_not_locked_by_other(sid, "candidate")

        def param(name: str, allowed: Tuple[str, ...], default: str) -> str:
            el = op_el.find(_q(name))
            if el is None:
                return default
            value = (el.text or "").strip()
            if value not in allowed:
                raise _fail("invalid-value", f"invalid <{name}> value {value!r}", bad_element=name)
            return value

        default_op = param("default-operation", ("merge", "replace", "none"), "merge")
        test_option = param("test-option", ("test-then-set", "set", "test-only"), "test-then-set")
        param("error-option", ("stop-on-error", "continue-on-error", "rollback-on-error"),
              "stop-on-error")
        config = op_el.find(_q("config"))
        if config is None:
            raise _fail("missing-element", "<config> is required", bad_element="config")
        new = apply_edit(self.schema, self.candidate, config, default_op)
        if test_option in ("test-then-set", "test-only"):
            errors = validate_tree(self.schema, new)
            if errors:
                raise _RpcFailure(errors)
        if test_option != "test-only":
            self.candidate = new
        return None

    def _op_validate(self, sid: int, op_el: ET.Element) -> None:
        self._reject_unknown(op_el, {"source"})
        ds = self._datastore(op_el, "source", ("running", "candidate"))
        errors = validate_tree(self.schema, self._store(ds))
        if errors:
            raise _RpcFailure(errors)
        return None

    def _op_commit(self, sid: int, op_el: ET.Element) -> None:
        self._reject_unknown(op_el, {"confirmed", "confirm-timeout", "persist", "persist-id"})
        if op_el.find(_q("persist")) is not None or op_el.find(_q("persist-id")) is not None:
            raise _fail("operation-not-supported", "<persist>/<persist-id> are not supported")
        confirmed = op_el.find(_q("confirmed")) is not None
        timeout = DEFAULT_CONFIRM_TIMEOUT
        to_el = op_el.find(_q("confirm-timeout"))
        if to_el is not None:
            if not confirmed:
                raise _fail("invalid-value", "<confirm-timeout> requires <confirmed/>",
                            bad_element="confirm-timeout")
            text = (to_el.text or "").strip()
            if not text.isdigit() or not 0 < int(text) < 2**32:
                raise _fail("invalid-value", "confirm-timeout must be a positive uint32",
                            bad_element="confirm-timeout")
            timeout = int(text)
        self._check_not_locked_by_other(sid, "running", "candidate")
        if self.pending is not None and self.pending.session != sid:
            raise _fail("in-use", f"a confirmed commit of session {self.pending.session} is pending")
        errors = validate_tree(self.schema, self.candidate)
        if errors:
            raise _RpcFailure(errors)
        if confirmed:
            if self.pending is None:
                self.pending = _Pending(sid, self.clock.now() + timeout, copy.deepcopy(self.running))
            else:  # follow-up confirmed commit: new timeout, same rollback point
                self.pending.deadline = self.clock.now() + timeout
            self.events.append((self.clock.now(), f"confirmed commit by session {sid}, "
                                                  f"timeout {timeout}s"))
        else:
            if self.pending is not None:
                self.events.append((self.clock.now(), f"commit confirmed by session {sid}"))
            else:
                self.events.append((self.clock.now(), f"commit by session {sid}"))
            self.pending = None
        self.running = copy.deepcopy(self.candidate)
        return None

    def _op_cancel_commit(self, sid: int, op_el: ET.Element) -> None:
        self._reject_unknown(op_el, {"persist-id"})
        if op_el.find(_q("persist-id")) is not None:
            raise _fail("operation-not-supported", "<persist-id> is not supported")
        if self.pending is None:
            raise _fail("operation-failed", "no confirmed commit is pending", error_type="application")
        if self.pending.session != sid:
            raise _fail("operation-failed", "the pending confirmed commit belongs to another session",
                        error_type="application")
        self._rollback(f"cancel-commit by session {sid}")
        return None

    def _op_discard_changes(self, sid: int, op_el: ET.Element) -> None:
        self._reject_unknown(op_el, set())
        self._check_not_locked_by_other(sid, "candidate")
        self.candidate = copy.deepcopy(self.running)
        return None

    def _op_lock(self, sid: int, op_el: ET.Element) -> None:
        self._reject_unknown(op_el, {"target"})
        ds = self._datastore(op_el, "target", ("running", "candidate"))
        holder = self.locks[ds]
        if holder is not None:
            err = DataError("lock-denied", f"the {ds} datastore is already locked by session {holder}",
                            error_type="protocol")
            err.holder = holder
            raise _RpcFailure([err])
        if ds == "candidate" and self.candidate != self.running:
            err = DataError("lock-denied", "the candidate has uncommitted changes; "
                            "discard or commit them first", error_type="protocol")
            err.holder = 0
            raise _RpcFailure([err])
        self.locks[ds] = sid
        return None

    def _op_unlock(self, sid: int, op_el: ET.Element) -> None:
        self._reject_unknown(op_el, {"target"})
        ds = self._datastore(op_el, "target", ("running", "candidate"))
        if self.locks[ds] != sid:
            raise _fail("operation-failed", f"the {ds} datastore is not locked by this session",
                        error_type="protocol")
        self.locks[ds] = None
        return None

    def _op_close_session(self, sid: int, op_el: ET.Element) -> None:
        self._reject_unknown(op_el, set())
        return None
