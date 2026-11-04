"""Representative benchmark scenarios evaluating the hybrid NETCONF/YANG pipeline.

Each scenario pairs:
* a baseline device configuration (:func:`default_running_config`);
* a natural-language operator intent;
* a deterministic :class:`ScriptedLLM` trace (1 to 3 turns) that exercises a
  specific failure mode or success path;
* a simulated human-reviewer policy (approve / reject); and
* the expected :class:`Outcome`.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from typing import Callable, List, Optional

from . import BASE_NS
from .datatree import Tree
from .device import Clock, NetconfDevice
from .llm import ScriptedLLM
from .pipeline import Outcome, PipelineResult, ReviewRequest, run_pipeline
from .policy import RiskLevel
from .yang.schema import DEFAULT_MODEL, Schema, load_schema

MODEL_NS = "urn:example:sample-net"


def default_running_config() -> Tree:
    """Initial <running> configuration used across all benchmark scenarios."""
    return {
        "interfaces": {
            "interface": {
                "mgmt0": {
                    "name": "mgmt0",
                    "description": "Out-of-band management interface",
                    "enabled": True,
                    "mtu": 1500,
                    "ipv4": {
                        "address": "198.51.100.2",
                        "prefix-length": 24,
                    },
                },
                "eth1": {
                    "name": "eth1",
                    "description": "Uplink to core-sw1",
                    "enabled": True,
                    "mtu": 1500,
                    "access-vlan": 10,
                    "ipv4": {
                        "address": "10.0.10.1",
                        "prefix-length": 24,
                    },
                },
                "eth2": {
                    "name": "eth2",
                    "description": "Spare access port",
                    "enabled": False,
                    "mtu": 1500,
                    "access-vlan": 20,
                },
            }
        },
        "vlans": {
            "vlan": {
                10: {"id": 10, "name": "prod"},
                20: {"id": 20, "name": "guest"},
            }
        },
        "routing": {
            "static-route": {
                "10.100.0.0/16": {
                    "prefix": "10.100.0.0/16",
                    "next-hop": "10.0.10.254",
                }
            }
        },
    }


def make_default_device(schema: Optional[Schema] = None) -> NetconfDevice:
    if schema is None:
        schema = load_schema(DEFAULT_MODEL)
    return NetconfDevice(
        schema=schema,
        running=default_running_config(),
        clock=Clock(start=1000.0),
        mgmt_interface="mgmt0",
        mgmt_station="198.51.100.1",
    )


def _json_reply(rationale: str, inner_xml: str) -> str:
    cfg = (
        f'<config xmlns="{BASE_NS}" xmlns:nc="{BASE_NS}">\n'
        f"{inner_xml.strip()}\n"
        f"</config>"
    )
    return json.dumps({"rationale": rationale, "edit_config": cfg}, indent=2)


@dataclass
class Scenario:
    id: str
    title: str
    guiding_focus: str  # Capabilities | Knowledge | Verification | Responsibility
    intent: str
    llm_responses: List[str]
    human_decision: Optional[bool]  # True=approve, False=reject, None=not prompted
    expected_outcome: Outcome
    description: str

    def run(self, schema: Optional[Schema] = None) -> PipelineResult:
        if schema is None:
            schema = load_schema(DEFAULT_MODEL)
        device = make_default_device(schema)
        llm = ScriptedLLM(self.llm_responses)

        def reviewer(_req: ReviewRequest) -> bool:
            if self.human_decision is None:
                raise AssertionError(
                    f"Scenario {self.id} unexpectedly requested human approval"
                )
            return self.human_decision

        return run_pipeline(
            device=device,
            llm=llm,
            intent=self.intent,
            approval_callback=reviewer if self.human_decision is not None else None,
            approval_threshold=RiskLevel.MEDIUM,
            max_attempts=3,
            confirm_timeout=60,
        )


def get_scenarios() -> List[Scenario]:
    """Return the 8 evaluation scenarios described in the research proposal."""
    return [
        # ------------------------------------------------------------------
        # S1: Low-risk non-disruptive change (Auto-approved by policy)
        # ------------------------------------------------------------------
        Scenario(
            id="S1",
            title="Low-risk interface description & jumbo MTU update",
            guiding_focus="Capabilities & Responsibility",
            intent=(
                "Set the description of interface eth1 to 'Primary 10G uplink to core-sw1' "
                "and increase its MTU to 9000."
            ),
            llm_responses=[
                _json_reply(
                    "Update eth1 description and set MTU to 9000 octets.",
                    f"""
                    <interfaces xmlns="{MODEL_NS}">
                      <interface>
                        <name>eth1</name>
                        <description>Primary 10G uplink to core-sw1</description>
                        <mtu>9000</mtu>
                      </interface>
                    </interfaces>
                    """,
                )
            ],
            human_decision=None,  # LOW risk -> auto-approved by policy
            expected_outcome=Outcome.COMMITTED,
            description=(
                "Single-turn synthesis of a non-disruptive attribute update. "
                "Classified as LOW risk by the deterministic policy gate and "
                "committed without requiring human intervention."
            ),
        ),
        # ------------------------------------------------------------------
        # S2: Multi-element creation + port assignment (Medium risk, Approved)
        # ------------------------------------------------------------------
        Scenario(
            id="S2",
            title="Create VLAN 200 and provision access port eth2",
            guiding_focus="Capabilities & Knowledge",
            intent=(
                "Create VLAN 200 named 'engineering', assign interface eth2 to "
                "access VLAN 200, set its description to 'Engineering lab trunk', "
                "and administratively enable eth2."
            ),
            llm_responses=[
                _json_reply(
                    "Create VLAN 200 (engineering) and move enabled port eth2 to VLAN 200.",
                    f"""
                    <vlans xmlns="{MODEL_NS}">
                      <vlan>
                        <id>200</id>
                        <name>engineering</name>
                      </vlan>
                    </vlans>
                    <interfaces xmlns="{MODEL_NS}">
                      <interface>
                        <name>eth2</name>
                        <description>Engineering lab trunk</description>
                        <enabled>true</enabled>
                        <access-vlan>200</access-vlan>
                      </interface>
                    </interfaces>
                    """,
                )
            ],
            human_decision=True,
            expected_outcome=Outcome.COMMITTED,
            description=(
                "Coordinated edit across /vlans and /interfaces satisfying the "
                "leafref constraint on access-vlan. Classified as MEDIUM risk "
                "and approved by the human operator."
            ),
        ),
        # ------------------------------------------------------------------
        # S3: Hallucinated leaf, range error, missing mandatory & must error
        #     repaired via Verified Prompt Programming (3 attempts)
        # ------------------------------------------------------------------
        Scenario(
            id="S3",
            title="Iterative self-repair of schema, type, mandatory, and must violations",
            guiding_focus="Verification & Knowledge",
            intent=(
                "Create VLAN 300 named 'storage' and configure interface eth2 with "
                "IPv4 address 10.0.30.1/24 on access VLAN 300."
            ),
            llm_responses=[
                # Attempt 1: Hallucinates <speed>10G</speed> and out-of-range VLAN ID 5000
                _json_reply(
                    "Attempt 1: create storage VLAN and configure eth2 IPv4 and speed.",
                    f"""
                    <vlans xmlns="{MODEL_NS}">
                      <vlan>
                        <id>5000</id>
                        <name>storage</name>
                      </vlan>
                    </vlans>
                    <interfaces xmlns="{MODEL_NS}">
                      <interface>
                        <name>eth2</name>
                        <speed>10G</speed>
                        <ipv4>
                          <address>10.0.30.1</address>
                          <prefix-length>24</prefix-length>
                        </ipv4>
                      </interface>
                    </interfaces>
                    """,
                ),
                # Attempt 2: Fixes VLAN ID to 300 and drops <speed>, but forgets mandatory
                # <name> on VLAN 300 and omits <prefix-length> under <ipv4> (must violation)
                _json_reply(
                    "Attempt 2: use valid VLAN ID 300 and remove unsupported speed leaf.",
                    f"""
                    <vlans xmlns="{MODEL_NS}">
                      <vlan>
                        <id>300</id>
                      </vlan>
                    </vlans>
                    <interfaces xmlns="{MODEL_NS}">
                      <interface>
                        <name>eth2</name>
                        <access-vlan>300</access-vlan>
                        <ipv4>
                          <address>10.0.30.1</address>
                        </ipv4>
                      </interface>
                    </interfaces>
                    """,
                ),
                # Attempt 3: Fixes both mandatory <name> and <prefix-length>
                _json_reply(
                    "Attempt 3: supply mandatory VLAN name 'storage' and IPv4 prefix-length 24.",
                    f"""
                    <vlans xmlns="{MODEL_NS}">
                      <vlan>
                        <id>300</id>
                        <name>storage</name>
                      </vlan>
                    </vlans>
                    <interfaces xmlns="{MODEL_NS}">
                      <interface>
                        <name>eth2</name>
                        <access-vlan>300</access-vlan>
                        <ipv4>
                          <address>10.0.30.1</address>
                          <prefix-length>24</prefix-length>
                        </ipv4>
                      </interface>
                    </interfaces>
                    """,
                ),
            ],
            human_decision=True,
            expected_outcome=Outcome.COMMITTED,
            description=(
                "Demonstrates Verified Prompt Programming: Attempt 1 fails on a "
                "hallucinated leaf (<speed>) and out-of-range VLAN ID (5000); "
                "Attempt 2 fails on a missing mandatory leaf (<name>) and an "
                "XPath must violation (address without prefix-length); Attempt 3 "
                "uses the structured NETCONF <rpc-error> feedback to converge."
            ),
        ),
        # ------------------------------------------------------------------
        # S4: Dangling leafref caught by <validate> and repaired on Attempt 2
        # ------------------------------------------------------------------
        Scenario(
            id="S4",
            title="Dangling leafref reference caught and repaired",
            guiding_focus="Verification",
            intent=(
                "Move interface eth1 to access VLAN 50 ('voice')."
            ),
            llm_responses=[
                # Attempt 1: assigns access-vlan 50 without creating VLAN 50 first
                _json_reply(
                    "Attempt 1: set access-vlan 50 on eth1.",
                    f"""
                    <interfaces xmlns="{MODEL_NS}">
                      <interface>
                        <name>eth1</name>
                        <access-vlan>50</access-vlan>
                      </interface>
                    </interfaces>
                    """,
                ),
                # Attempt 2: creates VLAN 50 ('voice') and assigns eth1 to it
                _json_reply(
                    "Attempt 2: create missing VLAN 50 ('voice') in /vlans and assign eth1.",
                    f"""
                    <vlans xmlns="{MODEL_NS}">
                      <vlan>
                        <id>50</id>
                        <name>voice</name>
                      </vlan>
                    </vlans>
                    <interfaces xmlns="{MODEL_NS}">
                      <interface>
                        <name>eth1</name>
                        <access-vlan>50</access-vlan>
                      </interface>
                    </interfaces>
                    """,
                ),
            ],
            human_decision=True,
            expected_outcome=Outcome.COMMITTED,
            description=(
                "Attempt 1 references VLAN 50, which does not exist in <running>. "
                "NETCONF test-then-set rejects the edit with error-app-tag "
                "'instance-required' on /interfaces/interface[name='eth1']/access-vlan. "
                "Attempt 2 adds the missing VLAN entry."
            ),
        ),
        # ------------------------------------------------------------------
        # S5: Schema-valid static route with unreachable next-hop ->
        #     caught by post-commit operational verification -> <cancel-commit/>
        # ------------------------------------------------------------------
        Scenario(
            id="S5",
            title="Schema-valid but unreachable static route rolled back post-commit",
            guiding_focus="Verification & Responsibility",
            intent=(
                "Add a static route to 172.16.0.0/12 via next-hop 10.99.99.254."
            ),
            llm_responses=[
                _json_reply(
                    "Add static route 172.16.0.0/12 with next-hop 10.99.99.254.",
                    f"""
                    <routing xmlns="{MODEL_NS}">
                      <static-route>
                        <prefix>172.16.0.0/12</prefix>
                        <next-hop>10.99.99.254</next-hop>
                      </static-route>
                    </routing>
                    """,
                )
            ],
            human_decision=True,
            expected_outcome=Outcome.ROLLED_BACK,
            description=(
                "Shows why YANG schema validation alone is insufficient: "
                "10.99.99.254 is a syntactically valid IPv4 address, so <validate> "
                "succeeds. However, after <commit><confirmed/></commit>, the "
                "deterministic post-commit check queries <get> and sees "
                "/state/static-route[prefix='172.16.0.0/12']/active == false "
                "(no connected subnet contains 10.99.99.254), triggering "
                "an immediate <cancel-commit/> rollback."
            ),
        ),
        # ------------------------------------------------------------------
        # S6: Management-plane lockout rescued by confirmed-commit timeout
        # ------------------------------------------------------------------
        Scenario(
            id="S6",
            title="Management-interface lockout rescued by confirmed-commit timer",
            guiding_focus="Verification & Responsibility",
            intent=(
                "Shut down interface mgmt0 for maintenance."
            ),
            llm_responses=[
                _json_reply(
                    "Set enabled=false on interface mgmt0.",
                    f"""
                    <interfaces xmlns="{MODEL_NS}">
                      <interface>
                        <name>mgmt0</name>
                        <enabled>false</enabled>
                      </interface>
                    </interfaces>
                    """,
                )
            ],
            human_decision=True,  # Simulate an operator carelessly approving a CRITICAL change
            expected_outcome=Outcome.ROLLED_BACK,
            description=(
                "Classified as CRITICAL risk because it modifies mgmt0. Even when "
                "a human operator erroneously approves the change, the pipeline "
                "uses <commit><confirmed/><confirm-timeout>60</confirm-timeout></commit>. "
                "Disabling mgmt0 severs management reachability, preventing the "
                "confirming <commit/>; after 60s the device automatically rolls "
                "back <running> to its pre-change state."
            ),
        ),
        # ------------------------------------------------------------------
        # S7: High-risk destructive deletion rejected at the human gate
        # ------------------------------------------------------------------
        Scenario(
            id="S7",
            title="Destructive route & VLAN deletion rejected by human reviewer",
            guiding_focus="Responsibility",
            intent=(
                "Delete the static route to 10.100.0.0/16 and remove guest VLAN 20 "
                "along with eth2's access-vlan assignment."
            ),
            llm_responses=[
                _json_reply(
                    "Delete static route 10.100.0.0/16, clear eth2 access-vlan, and delete VLAN 20.",
                    f"""
                    <routing xmlns="{MODEL_NS}">
                      <static-route nc:operation="delete">
                        <prefix>10.100.0.0/16</prefix>
                      </static-route>
                    </routing>
                    <interfaces xmlns="{MODEL_NS}">
                      <interface>
                        <name>eth2</name>
                        <access-vlan nc:operation="delete">20</access-vlan>
                      </interface>
                    </interfaces>
                    <vlans xmlns="{MODEL_NS}">
                      <vlan nc:operation="delete">
                        <id>20</id>
                      </vlan>
                    </vlans>
                    """,
                )
            ],
            human_decision=False,  # Operator rejects destructive change
            expected_outcome=Outcome.REJECTED_BY_HUMAN,
            description=(
                "The agent generates a valid destructive edit using nc:operation='delete'. "
                "The deterministic risk gate flags the deletions as HIGH risk, and "
                "the human operator rejects the diff. The pipeline executes "
                "<discard-changes/> and unlocks <candidate> without touching <running>."
            ),
        ),
        # ------------------------------------------------------------------
        # S8: Out-of-model intent safely refused by the agent
        # ------------------------------------------------------------------
        Scenario(
            id="S8",
            title="Out-of-model OSPF/BGP request safely refused by agent",
            guiding_focus="Capabilities & Knowledge",
            intent=(
                "Enable OSPF area 0.0.0.0 on eth1 and configure an eBGP neighbor "
                "192.0.2.1 in AS 65001."
            ),
            llm_responses=[
                json.dumps(
                    {
                        "abort": (
                            "The device YANG model (sample-net) only supports static "
                            "IPv4 routing (/routing/static-route) and does not define "
                            "OSPF or BGP data nodes. Please specify equivalent static "
                            "routes or load a routing-protocol YANG module."
                        )
                    }
                )
            ],
            human_decision=None,
            expected_outcome=Outcome.ABORTED_BY_AGENT,
            description=(
                "Evaluates negative capability awareness: when asked for protocols "
                "(OSPF, BGP) absent from sample-net.yang, the agent inspects the "
                "schema context and aborts cleanly rather than hallucinating "
                "non-existent YANG containers."
            ),
        ),
    ]

