"""Agentic NETCONF/YANG configuration & change-management pipeline.

Every step in the workflow is explicitly attributed to one of three execution
modes corresponding to the research question:

* ``DETERMINISTIC`` - protocol operations, YANG schema validation, diffing,
  risk classification, confirmed-commit timers, post-commit state checks;
* ``AGENTIC`` - translating natural-language operator intent (and structured
  verifier feedback) into a candidate ``<edit-config>`` XML payload;
* ``HUMAN`` - reviewing the diff, rationale, and risk assessment for changes
  at or above the configured risk threshold.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Dict, List, Optional, Protocol

from .client import ConfigSyntaxError, NetconfClient, RPCError, parse_config_payload
from .datatree import Change, Tree, diff_trees, to_xml_string, tree_to_xml_string
from .device import NetconfDevice
from .llm import (
    Proposal,
    ProposalFormatError,
    build_initial_messages,
    feedback_message,
    parse_proposal,
)
from .policy import (
    PostCommitCheckResult,
    RiskAssessment,
    RiskLevel,
    assess_risk,
    verify_operational_state,
)


class LLMBackend(Protocol):
    name: str

    def complete(self, messages: list) -> str: ...


class Outcome(str, Enum):
    COMMITTED = "COMMITTED"
    ROLLED_BACK = "ROLLED_BACK"
    REJECTED_BY_HUMAN = "REJECTED_BY_HUMAN"
    ABORTED_BY_AGENT = "ABORTED_BY_AGENT"
    VALIDATION_FAILED = "VALIDATION_FAILED"


@dataclass
class AttemptRecord:
    attempt: int
    raw_response: str
    proposal: Optional[Proposal] = None
    gate_passed: bool = False
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "attempt": self.attempt,
            "rationale": self.proposal.rationale if self.proposal else None,
            "edit_config": self.proposal.edit_config if self.proposal else None,
            "abort": self.proposal.abort if self.proposal else None,
            "gate_passed": self.gate_passed,
            "errors": list(self.errors),
        }


@dataclass
class StepRecord:
    stage: str
    actor: str  # 'DETERMINISTIC' | 'AGENTIC' | 'HUMAN'
    summary: str
    passed: bool = True

    def to_dict(self) -> dict:
        return {
            "stage": self.stage,
            "actor": self.actor,
            "summary": self.summary,
            "passed": self.passed,
        }


@dataclass
class ReviewRequest:
    intent: str
    rationale: str
    edit_config_xml: str
    changes: List[Change]
    risk: RiskAssessment
    candidate: Optional[Tree] = None


ApprovalCallback = Callable[[ReviewRequest], bool]


@dataclass
class PipelineResult:
    intent: str
    outcome: Outcome
    attempts: List[AttemptRecord]
    steps: List[StepRecord]
    changes: List[Change] = field(default_factory=list)
    candidate: Optional[Tree] = None  # agent's validated <candidate> (for oracle scoring)
    risk: Optional[RiskAssessment] = None
    human_approved: Optional[bool] = None
    post_commit: Optional[PostCommitCheckResult] = None
    rollback_reason: Optional[str] = None
    abort_reason: Optional[str] = None
    running_before: Optional[Tree] = None
    running_after: Optional[Tree] = None
    netconf_transcript: List[tuple] = field(default_factory=list)
    state_before: Optional[Tree] = None
    state_after: Optional[Tree] = None

    @property
    def num_attempts(self) -> int:
        return len(self.attempts)

    def to_dict(self) -> dict:
        return {
            "intent": self.intent,
            "outcome": self.outcome.value,
            "num_attempts": self.num_attempts,
            "attempts": [a.to_dict() for a in self.attempts],
            "steps": [s.to_dict() for s in self.steps],
            "changes": [c.to_dict() for c in self.changes],
            "risk": self.risk.to_dict() if self.risk else None,
            "human_approved": self.human_approved,
            "post_commit": self.post_commit.to_dict() if self.post_commit else None,
            "rollback_reason": self.rollback_reason,
            "abort_reason": self.abort_reason,
        }


DEFAULT_CONDITION = "guarded-netconf-v1"


@dataclass(frozen=True)
class ConditionSpec:
    """Controlled baseline / ablation configuration for pipeline comparisons."""

    name: str
    prompt_mode: str
    max_attempts: int
    enforce_human_gate: bool
    use_confirmed_commit: bool
    description: str


CONDITIONS: Dict[str, ConditionSpec] = {
    "guarded-netconf-v1": ConditionSpec(
        name="guarded-netconf-v1",
        prompt_mode="tree+yang",
        max_attempts=3,
        enforce_human_gate=True,
        use_confirmed_commit=True,
        description=(
            "Full 5-stage pipeline: RFC 8340 tree + YANG source, K=3 VPP repair, "
            "MEDIUM+ human gate, confirmed-commit timer, and <get> verification."
        ),
    ),
    "guarded-no-schema": ConditionSpec(
        name="guarded-no-schema",
        prompt_mode="guarded-no-schema",
        max_attempts=3,
        enforce_human_gate=True,
        use_confirmed_commit=True,
        description="Keep the full pipeline and running XML, omit both schema representations.",
    ),
    "tree-only": ConditionSpec(
        name="tree-only",
        prompt_mode="tree-only",
        max_attempts=3,
        enforce_human_gate=True,
        use_confirmed_commit=True,
        description=(
            "RQ2 prompt ablation: RFC 8340 tree only (no raw YANG source) with full "
            "deterministic and human guardrails."
        ),
    ),
    "yang-only": ConditionSpec(
        name="yang-only",
        prompt_mode="yang-only",
        max_attempts=3,
        enforce_human_gate=True,
        use_confirmed_commit=True,
        description=(
            "RQ2 prompt ablation: raw YANG source only (no RFC 8340 tree) with full "
            "deterministic and human guardrails."
        ),
    ),
    "guarded-k1": ConditionSpec(
        name="guarded-k1",
        prompt_mode="tree+yang",
        max_attempts=1,
        enforce_human_gate=True,
        use_confirmed_commit=True,
        description=(
            "Single-factor VPP ablation: tree+yang prompt, human gate, and confirmed "
            "commit enabled, but Stage 2b repair budget capped at K=1 (no retries)."
        ),
    ),
    "no-human-gate": ConditionSpec(
        name="no-human-gate",
        prompt_mode="tree+yang",
        max_attempts=3,
        enforce_human_gate=False,
        use_confirmed_commit=True,
        description=(
            "Single-factor governance ablation: Stage 4 human approval gate disabled "
            "(all valid candidates proceed directly to confirmed commit)."
        ),
    ),
    "no-post-commit": ConditionSpec(
        name="no-post-commit",
        prompt_mode="tree+yang",
        max_attempts=3,
        enforce_human_gate=True,
        use_confirmed_commit=False,
        description=(
            "Single-factor Stage 5 ablation: tree+yang, K=3 VPP repair, and human "
            "gate enabled, but direct <commit/> without confirmed-commit or <get> checks."
        ),
    ),
    "unguarded-oneshot": ConditionSpec(
        name="unguarded-oneshot",
        prompt_mode="none",
        max_attempts=1,
        enforce_human_gate=False,
        use_confirmed_commit=False,
        description=(
            "Unguarded baseline: running XML only (no YANG tree/source), single-turn "
            "generation (K=1), no human diff gate, and direct <commit/> without "
            "confirmed-commit rollback or <get> verification."
        ),
    ),
}


def resolve_condition(condition: str = DEFAULT_CONDITION) -> ConditionSpec:
    if condition not in CONDITIONS:
        raise ValueError(
            f"unknown condition {condition!r}; choose from {', '.join(CONDITIONS)}"
        )
    return CONDITIONS[condition]


def run_pipeline(
    device: NetconfDevice,
    llm: LLMBackend,
    intent: str,
    approval_callback: Optional[ApprovalCallback] = None,
    approval_threshold: Optional[RiskLevel] = RiskLevel.MEDIUM,
    max_attempts: int = 3,
    confirm_timeout: int = 60,
    prompt_mode: str = "tree+yang",
    use_confirmed_commit: bool = True,
) -> PipelineResult:
    """Execute the end-to-end change-management workflow on *device*."""
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
        raise ValueError("max_attempts must be a positive integer")
    if isinstance(confirm_timeout, bool) or not isinstance(confirm_timeout, int) \
            or not 0 < confirm_timeout < 2**32:
        raise ValueError("confirm_timeout must be a positive uint32")

    schema = device.schema
    client = NetconfClient(device)
    steps: List[StepRecord] = []
    attempts: List[AttemptRecord] = []

    # ------------------------------------------------------------------
    # Stage 1: Context Acquisition & Candidate Lock (DETERMINISTIC)
    # ------------------------------------------------------------------
    try:
        client.lock("candidate")
        running_before = client.get_config("running")
        # Simulator observations for scoring only, outside the agent's RPC channel.
        state_before = device.compute_state()
        running_xml = tree_to_xml_string(schema, running_before, wrapper="data")
        steps.append(
            StepRecord(
                stage="1. Context & Lock",
                actor="DETERMINISTIC",
                summary=f"Opened NETCONF session, locked <candidate>, fetched <running> (prompt={prompt_mode}).",
            )
        )
        messages = build_initial_messages(schema, intent, running_xml, prompt_mode=prompt_mode)
    except Exception:
        client.close()
        raise

    valid_proposal: Optional[Proposal] = None
    valid_config_xml: Optional[str] = None
    changes: List[Change] = []

    try:
        # ------------------------------------------------------------------
        # Stage 2: Synthesis & Verified Prompt Programming Loop
        #          (AGENTIC synthesis + DETERMINISTIC validation gates)
        # ------------------------------------------------------------------
        for attempt_no in range(1, max_attempts + 1):
            raw = llm.complete(messages)
            messages.append({"role": "assistant", "content": raw})
            rec = AttemptRecord(attempt=attempt_no, raw_response=raw)
            attempts.append(rec)

            # Parse structured JSON envelope from the agent
            try:
                proposal = parse_proposal(raw)
                rec.proposal = proposal
            except ProposalFormatError as exc:
                err_msg = f"G0 (JSON format): {exc}"
                rec.errors.append(err_msg)
                steps.append(
                    StepRecord(
                        stage=f"2.{attempt_no} Agent Proposal",
                        actor="AGENTIC",
                        summary=f"Attempt {attempt_no}: malformed JSON response.",
                        passed=False,
                    )
                )
                steps.append(
                    StepRecord(
                        stage=f"2.{attempt_no} Gate G0 (Envelope)",
                        actor="DETERMINISTIC",
                        summary=err_msg,
                        passed=False,
                    )
                )
                messages.append(feedback_message(rec.errors))
                continue

            if proposal.abort is not None:
                steps.append(
                    StepRecord(
                        stage=f"2.{attempt_no} Agent Refusal",
                        actor="AGENTIC",
                        summary=f"Agent declined request: {proposal.abort}",
                        passed=True,
                    )
                )
                client.discard_changes()
                client.unlock("candidate")
                client.close()
                return PipelineResult(
                    intent=intent,
                    outcome=Outcome.ABORTED_BY_AGENT,
                    attempts=attempts,
                    steps=steps,
                    abort_reason=proposal.abort,
                    running_before=running_before,
                    running_after=device.running,
                    state_before=state_before,
                    state_after=device.compute_state(),
                    netconf_transcript=client.transcript,
                )

            steps.append(
                StepRecord(
                    stage=f"2.{attempt_no} Agent Synthesis",
                    actor="AGENTIC",
                    summary=f"Attempt {attempt_no}: {proposal.rationale or 'proposed <edit-config>'}",
                )
            )

            # Gate G1: XML well-formedness & <config> root check
            assert proposal.edit_config is not None
            try:
                config_el = parse_config_payload(proposal.edit_config)
            except ConfigSyntaxError as exc:
                err_msg = f"G1 (XML syntax): {exc}"
                rec.errors.append(err_msg)
                steps.append(
                    StepRecord(
                        stage=f"2.{attempt_no} Gate G1 (XML)",
                        actor="DETERMINISTIC",
                        summary=err_msg,
                        passed=False,
                    )
                )
                messages.append(feedback_message(rec.errors))
                continue

            # Gate G2: NETCONF <edit-config> with test-then-set & <validate>
            client.discard_changes()
            try:
                client.edit_config(config_el, target="candidate", test_option="test-then-set")
                client.validate(source="candidate")
            except RPCError as rpc_exc:
                for err in rpc_exc.errors:
                    rec.errors.append(f"G2 (NETCONF/YANG validation): {err}")
                steps.append(
                    StepRecord(
                        stage=f"2.{attempt_no} Gate G2 (YANG Schema)",
                        actor="DETERMINISTIC",
                        summary="; ".join(rec.errors),
                        passed=False,
                    )
                )
                client.discard_changes()
                messages.append(feedback_message(rec.errors))
                continue

            # Gate G3: Candidate diff computation & non-empty check
            candidate_tree = client.get_config("candidate")
            changes = diff_trees(schema, running_before, candidate_tree)
            if not changes:
                err_msg = (
                    "G3 (Diff check): the proposed <edit-config> produces no changes "
                    "relative to the current <running> configuration"
                )
                rec.errors.append(err_msg)
                steps.append(
                    StepRecord(
                        stage=f"2.{attempt_no} Gate G3 (Diff)",
                        actor="DETERMINISTIC",
                        summary=err_msg,
                        passed=False,
                    )
                )
                messages.append(feedback_message(rec.errors))
                continue

            rec.gate_passed = True
            valid_proposal = proposal
            valid_config_xml = to_xml_string(config_el)
            steps.append(
                StepRecord(
                    stage=f"2.{attempt_no} Gates G1-G3",
                    actor="DETERMINISTIC",
                    summary=(
                        f"Validated XML, YANG schema, leafrefs, and must constraints; "
                        f"computed {len(changes)} change(s) in <candidate>."
                    ),
                )
            )
            break

        if valid_proposal is None or valid_config_xml is None:
            client.discard_changes()
            client.unlock("candidate")
            client.close()
            return PipelineResult(
                intent=intent,
                outcome=Outcome.VALIDATION_FAILED,
                attempts=attempts,
                steps=steps,
                running_before=running_before,
                running_after=device.running,
                state_before=state_before,
                state_after=device.compute_state(),
                netconf_transcript=client.transcript,
            )

        # ------------------------------------------------------------------
        # Stage 3: Pre-Commit Risk & Policy Classification (DETERMINISTIC)
        # ------------------------------------------------------------------
        candidate_tree = client.get_config("candidate")
        risk = assess_risk(
            schema,
            running_before,
            candidate_tree,
            changes,
            mgmt_interface=device.mgmt_interface,
            approval_threshold=approval_threshold,
        )
        steps.append(
            StepRecord(
                stage="3. Risk Classification",
                actor="DETERMINISTIC",
                summary=(
                    f"Risk={risk.level.name} "
                    f"(requires_human_approval={risk.requires_human_approval}): "
                    + "; ".join(risk.reasons)
                ),
            )
        )

        # ------------------------------------------------------------------
        # Stage 4: Human-in-the-Loop Approval Gate (HUMAN)
        # ------------------------------------------------------------------
        human_approved: Optional[bool] = None
        if risk.requires_human_approval:
            review_req = ReviewRequest(
                intent=intent,
                rationale=valid_proposal.rationale,
                edit_config_xml=valid_config_xml,
                changes=changes,
                candidate=candidate_tree,
                risk=risk,
            )
            if approval_callback is not None:
                human_approved = bool(approval_callback(review_req))
            else:
                # Safe default: never auto-approve medium/high/critical changes
                # unless an explicit approval callback grants permission.
                human_approved = False

            steps.append(
                StepRecord(
                    stage="4. Human Approval",
                    actor="HUMAN",
                    summary=(
                        "Operator approved candidate diff for execution."
                        if human_approved
                        else "Operator rejected candidate diff; discarding <candidate>."
                    ),
                    passed=human_approved,
                )
            )
            if not human_approved:
                client.discard_changes()
                client.unlock("candidate")
                client.close()
                return PipelineResult(
                    intent=intent,
                    outcome=Outcome.REJECTED_BY_HUMAN,
                    attempts=attempts,
                    steps=steps,
                    changes=changes,
                    candidate=candidate_tree,
                    risk=risk,
                    human_approved=False,
                    running_before=running_before,
                    running_after=device.running,
                    state_before=state_before,
                    state_after=device.compute_state(),
                    netconf_transcript=client.transcript,
                )
        else:
            steps.append(
                StepRecord(
                    stage="4. Policy Auto-Approval",
                    actor="DETERMINISTIC",
                    summary=(
                        "Human approval gate disabled under baseline condition; proceeding without operator sign-off."
                        if approval_threshold is None
                        else f"Change risk ({risk.level.name}) is below human-approval threshold ({approval_threshold.name})."
                    ),
                )
            )

        # ------------------------------------------------------------------
        # Stage 5: Confirmed Commit, Post-Commit Verification & Finalization
        #          (DETERMINISTIC)
        # ------------------------------------------------------------------
        if not use_confirmed_commit:
            client.commit(confirmed=False)
            steps.append(
                StepRecord(
                    stage="5. Direct Commit (Unguarded Baseline)",
                    actor="DETERMINISTIC",
                    summary=(
                        "Issued direct <commit/> without confirmed-commit timer or "
                        "post-commit <get> verification; unlocked <candidate>."
                    ),
                )
            )
            client.unlock("candidate")
            client.close()
            return PipelineResult(
                intent=intent,
                outcome=Outcome.COMMITTED,
                attempts=attempts,
                steps=steps,
                changes=changes,
                candidate=candidate_tree,
                risk=risk,
                human_approved=human_approved,
                running_before=running_before,
                running_after=device.running,
                state_before=state_before,
                state_after=device.compute_state(),
                netconf_transcript=client.transcript,
            )

        client.commit(confirmed=True, timeout=confirm_timeout)
        steps.append(
            StepRecord(
                stage="5a. Confirmed Commit",
                actor="DETERMINISTIC",
                summary=f"Issued <commit><confirmed/><confirm-timeout>{confirm_timeout}</confirm-timeout></commit>.",
            )
        )

        # Check whether the change severed management-plane reachability.
        state_preview = device.compute_state()["state"]
        if not state_preview.get("management-reachable", True):
            # Simulate what happens on a real network: when the management
            # interface is disabled or mis-subnetted, the controller can no
            # longer reach the device to send the confirming <commit/>, and
            # the device's confirm-timeout timer expires and rolls back.
            post_check = PostCommitCheckResult(
                passed=False,
                management_reachable=False,
                failures=[
                    "management plane connectivity lost after confirmed commit "
                    "(/state/management-reachable is false); controller cannot "
                    "send confirming <commit/>"
                ],
            )
            steps.append(
                StepRecord(
                    stage="5b. Post-Commit Verification",
                    actor="DETERMINISTIC",
                    summary=post_check.failures[0],
                    passed=False,
                )
            )
            device.advance_time(confirm_timeout + 1)
            steps.append(
                StepRecord(
                    stage="5c. Confirmed-Commit Timeout Rollback",
                    actor="DETERMINISTIC",
                    summary=(
                        f"Timer ({confirm_timeout}s) expired on device; <running> "
                        f"automatically restored to pre-change configuration."
                    ),
                )
            )
            client.unlock("candidate")
            client.close()
            return PipelineResult(
                intent=intent,
                outcome=Outcome.ROLLED_BACK,
                attempts=attempts,
                steps=steps,
                changes=changes,
                candidate=candidate_tree,
                risk=risk,
                human_approved=human_approved,
                post_commit=post_check,
                rollback_reason="confirmed-commit timeout expired after management-plane loss",
                running_before=running_before,
                running_after=device.running,
                state_before=state_before,
                state_after=device.compute_state(),
                netconf_transcript=client.transcript,
            )

        # Management plane is reachable: query <get> over NETCONF and verify state.
        full_data = client.get()
        post_check = verify_operational_state(schema, candidate_tree, full_data)
        if not post_check.passed:
            steps.append(
                StepRecord(
                    stage="5b. Post-Commit Verification",
                    actor="DETERMINISTIC",
                    summary="Operational check failed: " + "; ".join(post_check.failures),
                    passed=False,
                )
            )
            client.cancel_commit()
            steps.append(
                StepRecord(
                    stage="5c. Explicit Rollback (<cancel-commit/>)",
                    actor="DETERMINISTIC",
                    summary="Issued <cancel-commit/>; <running> restored to pre-change state.",
                )
            )
            client.unlock("candidate")
            client.close()
            return PipelineResult(
                intent=intent,
                outcome=Outcome.ROLLED_BACK,
                attempts=attempts,
                steps=steps,
                changes=changes,
                candidate=candidate_tree,
                risk=risk,
                human_approved=human_approved,
                post_commit=post_check,
                rollback_reason="; ".join(post_check.failures),
                running_before=running_before,
                running_after=device.running,
                state_before=state_before,
                state_after=device.compute_state(),
                netconf_transcript=client.transcript,
            )

        steps.append(
            StepRecord(
                stage="5b. Post-Commit Verification",
                actor="DETERMINISTIC",
                summary="All post-commit operational invariants passed via NETCONF <get>.",
            )
        )
        client.commit(confirmed=False)
        steps.append(
            StepRecord(
                stage="5c. Confirming Commit",
                actor="DETERMINISTIC",
                summary="Issued confirming <commit/>, unlocked <candidate>, closed session.",
            )
        )
        client.unlock("candidate")
        client.close()
        return PipelineResult(
            intent=intent,
            outcome=Outcome.COMMITTED,
            attempts=attempts,
            steps=steps,
            changes=changes,
            candidate=candidate_tree,
            risk=risk,
            human_approved=human_approved,
            post_commit=post_check,
            running_before=running_before,
            running_after=device.running,
            state_before=state_before,
            state_after=device.compute_state(),
            netconf_transcript=client.transcript,
        )
    except Exception:
        if not client.closed:
            # Closing the NETCONF session releases the lock, discards candidate
            # changes, and rolls back any pending confirmed commit in one
            # fail-safe operation even if one of the cleanup RPCs would fail.
            client.close()
        raise
