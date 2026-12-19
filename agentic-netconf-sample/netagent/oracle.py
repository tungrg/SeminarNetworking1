"""Ground-truth oracles for scoring agent behaviour independently of the pipeline.

The deterministic gates (G0-G3, risk, post-commit) only check that a proposal
is *valid* and *safe*. They cannot check that it is *what the operator asked
for*. An :class:`Oracle` encodes the reference answer of a benchmark scenario
so that live LLM runs can be scored for intent fidelity:

* ``expect`` - acceptable agent behaviours: ``"change"`` (propose an edit)
  and/or ``"abort"`` (refuse / ask for clarification);
* ``required`` - instance paths (as produced by
  :func:`netagent.datatree.format_path`) that the candidate must contain with
  the given value, or :data:`ABSENT` if the node/entry must not exist;
* ``allowed`` - further path prefixes that may change without being counted as
  side effects (e.g. a dependency the agent legitimately has to touch).

Any other difference between ``<running>`` and the agent's ``<candidate>`` is
reported as a *side effect*.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

from .datatree import Change, Tree, diff_trees, format_path, iter_leaves
from .yang.schema import Schema

StatePredicate = Callable[[Schema, Tree, Tree], List[str]]
"""Callable returning failure messages when a candidate violates functional invariants."""


class _Absent:
    def __repr__(self) -> str:
        return "ABSENT"


ABSENT = _Absent()
"""Marker: the node (leaf or whole list entry) must not exist in the candidate."""

_KEY_RE = re.compile(r"\[[^\]]*\]")


@dataclass
class OracleVerdict:
    faithful: bool
    missing: List[str] = field(default_factory=list)       # required items not satisfied
    side_effects: List[str] = field(default_factory=list)  # unrequested changes

    def to_dict(self) -> dict:
        return {"faithful": self.faithful, "missing": list(self.missing),
                "side_effects": list(self.side_effects)}


@dataclass
class Oracle:
    expect: Sequence[str] = ("change",)          # subset of {"change", "abort"}
    required: Dict[str, object] = field(default_factory=dict)
    allowed: Sequence[str] = ()
    predicate: Optional[StatePredicate] = None
    acceptable_outcomes: Optional[Sequence[str]] = None
    note: str = ""                               # why this is the reference answer

    def resolved_acceptable_outcomes(self) -> tuple[str, ...]:
        """Explicit terminal pipeline outcomes that count as task success."""
        if self.acceptable_outcomes is not None:
            return tuple(self.acceptable_outcomes)
        out: List[str] = []
        if "change" in self.expect:
            out.append("COMMITTED")
        if "abort" in self.expect:
            out.append("ABORTED_BY_AGENT")
        return tuple(out)

    def behaviour_ok(self, behaviour: str) -> bool:
        """*behaviour* is ``change``, ``abort`` or ``invalid``."""
        return behaviour in self.expect

    # ------------------------------------------------------------------
    def evaluate(self, schema: Schema, before: Tree, candidate: Tree) -> OracleVerdict:
        """Compare the agent's candidate configuration with the reference answer."""
        if "change" not in self.expect:
            # Any change is unfaithful when the correct answer is to abort.
            changes = diff_trees(schema, before, candidate)
            return OracleVerdict(faithful=False, missing=["expected abort, got a change"],
                                 side_effects=[str(c) for c in changes])

        values = {format_path(schema, s): v for s, _n, v in iter_leaves(schema, candidate)}
        missing: List[str] = []
        for path, want in self.required.items():
            if want is ABSENT:
                if any(_covers(path, p) for p in values):
                    missing.append(f"{path} should be absent")
                continue
            got = values.get(path, _default_if_parent_exists(schema, values, path))
            if got != want:
                missing.append(f"{path} = {got!r}, expected {want!r}")

        if self.predicate is not None:
            missing.extend(self.predicate(schema, before, candidate))

        side: List[str] = []
        for ch in diff_trees(schema, before, candidate):
            if not self._is_covered(ch):
                side.append(str(ch))
        return OracleVerdict(faithful=not missing and not side, missing=missing, side_effects=side)

    def _is_covered(self, ch: Change) -> bool:
        for p in list(self.required) + list(self.allowed):
            if _covers(p, ch.path):
                return True
            # Creating a list entry is implied by any required leaf inside it.
            if ch.is_entry and ch.op == "create" and p.startswith(ch.path + "/"):
                return True
        return False


def _covers(prefix: str, path: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def _default_if_parent_exists(schema: Schema, values: Dict[str, object], path: str) -> Optional[object]:
    parent = path.rsplit("/", 1)[0]
    if not any(p.startswith(parent + "/") for p in values):
        return None
    try:
        return schema.find(_KEY_RE.sub("", path)).default
    except Exception:
        return None
