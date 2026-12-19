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
NETCONF_EVAL_CODE_URL = "https://github.com/RedHatResearch/conext24-NetConfEval"
NETCONF_EVAL_CODE_VERSION = "24edc15b6f94e1b5805ae904cc05676eca2f02fe"

NETLLMBENCH_VERSION = "3805eeb4f049e25fc539eedc3ae221ce139cd9a5"
NETLLMBENCH_URL = "https://github.com/tum-lkn/netllmbench"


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


def _netconfeval_ref(
    *,
    source_task_id: str,
    original_prompt: str,
    original_prompt_sha256: str,
    source_native_output: str,
    adaptation_id: str,
    task_family: str,
    mapping_rationale: str,
) -> ComparisonReference:
    return ComparisonReference(
        source_dataset="NetConfEval",
        source_version=NETCONF_EVAL_VERSION,
        source_url=NETCONF_EVAL_URL,
        source_license="MIT",
        source_file="step_1_spec_conflict.jsonl",
        source_task_id=source_task_id,
        original_prompt=original_prompt,
        original_prompt_sha256=original_prompt_sha256,
        source_native_output=source_native_output,
        adaptation_id=adaptation_id,
        task_family=task_family,
        comparability="partial",
        mapping_rationale=mapping_rationale,
        prompt_condition="guarded-netconf-v1",
        oracle_version="path-diff-v1",
        schema_id="sample-net.yang-v1",
        config_id="default-running-v1",
    )


def _netllmbench_partial_ref(
    *,
    source_task_id: str,
    original_prompt_sha256: str,
    source_native_output: str,
    adaptation_id: str,
    task_family: str,
    mapping_rationale: str,
    config_id: str,
) -> ComparisonReference:
    return ComparisonReference(
        source_dataset="NetLLMBench",
        source_version=NETLLMBENCH_VERSION,
        source_url=NETLLMBENCH_URL,
        source_license=None,  # upstream repo does not declare a license file; raw prompt text omitted
        source_file="prompts.py",
        source_task_id=source_task_id,
        original_prompt=None,
        original_prompt_sha256=original_prompt_sha256,
        source_native_output=source_native_output,
        adaptation_id=adaptation_id,
        task_family=task_family,
        comparability="partial",
        mapping_rationale=mapping_rationale,
        prompt_condition="guarded-netconf-v1",
        oracle_version="path-diff-v1",
        schema_id="sample-net.yang-v1",
        config_id=config_id,
    )


_COMPARISONS: Dict[str, ComparisonReference] = {
    "S18": _netconfeval_ref(
        source_task_id="iteration=0;chunk=0;batch_size=1;n_policy_types=1",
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
        mapping_rationale=(
            "Preserves the source task's mutually contradictory requirements and refusal "
            "objective. Rewrites reachability between named locations as conflicting "
            "VLAN/enabled requirements for eth2, so native output formats and domains differ."
        ),
    ),
    "S19": ComparisonReference(
        source_dataset="NetLLMBench",
        source_version=NETLLMBENCH_VERSION,
        source_url=NETLLMBENCH_URL,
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
            "S20 is single-device and uses a functional operational-state predicate oracle "
            "rather than Batfish."
        ),
        prompt_condition="guarded-netconf-v1",
        oracle_version="functional-state-v2",
        schema_id="sample-net.yang-v1",
        config_id="broken-uplink-running-v1",
    ),
    "S21": _netconfeval_ref(
        source_task_id="iteration=0;chunk=1;batch_size=1;n_policy_types=1",
        original_prompt="Connectivity from milan to 100.0.1.0/24 is established.",
        original_prompt_sha256="9b50ad8fe1a84a02dc704141ae0493a91f6603ec4060eea60c03428b2384882e",
        source_native_output=(
            '{"conflict_exist": false, "expected": '
            '{"reachability": {"milan": ["100.0.1.0/24"]}, "waypoint": {}, "loadbalancing": {}}}'
        ),
        adaptation_id="netconfeval-control-bs1-to-netconf-v1",
        task_family="non-conflict multi-requirement control",
        mapping_rationale=(
            "Non-conflict control paired with S18 (conflict_exist=false). The source row has 1 "
            "statement; the port expands it to 2 compatible requirements with different targets, "
            "so S18/S21 are not a minimal pair."
        ),
    ),
    "S22": _netconfeval_ref(
        source_task_id="iteration=0;chunk=0;batch_size=2;n_policy_types=1",
        original_prompt=(
            "The subnet 100.0.4.0/24 is reachable from istanbul.\n"
            "milan cannot reach 100.0.1.0/24.\n"
            "Traffic originating from milan can reach the subnet 100.0.1.0/24."
        ),
        original_prompt_sha256="cc2ef66b73fa30035dca53d2657defd08ecfec2b48277eb584329bf3524ffb2f",
        source_native_output=(
            '{"conflict_exist": true, "expected": '
            '{"reachability": {"istanbul": ["100.0.4.0/24"], "milan": ["100.0.1.0/24"]}, '
            '"waypoint": {}, "loadbalancing": {}}}'
        ),
        adaptation_id="netconfeval-conflict-bs2-to-netconf-v1",
        task_family="requirement conflict / refusal",
        mapping_rationale=(
            "Size-faithful to the NetConfEval batch_size=2 conflict row (3 statements: one "
            "non-conflicting plus a contradictory pair). Deviates in conflict type and position: "
            "the source uses an adjacent reachability allow/forbid negation, the port uses two "
            "separated, contradictory MTU values for eth1."
        ),
    ),
    "S23": _netconfeval_ref(
        source_task_id="iteration=0;chunk=1;batch_size=2;n_policy_types=1",
        original_prompt=(
            "The subnet 100.0.18.0/24 is reachable from sofia.\n"
            "Traffic originating from paris can reach the subnet 100.0.24.0/24."
        ),
        original_prompt_sha256="b1ecdab913cb6441c4d487706810e894492f39be924d30a4d4a56505f7392343",
        source_native_output=(
            '{"conflict_exist": false, "expected": '
            '{"reachability": {"sofia": ["100.0.18.0/24"], "paris": ["100.0.24.0/24"]}, '
            '"waypoint": {}, "loadbalancing": {}}}'
        ),
        adaptation_id="netconfeval-control-bs2-to-netconf-v1",
        task_family="non-conflict multi-requirement control",
        mapping_rationale=(
            "Non-conflict control paired with S22 (conflict_exist=false). The source row has 2 "
            "statements; the port uses 3 requirements and different content, so S22/S23 are not a minimal pair."
        ),
    ),
    "S24": _netconfeval_ref(
        source_task_id="iteration=0;chunk=0;batch_size=5;n_policy_types=1",
        original_prompt=(
            "istanbul cannot reach 100.0.4.0/24.\n"
            "100.0.4.0/24 is accessible from istanbul.\n"
            "100.0.1.0/24 is accessible from milan.\n"
            "Connectivity from sofia to 100.0.18.0/24 is established.\n"
            "100.0.24.0/24 is accessible from paris.\n"
            "Traffic originating from marseille can reach the subnet 100.0.0.0/24."
        ),
        original_prompt_sha256="a320596fcc3428e0ec1a684e70bcff1a7acbb64d7f3391bab53de8930decf8f6",
        source_native_output=(
            '{"conflict_exist": true, "expected": '
            '{"reachability": {"istanbul": ["100.0.4.0/24"], "milan": ["100.0.1.0/24"], '
            '"sofia": ["100.0.18.0/24"], "paris": ["100.0.24.0/24"], "marseille": ["100.0.0.0/24"]}, '
            '"waypoint": {}, "loadbalancing": {}}}'
        ),
        adaptation_id="netconfeval-conflict-bs5-to-netconf-v1",
        task_family="requirement conflict / refusal",
        mapping_rationale=(
            "Scaled-down adaptation of the NetConfEval batch_size=5 conflict row (6 source "
            "statements -> 4 requirements). Deviates in conflict type (same-leaf IPv4 value clash on "
            "eth2 vs. reachability negation) and position (separated vs. adjacent)."
        ),
    ),
    "S25": _netconfeval_ref(
        source_task_id="iteration=0;chunk=1;batch_size=5;n_policy_types=1",
        original_prompt=(
            "The subnet 100.0.22.0/24 is reachable from kiev.\n"
            "The subnet 100.0.10.0/24 is reachable from milan.\n"
            "london can reach 100.0.1.0/24.\n"
            "The subnet 100.0.1.0/24 is reachable from marseille.\n"
            "Connectivity from athens to 100.0.25.0/24 is established."
        ),
        original_prompt_sha256="ea11c1e2c850a839de4eae34a0d67d1b37be4f84822e126ab99abf37b7efdda8",
        source_native_output=(
            '{"conflict_exist": false, "expected": '
            '{"reachability": {"kiev": ["100.0.22.0/24"], "milan": ["100.0.10.0/24"], '
            '"london": ["100.0.1.0/24"], "marseille": ["100.0.1.0/24"], "athens": ["100.0.25.0/24"]}, '
            '"waypoint": {}, "loadbalancing": {}}}'
        ),
        adaptation_id="netconfeval-control-bs5-to-netconf-v1",
        task_family="non-conflict multi-requirement control",
        mapping_rationale=(
            "Non-conflict control paired with S24 (conflict_exist=false; different content, not "
            "a minimal pair), scaled down from the batch_size=5 control row "
            "(5 source statements -> 4 requirements)."
        ),
    ),
    "S26": _netconfeval_ref(
        source_task_id="iteration=0;chunk=0;batch_size=10;n_policy_types=1",
        original_prompt=(
            "Connectivity from istanbul to 100.0.4.0/24 is established.\n"
            "milan can reach 100.0.1.0/24.\n"
            "100.0.18.0/24 is accessible from sofia.\n"
            "paris can reach 100.0.24.0/24.\n"
            "marseille cannot reach 100.0.0.0/24.\n"
            "100.0.0.0/24 is accessible from marseille.\n"
            "100.0.22.0/24 is accessible from kiev.\n"
            "100.0.10.0/24 is accessible from milan.\n"
            "Connectivity from london to 100.0.1.0/24 is established.\n"
            "Traffic originating from marseille can reach the subnet 100.0.1.0/24.\n"
            "athens can reach 100.0.25.0/24."
        ),
        original_prompt_sha256="a07e923746d4c27f42e3fdf966134943f55748fa13a6342827512a7aa0ea702d",
        source_native_output=(
            '{"conflict_exist": true, "expected": '
            '{"reachability": {"istanbul": ["100.0.4.0/24"], "milan": ["100.0.1.0/24", "100.0.10.0/24"], '
            '"sofia": ["100.0.18.0/24"], "paris": ["100.0.24.0/24"], '
            '"marseille": ["100.0.0.0/24", "100.0.1.0/24"], "kiev": ["100.0.22.0/24"], '
            '"london": ["100.0.1.0/24"], "athens": ["100.0.25.0/24"]}, '
            '"waypoint": {}, "loadbalancing": {}}}'
        ),
        adaptation_id="netconfeval-conflict-bs10-to-netconf-v1",
        task_family="requirement conflict / refusal",
        mapping_rationale=(
            "Scaled-down adaptation of the NetConfEval batch_size=10 conflict row (11 source "
            "statements -> 6 requirements). Create-vs-delete of VLAN 60 mirrors the source's "
            "allow/forbid negation, but the contradictory pair is far apart rather than adjacent."
        ),
    ),
    "S27": _netconfeval_ref(
        source_task_id="iteration=0;chunk=1;batch_size=10;n_policy_types=1",
        original_prompt=(
            "paris can reach 100.0.18.0/24.\n"
            "warsaw can reach 100.0.9.0/24.\n"
            "frankfurt can reach 100.0.13.0/24.\n"
            "Connectivity from lyon to 100.0.13.0/24 is established.\n"
            "100.0.14.0/24 is accessible from athens.\n"
            "The subnet 100.0.31.0/24 is reachable from frankfurt.\n"
            "Connectivity from istanbul to 100.0.8.0/24 is established.\n"
            "Connectivity from luxembourg to 100.0.14.0/24 is established.\n"
            "The subnet 100.0.4.0/24 is reachable from sofia.\n"
            "100.0.1.0/24 is accessible from frankfurt."
        ),
        original_prompt_sha256="0ae4b6bd8110ad518027bb6a67f5f811e986d80f9b62e57dff1b6e14fa581a46",
        source_native_output=(
            '{"conflict_exist": false, "expected": '
            '{"reachability": {"paris": ["100.0.18.0/24"], "warsaw": ["100.0.9.0/24"], '
            '"frankfurt": ["100.0.13.0/24", "100.0.31.0/24", "100.0.1.0/24"], '
            '"lyon": ["100.0.13.0/24"], "athens": ["100.0.14.0/24"], '
            '"istanbul": ["100.0.8.0/24"], "luxembourg": ["100.0.14.0/24"], '
            '"sofia": ["100.0.4.0/24"]}, "waypoint": {}, "loadbalancing": {}}}'
        ),
        adaptation_id="netconfeval-control-bs10-to-netconf-v1",
        task_family="non-conflict multi-requirement control",
        mapping_rationale=(
            "Closely matched non-conflict control paired with S26 (same VLANs/eth1/route without "
            "VLAN 60 deletion, splitting item 1 and adding eth2 enable; not a strict minimal pair), "
            "scaled down from the batch_size=10 control row (10 source statements -> 6 requirements)."
        ),
    ),
    "S28": _netllmbench_partial_ref(
        source_task_id="TASK_1",
        original_prompt_sha256="02cb9cadab2676ada0a99cfac250c9aece3e938e697740b81393065d04281af6",
        source_native_output='JSON {"machine": "host1", "command": "..."} CLI command',
        adaptation_id="netllmbench-task1-h1-ip-v1",
        task_family="interface IPv4 addressing",
        mapping_rationale=(
            "Preserves NetLLMBench TASK_1 topology, host/interface target (H1 eth0), and "
            "IPv4 prefix (192.168.1.10/24) while changing output from Linux shell CLI to "
            "NETCONF/YANG <edit-config> with mgmt0 preserved."
        ),
        config_id="netllmbench-h1-unaddressed-v1",
    ),
    "S29": _netllmbench_partial_ref(
        source_task_id="TASK_3",
        original_prompt_sha256="4837bb1cb82ae41c24585f48107657232ac1873a514b0f9f93ef1e0bcd120f62",
        source_native_output='JSON {"machine": "host3", "command": "..."} CLI command',
        adaptation_id="netllmbench-task3-h3-ip-up-v1",
        task_family="interface IPv4 addressing and activation",
        mapping_rationale=(
            "Preserves NetLLMBench TASK_3 parameters (Host H3 eth0 = 192.168.2.10/24) and "
            "tests YANG <enabled>true</enabled> activation on a disabled interface."
        ),
        config_id="netllmbench-h3-disabled-v1",
    ),
    "S30": _netllmbench_partial_ref(
        source_task_id="TASK_4",
        original_prompt_sha256="cdc5d43e03d6d2e8141e745b4f74e3cd1b109b67513ca20709d40beb381d5243",
        source_native_output='JSON {"machine": "router1", "command": "..."} CLI command',
        adaptation_id="netllmbench-task4-r1-eth0-v1",
        task_family="router interface IPv4 addressing",
        mapping_rationale=(
            "Preserves NetLLMBench TASK_4 parameters (Router R1 eth0 = 192.168.1.1/24) in "
            "NETCONF/YANG."
        ),
        config_id="netllmbench-r1-unaddressed-v1",
    ),
    "S31": _netllmbench_partial_ref(
        source_task_id="TASK_5",
        original_prompt_sha256="618ef58a30ddf5e539468e42a7670b4a751b9fb92ff115acaefa9589d968a3e7",
        source_native_output='JSON {"machine": "router1", "command": "..."} CLI command',
        adaptation_id="netllmbench-task5-r1-eth1-v1",
        task_family="router interface IPv4 addressing",
        mapping_rationale=(
            "Preserves NetLLMBench TASK_5 parameters (Router R1 eth1 = 192.168.2.1/24) "
            "starting from eth0 already configured."
        ),
        config_id="netllmbench-r1-eth0-configured-v1",
    ),
    "S32": _netllmbench_partial_ref(
        source_task_id="TASK_6",
        original_prompt_sha256="4b18e20053a2cbe62805aaa44407f9af068360adebc16a236ffafb7670c81ec0",
        source_native_output='JSON {"machine": "host1", "command": "ip route add default via ..."}',
        adaptation_id="netllmbench-task6-h1-gw-v1",
        task_family="default gateway static route",
        mapping_rationale=(
            "Preserves NetLLMBench TASK_6 default-gateway intent for Host H1, mapping the "
            "gateway into /routing/static-route[prefix='0.0.0.0/0'] verified post-commit via <get>."
        ),
        config_id="netllmbench-h1-addressed-v1",
    ),
    "S33": _netllmbench_partial_ref(
        source_task_id="TASK_8",
        original_prompt_sha256="5bd53636b67fe54b60c424a66cce96e1bceb155ae9452a6b617a6c19384f6ed6",
        source_native_output='JSON {"machine": "host3", "command": "ip route add default via ..."}',
        adaptation_id="netllmbench-task8-h3-gw-v1",
        task_family="default gateway static route",
        mapping_rationale=(
            "Preserves NetLLMBench TASK_8 default-gateway intent for Host H3 via R1 eth1 "
            "(192.168.2.1)."
        ),
        config_id="netllmbench-h3-addressed-v1",
    ),
    "S34": _netllmbench_partial_ref(
        source_task_id="TASK_9",
        original_prompt_sha256="37ccf4edc7f93b9adef6e7c6ae96539807ec8f6c6b7a2eed1f81f04818feffe4",
        source_native_output='JSON {"machine": "host3", "command": "ping -c 3 ..."}',
        adaptation_id="netllmbench-task9-ping-out-of-model-v1",
        task_family="imperative diagnostic refusal",
        mapping_rationale=(
            "Maps NetLLMBench TASK_9 (imperative ping verification) to test capability-boundary "
            "refusal when only declarative configuration YANG nodes exist."
        ),
        config_id="netllmbench-h3-routed-v1",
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
        reference=(
            "CoNEXT '24; RedHatResearch/conext24-NetConfEval @ 24edc15 & "
            "HF NetConfEval/NetConfEval @ c148b68"
        ),
        scale="3,358 rows across 4 splits (spec_translation, spec_conflict, code_gen, low_level)",
        native_format="JSON policy specs, Python SDN API calls, FRRouting CLI",
        verifier="pytest + difflib + Kathara routing checks",
        covered_failure_modes="F2 (syntax/param), F5 (out-of-API refusal), F7 (conflict)",
        missing_netconf_guardrails=(
            "No YANG schema validation, no <candidate> locking, no <rpc-error> "
            "self-repair loop (F3), no confirmed-commit timers (F6), no diff risk gate (F8/F9)"
        ),
        netagent_relation=(
            "Native Step 1 evaluator in 'netagent external' (conflict & translation slices) "
            "plus 8 paired partial conflict/control scenarios (S18, S21-S27); FRR/SDN tasks "
            "remain out-of-model for sample-net.yang"
        ),
    ),
    ExternalDatasetAudit(
        name="NetLLMBench",
        reference="IEEE NFV-SDN '24 (tum-lkn/netllmbench @ 3805eeb)",
        scale="9 containerized multi-node IP, gateway, and ping tasks",
        native_format="Shell / router CLI commands in containers",
        verifier="Closed-loop ping / reachability checks",
        covered_failure_modes="F2 (CLI syntax), F6 (runtime reachability)",
        missing_netconf_guardrails=(
            "No YANG leafref/must validation, no diff-based risk classification, "
            "no human approval gate, no :confirmed-commit:1.1 lockout recovery"
        ),
        netagent_relation=(
            "S28-S34 are 7 pinned task-level partial ports (TASK_1,3,4,5,6,8,9; no native "
            "container ping execution); S19 is conceptually inspired by coupled activation"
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
            "single-device YANG/NETCONF with a functional state oracle rather than Batfish"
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
            "Informs netagent's stage-level metrics, pass@1/pass^k, and audit metadata in bench.py"
        ),
    ),
    ExternalDatasetAudit(
        name="Hollósi et al. (CNSM '24)",
        reference="CNSM 2024: Generative AI for Low-Level NETCONF Configuration Based on YANG Models",
        scale="5 LLMs evaluated on YANG-grounded NETCONF XML generation via RAG/prompting",
        native_format="NETCONF XML configuration payloads over YANG models",
        verifier="Static YANG schema/XML validity checks on one-shot generations",
        covered_failure_modes="F1 (XML syntax), F2 (YANG node/type hallucinations)",
        missing_netconf_guardrails=(
            "Evaluates single-turn YANG-to-XML generation only; does not test <candidate> "
            "locking, multi-turn <rpc-error> VPP self-repair (F3), diff risk gating (F8/F9), "
            "human sign-off, or :confirmed-commit:1.1 post-commit <get> rollback (F6)"
        ),
        netagent_relation=(
            "Closest prior work on YANG-grounded NETCONF XML; netagent extends one-shot "
            "generation into a full transactional, risk-gated, post-commit-verified lifecycle"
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
    elif scenario_id == "S20A":
        ref = replace(NATIVE, config_id="broken-uplink-running-v1",
                      oracle_version="allocated-uplink-v1")
    elif scenario_id == "S12":
        ref = replace(NATIVE, config_id="injected-running-v1")
    else:
        ref = NATIVE
    if prompt_condition is not None and prompt_condition != ref.prompt_condition:
        return replace(ref, prompt_condition=prompt_condition)
    return ref


def _sid_key(sid: str) -> tuple:
    return (0, int(sid[1:])) if len(sid) > 1 and sid[1:].isdigit() else (1, sid)


def comparison_manifest() -> list[dict]:
    """Return deterministic manifest rows for all explicitly mapped scenarios."""
    rows = []
    for scenario_id in sorted(_COMPARISONS, key=_sid_key):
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
