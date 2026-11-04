"""A small NETCONF client (in the spirit of ncclient) for the simulated device.

All communication goes through XML ``<rpc>`` / ``<rpc-reply>`` messages, so the
agent pipeline exercises the same message formats as against a real server.
Every exchanged message is recorded in :attr:`NetconfClient.transcript`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from . import BASE_NS
from .datatree import Tree, parse_data, split_tag
from .device import NetconfDevice


def _q(local: str) -> str:
    return f"{{{BASE_NS}}}{local}"


@dataclass
class RpcErrorInfo:
    type: str
    tag: str
    severity: str
    message: str
    path: Optional[str] = None
    app_tag: Optional[str] = None
    info: Dict[str, str] = field(default_factory=dict)

    def __str__(self) -> str:
        loc = f" at {self.path}" if self.path else ""
        app = f" ({self.app_tag})" if self.app_tag else ""
        return f"{self.tag}{app}{loc}: {self.message}"


class RPCError(Exception):
    """The server answered with one or more <rpc-error> elements."""

    def __init__(self, operation: str, errors: List[RpcErrorInfo]):
        super().__init__(f"<{operation}> failed: " + "; ".join(map(str, errors)))
        self.operation = operation
        self.errors = errors


class ConfigSyntaxError(ValueError):
    """The supplied <config> payload is not well-formed or not a <config>."""


def parse_config_payload(xml_text: str) -> ET.Element:
    """Parse an edit-config payload and check that it is a NETCONF <config>."""
    try:
        el = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ConfigSyntaxError(f"payload is not well-formed XML: {exc}") from None
    if el.tag != _q("config"):
        ns, local = split_tag(el.tag)
        raise ConfigSyntaxError(
            f"root element must be <config> in namespace {BASE_NS}, got <{local}> "
            f"in namespace {ns!r}")
    return el


class NetconfClient:
    def __init__(self, device: NetconfDevice):
        self.device = device
        self.schema = device.schema
        self.session_id, hello = device.open_session()
        hello_el = ET.fromstring(hello)
        self.server_capabilities = [c.text for c in hello_el.iter(_q("capability"))]
        self._mid = 0
        self.transcript: List[Tuple[str, str]] = [("server-hello", hello)]
        self.closed = False

    # -- plumbing --------------------------------------------------------------

    def _rpc(self, op_el: ET.Element) -> ET.Element:
        if self.closed:
            raise RuntimeError("session is closed")
        self._mid += 1
        rpc = ET.Element(_q("rpc"), {"message-id": str(self._mid)})
        rpc.append(op_el)
        msg = ET.tostring(rpc, encoding="unicode")
        self.transcript.append(("client", msg))
        reply_text = self.device.rpc(self.session_id, msg)
        self.transcript.append(("server", reply_text))
        reply = ET.fromstring(reply_text)
        if reply.get("message-id") != str(self._mid):
            raise RuntimeError("message-id mismatch in rpc-reply")
        errors = []
        for err in reply.findall(_q("rpc-error")):
            def t(name: str) -> Optional[str]:
                e = err.find(_q(name))
                return e.text if e is not None else None
            info_el = err.find(_q("error-info"))
            info = {split_tag(c.tag)[1]: (c.text or "") for c in info_el} if info_el is not None else {}
            errors.append(RpcErrorInfo(type=t("error-type"), tag=t("error-tag"),
                                       severity=t("error-severity"), message=t("error-message") or "",
                                       path=t("error-path"), app_tag=t("error-app-tag"), info=info))
        if any(e.severity == "error" for e in errors):
            raise RPCError(split_tag(op_el.tag)[1], errors)
        return reply

    @staticmethod
    def _op(name: str, **datastores: str) -> ET.Element:
        el = ET.Element(_q(name))
        for wrapper, ds in datastores.items():
            ET.SubElement(ET.SubElement(el, _q(wrapper)), _q(ds))
        return el

    # -- operations --------------------------------------------------------------

    def get_config(self, source: str = "running") -> Tree:
        reply = self._rpc(self._op("get-config", source=source))
        return parse_data(self.schema, list(reply.find(_q("data"))))

    def get(self) -> Tree:
        """Configuration plus operational state (``state`` subtree)."""
        reply = self._rpc(self._op("get"))
        return parse_data(self.schema, list(reply.find(_q("data"))))

    def edit_config(self, config: ET.Element, target: str = "candidate",
                    default_operation: Optional[str] = None,
                    test_option: Optional[str] = None) -> None:
        op = self._op("edit-config", target=target)
        if default_operation:
            ET.SubElement(op, _q("default-operation")).text = default_operation
        if test_option:
            ET.SubElement(op, _q("test-option")).text = test_option
        op.append(config)
        self._rpc(op)

    def validate(self, source: str = "candidate") -> None:
        self._rpc(self._op("validate", source=source))

    def commit(self, confirmed: bool = False, timeout: Optional[int] = None) -> None:
        op = self._op("commit")
        if confirmed:
            ET.SubElement(op, _q("confirmed"))
            if timeout is not None:
                ET.SubElement(op, _q("confirm-timeout")).text = str(timeout)
        self._rpc(op)

    def cancel_commit(self) -> None:
        self._rpc(self._op("cancel-commit"))

    def discard_changes(self) -> None:
        self._rpc(self._op("discard-changes"))

    def lock(self, target: str) -> None:
        self._rpc(self._op("lock", target=target))

    def unlock(self, target: str) -> None:
        self._rpc(self._op("unlock", target=target))

    def close(self) -> None:
        if not self.closed:
            self._rpc(self._op("close-session"))
            self.closed = True

