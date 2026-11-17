"""Deterministic risk classification and post-commit operational verification.

This module implements two deterministic safety gates in the change-management
pipeline:

1. **Pre-commit Risk & Policy Assessment** (:func:`assess_risk`): inspects the
   structured diff between ``<running>`` and ``<candidate>`` and assigns a
   risk level (:class:`RiskLevel`) together with human-readable reasons.
2. **Post-commit Operational Verification** (:func:`verify_operational_state`):
   inspects the ``/state`` tree returned by NETCONF ``<get>`` after a
   confirmed commit and checks that management reachability, interface
   operational status, and static-route next-hop activity hold.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import List, Optional

from .datatree import Change, Tree, effective
from .yang.schema import Schema


class RiskLevel(IntEnum):
    """Ordered risk severity for a candidate configuration change."""

    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4

    def __str__(self) -> str:
        return self.name


@dataclass
class RiskAssessment:
    level: RiskLevel
    reasons: List[str] = field(default_factory=list)
    requires_human_approval: bool = True

    def to_dict(self) -> dict:
        return {
            "level": self.level.name,
            "requires_human_approval": self.requires_human_approval,
            "reasons": list(self.reasons),
        }


def assess_risk(
    schema: Schema,
    running: Tree,
    candidate: Tree,
    changes: List[Change],
    mgmt_interface: str = "mgmt0",
    approval_threshold: Optional[RiskLevel] = RiskLevel.MEDIUM,
) -> RiskAssessment:
    """Deterministically classify the risk of *changes* from *running* to *candidate*."""
    level = RiskLevel.LOW
    reasons: List[str] = []

    def bump(new_level: RiskLevel, reason: str) -> None:
        nonlocal level
        if new_level > level:
            level = new_level
        if reason not in reasons:
            reasons.append(reason)

    for ch in changes:
        path = ch.path
        # 1. Any change touching the management interface is CRITICAL.
        if f"/interfaces/interface[name='{mgmt_interface}']" in path:
            bump(
                RiskLevel.CRITICAL,
                f"modifies management interface '{mgmt_interface}' ({ch})",
            )
            continue

        # 2. Deletions of whole list entries (interfaces, VLANs, static routes) are HIGH.
        if ch.is_entry and ch.op == "delete":
            bump(RiskLevel.HIGH, f"deletes configuration entry {path}")
            continue

        # 3. Static routing changes affect traffic forwarding -> HIGH.
        if path.startswith("/routing/static-route"):
            bump(RiskLevel.HIGH, f"alters routing table ({ch})")
            continue

        # 4. Disabling an interface or deleting/modifying IPv4 addressing -> HIGH.
        if path.endswith("/enabled") and ch.new is False:
            bump(RiskLevel.HIGH, f"administratively disables interface ({path})")
            continue
        if "/ipv4/" in path:
            bump(RiskLevel.HIGH, f"modifies interface IPv4 addressing ({ch})")
            continue

        # 5. Changing access-vlan or creating a new VLAN / interface -> MEDIUM.
        if path.endswith("/access-vlan"):
            bump(RiskLevel.MEDIUM, f"reassigns port access VLAN ({ch})")
            continue
        if path.startswith("/vlans/vlan"):
            bump(RiskLevel.MEDIUM, f"modifies VLAN database ({ch})")
            continue
        if path.endswith("/enabled") and ch.new is True:
            bump(RiskLevel.MEDIUM, f"enables interface ({path})")
            continue

        # 6. Description / MTU changes within schema bounds -> LOW.
        if path.endswith("/description") or path.endswith("/mtu"):
            bump(RiskLevel.LOW, f"updates non-disruptive interface attribute ({ch})")
            continue

        bump(RiskLevel.MEDIUM, f"configuration change ({ch})")

    if not reasons:
        reasons.append("no effective configuration changes")

    return RiskAssessment(
        level=level,
        reasons=reasons,
        requires_human_approval=(approval_threshold is not None and level >= approval_threshold),
    )


@dataclass
class PostCommitCheckResult:
    passed: bool
    management_reachable: bool
    failures: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "passed": self.passed,
            "management_reachable": self.management_reachable,
            "failures": list(self.failures),
        }


def verify_operational_state(
    schema: Schema,
    candidate: Tree,
    full_data: Tree,
) -> PostCommitCheckResult:
    """Verify operational invariants on the ``<get>`` response *full_data*.

    Checked invariants:
    1. ``/state/management-reachable`` must be ``True``.
    2. Every interface that is administratively enabled in *candidate* must
       report ``oper-status == 'up'`` in ``/state/interface``.
    3. Every static route configured in *candidate* must report
       ``active == True`` in ``/state/static-route`` (i.e. its next-hop is
       reachable via a connected, operational interface subnet).
    """
    state = full_data.get("state", {})
    mgmt_ok = bool(state.get("management-reachable", False))
    failures: List[str] = []

    if not mgmt_ok:
        failures.append(
            "management plane is unreachable (/state/management-reachable is false)"
        )

    ifnode = schema.find("/interfaces/interface")
    cfg_ifaces = candidate.get("interfaces", {}).get("interface", {})
    oper_ifaces = state.get("interface", {})
    for name, entry in sorted(cfg_ifaces.items()):
        want_up = bool(effective(ifnode, entry, "enabled"))
        oper = oper_ifaces.get(name, {}).get("oper-status")
        if want_up and oper != "up":
            failures.append(
                f"interface '{name}' is administratively enabled but oper-status is {oper!r}"
            )

    cfg_routes = candidate.get("routing", {}).get("static-route", {})
    oper_routes = state.get("static-route", {})
    for prefix, r_entry in sorted(cfg_routes.items()):
        active = oper_routes.get(prefix, {}).get("active")
        if not active:
            nh = r_entry.get("next-hop", "?")
            failures.append(
                f"static route {prefix} via {nh} is inactive "
                f"(/state/static-route[prefix='{prefix}']/active is false: "
                f"next-hop is not in any connected operational subnet)"
            )

    return PostCommitCheckResult(
        passed=(len(failures) == 0),
        management_reachable=mgmt_ok,
        failures=failures,
    )

