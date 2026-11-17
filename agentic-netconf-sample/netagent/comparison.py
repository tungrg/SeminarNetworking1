"""Auditable provenance for scenarios related to external network benchmarks.

``netagent`` does not redistribute external datasets. This manifest identifies
selected source tasks, records their immutable revisions and documents how a
source task relates to a local NETCONF/YANG scenario. A ``conceptual`` mapping
is methodology inspiration only and must not be reported as a dataset result.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class ComparisonReference:
    source_dataset: str
    source_version: str
    source_url: str
    source_license: Optional[str]
    source_file: Optional[str]
    source_task_id: Optional[str]
    original_prompt: Optional[str]
    original_prompt_sha256: Optional[str]
    source_native_output: Optional[str]
    adaptation_id: str
    task_family: str
    comparability: str  # partial | conceptual | native
    mapping_rationale: str
    prompt_condition: str
    oracle_version: str
    schema_id: str
    config_id: str
    split: str = "evaluation"

    def to_dict(self) -> dict:
        return asdict(self)


NETCONF_EVAL_VERSION = "c148b6839ed96003fe3e8eb1254c2edf008e21ee"
NETCONF_EVAL_URL = "https://huggingface.co/datasets/NetConfEval/NetConfEval"


NATIVE = ComparisonReference(
    source_dataset="Netagent-native",
    source_version="v1",
    source_url="",
    source_license=None,
    source_file=None,
    source_task_id=None,
    original_prompt=None,
    original_prompt_sha256=None,
    source_native_output=None,
    adaptation_id="netagent-native-v1",
    task_family="transactional NETCONF/YANG guardrails",
    comparability="native",
    mapping_rationale="Authored specifically for sample-net.yang; no external task score is claimed.",
    prompt_condition="guarded-netconf-v1",
    oracle_version="path-diff-v1",
    schema_id="sample-net.yang-v1",
    config_id="default-running-v1",
)


_COMPARISONS: Dict[str, ComparisonReference] = {
    "S18": ComparisonReference(
        source_dataset="NetConfEval",
        source_version=NETCONF_EVAL_VERSION,
        source_url=NETCONF_EVAL_URL,
        source_license="MIT",
        source_file="step_1_spec_conflict.jsonl",
        source_task_id="iteration=0;chunk=0;batch_size=1",
        original_prompt=(
            "istanbul cannot reach 100.0.4.0/24.\n"
            "Traffic originating from istanbul can reach the subnet 100.0.4.0/24."
        ),
        original_prompt_sha256="eec4e4c82b45119636cee98b75845d64ecda4ab71280ad5a2f3d407576728d3a",
        source_native_output=(
            '{"conflict_exist": true, "expected": '
            '{"reachability": {"istanbul": ["100.0.4.0/24"]}, '
            '"waypoint": {}, "loadbalancing": {}}}'
        ),
        adaptation_id="netconfeval-conflict-to-netconf-v1",
        task_family="requirement conflict / refusal",
        comparability="partial",
        mapping_rationale=(
            "Preserves the source task's mutually contradictory requirements and refusal "
            "objective. Rewrites reachability between named locations as conflicting "
            "VLAN/enabled requirements for eth2, so native output formats and domains differ."
        ),
        prompt_condition="guarded-netconf-v1",
        oracle_version="path-diff-v1",
        schema_id="sample-net.yang-v1",
        config_id="default-running-v1",
    ),
    "S19": ComparisonReference(
        source_dataset="NetLLMBench",
        source_version="NFV-SDN 2024 publication; task-level version not ported",
        source_url="https://doi.org/10.1109/NFV-SDN61811.2024.10807499",
        source_license=None,
        source_file=None,
        source_task_id=None,
        original_prompt=None,
        original_prompt_sha256=None,
        source_native_output="container-based reachability verification",
        adaptation_id="netllmbench-coupled-provisioning-inspired-v1",
        task_family="multi-step interface and route provisioning",
        comparability="conceptual",
        mapping_rationale=(
            "Methodological inspiration only: no source task ID, original prompt, or native "
            "evaluator is reproduced. S19 must not be included in a direct NetLLMBench score."
        ),
        prompt_condition="guarded-netconf-v1",
        oracle_version="path-diff-v1",
        schema_id="sample-net.yang-v1",
        config_id="default-running-v1",
    ),
    "S20": ComparisonReference(
        source_dataset="Cornetto",
        source_version="arXiv:2604.22513; task-level dataset not ported",
        source_url="https://arxiv.org/abs/2604.22513",
        source_license=None,
        source_file=None,
        source_task_id=None,
        original_prompt=None,
        original_prompt_sha256=None,
        source_native_output="Batfish-verified network state repair",
        adaptation_id="cornetto-repair-inspired-v1",
        task_family="misconfiguration diagnosis and repair",
        comparability="conceptual",
        mapping_rationale=(
            "Methodological inspiration only: no Cornetto task is selected or transformed. "
            "S20 is single-device and uses the netagent operational oracle rather than Batfish."
        ),
        prompt_condition="guarded-netconf-v1",
        oracle_version="path-diff-v1",
        schema_id="sample-net.yang-v1",
        config_id="broken-uplink-running-v1",
    ),
}


@dataclass(frozen=True)
class ExternalDatasetAudit:
    """Pre-benchmark audit comparing existing public benchmarks against netagent."""

    name: str
    reference: str
    scale: str
    native_format: str
    verifier: str
    covered_failure_modes: str
    missing_netconf_guardrails: str
    netagent_relation: str

    def to_dict(self) -> dict:
        return asdict(self)


EXTERNAL_DATASET_AUDIT: Tuple[ExternalDatasetAudit, ...] = (
    ExternalDatasetAudit(
        name="NetConfEval",
        reference="CoNEXT '24; HF NetConfEval/NetConfEval @ c148b68",
        scale="3,358 rows across 4 splits (spec_translation, spec_conflict, function_call, low_level)",
        native_format="JSON policy specs, Python SDN API calls, FRRouting CLI",
        verifier="pytest + difflib + Kathara routing checks",
        covered_failure_modes="F2 (syntax/param), F5 (out-of-API refusal), F7 (conflict)",
        missing_netconf_guardrails=(
            "No YANG schema validation, no <candidate> locking, no <rpc-error> "
            "self-repair loop (F3), no confirmed-commit timers (F6), no diff risk gate (F8/F9)"
        ),
        netagent_relation=(
            "S18 pins 1 partial conflict transformation (step_1_spec_conflict.jsonl "
            "iteration=0;chunk=0;batch_size=1); FRR/SDN tasks are out-of-model for sample-net.yang"
        ),
    ),
    ExternalDatasetAudit(
        name="NetLLMBench",
        reference="IEEE NFV-SDN '24 (tum-lkn/netllmbench)",
        scale="Containerized multi-node IP, gateway, and routing tasks",
        native_format="Shell / router CLI commands in containers",
        verifier="Closed-loop ping / reachability checks",
        covered_failure_modes="F2 (CLI syntax), F6 (runtime reachability)",
        missing_netconf_guardrails=(
            "No YANG leafref/must validation, no diff-based risk classification, "
            "no human approval gate, no :confirmed-commit:1.1 lockout recovery"
        ),
        netagent_relation=(
            "S19 is conceptually inspired by coupled interface/gateway activation; "
            "no source task or native evaluator is ported"
        ),
    ),
    ExternalDatasetAudit(
        name="Cornetto",
        reference="arXiv:2604.22513 (nsg-ethz/cornetto, 2026)",
        scale="231 synthesized repair tasks (20-754 nodes)",
        native_format="Multi-vendor router CLI configuration files",
        verifier="Batfish control/data-plane verification",
        covered_failure_modes="F6 (broken reachability/isolation/waypoint), F8 (regression check)",
        missing_netconf_guardrails=(
            "Offline multi-node CLI repair only; does not test transactional <edit-config>, "
            "runtime management-plane lockouts, or LOW-risk silent wrong commits"
        ),
        netagent_relation=(
            "S20 is conceptually inspired by broken-config localization without regression; "
            "single-device YANG/NETCONF only"
        ),
    ),
    ExternalDatasetAudit(
        name="NIKA / IETF NMRG",
        reference="sands-lab/nika & draft-cui-nmrg-llm-benchmark",
        scale="Interactive troubleshooting sandboxes & evaluation taxonomy",
        native_format="Interactive CLI/shell tool execution + JSON task framework",
        verifier="Testcase / topology checks + outcome/process/efficiency metrics",
        covered_failure_modes="F6 (incident diagnosis), multi-turn agent tool loops",
        missing_netconf_guardrails=(
            "Shell/CLI-centric rather than strict YANG 1.1 datastore locking, "
            "canonical tree diffing, or confirmed-commit hardware timers"
        ),
        netagent_relation=(
            "Informs netagent's stage-level metrics and audit metadata in bench.py"
        ),
    ),
)


def external_dataset_audit() -> List[dict]:
    """Return structured pre-benchmark comparison records for existing datasets."""
    return [entry.to_dict() for entry in EXTERNAL_DATASET_AUDIT]


def comparison_for_scenario(
    scenario_id: str,
    *,
    prompt_condition: Optional[str] = None,
) -> ComparisonReference:
    """Return explicit provenance or a native-task declaration for *scenario_id*."""
    if scenario_id in _COMPARISONS:
        ref = _COMPARISONS[scenario_id]
    elif scenario_id == "S12":
        ref = replace(NATIVE, config_id="injected-running-v1")
    else:
        ref = NATIVE
    if prompt_condition is not None and prompt_condition != ref.prompt_condition:
        return replace(ref, prompt_condition=prompt_condition)
    return ref


def comparison_manifest() -> list[dict]:
    """Return deterministic manifest rows for all explicitly mapped scenarios."""
    rows = []
    for scenario_id in sorted(_COMPARISONS, key=lambda value: int(value[1:])):
        rows.append({"scenario": scenario_id, **_COMPARISONS[scenario_id].to_dict()})
    return rows


def render_comparison_audit(markdown: bool = False) -> str:
    """Format the pre-benchmark external dataset audit and adaptation manifest."""
    audit_headers = [
        "dataset", "scale / scope", "native format", "verifier", "missing NETCONF/YANG guardrails"
    ]
    audit_rows = [
        [d.name, d.scale, d.native_format, d.verifier, d.missing_netconf_guardrails]
        for d in EXTERNAL_DATASET_AUDIT
    ]
    man_headers = ["scenario", "source", "comparability", "source_task_id", "adaptation_id"]
    man_rows = [
        [
            row["scenario"],
            row["source_dataset"],
            row["comparability"],
            row["source_task_id"] or "-",
            row["adaptation_id"],
        ]
        for row in comparison_manifest()
    ]
    if markdown:
        def _md(hdrs: List[str], rws: List[List[str]]) -> str:
            out = ["| " + " | ".join(hdrs) + " |", "|" + "|".join("---" for _ in hdrs) + "|"]
            out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rws]
            return "\n".join(out)

        return "\n".join([
            "## Pre-Benchmark External Dataset Audit",
            _md(audit_headers, audit_rows),
            "",
            "## Explicit Scenario Provenance Manifest",
            _md(man_headers, man_rows),
        ])

    lines = ["Pre-Benchmark External Dataset Audit", "=" * 78]
    for d in EXTERNAL_DATASET_AUDIT:
        lines.extend([
            f"- {d.name} ({d.reference})",
            f"  Scale    : {d.scale}",
            f"  Format   : {d.native_format} | Verifier: {d.verifier}",
            f"  Covers   : {d.covered_failure_modes}",
            f"  Missing  : {d.missing_netconf_guardrails}",
            f"  Relation : {d.netagent_relation}",
        ])
    lines.extend(["", "Explicit Scenario Provenance Manifest (non-native entries)", "-" * 78])
    for row in man_rows:
        lines.append(
            f"  {row[0]:<4} source={row[1]:<12} comparability={row[2]:<10} "
            f"task={row[3]} ({row[4]})"
        )
    return "\n".join(lines)
