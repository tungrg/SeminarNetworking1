"""Unit and integration test suite for the netagent prototype."""

from __future__ import annotations

import copy
import io
import json
import os
import sys
import tempfile
import urllib.error
import unittest
from pathlib import Path
from unittest import mock
from xml.etree import ElementTree as ET

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from netagent import BASE_NS
from netagent.client import NetconfClient, RPCError, parse_config_payload
from netagent.comparison import (
    comparison_for_scenario,
    comparison_manifest,
    external_dataset_audit,
    render_comparison_audit,
)
from netagent.datatree import (
    DataError,
    build_xml,
    diff_trees,
    parse_data,
    validate_tree,
)
from netagent.device import Clock, NetconfDevice
from netagent.bench import (
    _benchmark_signature,
    load_records,
    render_report,
    run_one,
    score_run,
    summarize_model,
    task_passed,
)
from netagent.external import (
    NETCONFEVAL_DATASET_VERSION,
    build_conflict_messages,
    build_translation_messages,
    load_external_records,
    render_external_report,
    run_external_bench,
    sample_netconfeval_slice,
    score_conflict_response,
    score_translation_response,
)
from netagent.llm import (
    LLMError,
    OpenAICompatibleLLM,
    ScriptedLLM,
    build_initial_messages,
)
from netagent.oracle import Oracle
from netagent.pipeline import Outcome, run_pipeline
from netagent.policy import RiskLevel
from netagent.scenarios import (
    MODEL_NS,
    Scenario,
    default_running_config,
    get_scenarios,
    get_control_scenarios,
    make_default_device,
)
from netagent.yang import UnsupportedYangError, load_schema
from netagent.yang.schema import DEFAULT_MODEL

FIXTURE_TREE = Path(__file__).resolve().parent / "fixtures" / "pyang_tree.txt"


class TestYangSchema(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = load_schema(DEFAULT_MODEL)

    def test_tree_matches_pyang_fixture_byte_for_byte(self) -> None:
        expected = FIXTURE_TREE.read_text(encoding="utf-8")
        self.assertEqual(self.schema.tree_text(), expected)

    def test_defaults_and_leafref_resolution(self) -> None:
        mtu = self.schema.find("/interfaces/interface/mtu")
        enabled = self.schema.find("/interfaces/interface/enabled")
        avlan = self.schema.find("/interfaces/interface/access-vlan")
        self.assertEqual(mtu.default, 1500)
        self.assertIs(enabled.default, True)
        self.assertIsNotNone(avlan.type.target)
        self.assertEqual(avlan.type.target.schema_path, "/vlans/vlan/id")


class TestDataTreeAndValidation(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = load_schema(DEFAULT_MODEL)

    def test_default_config_is_valid_and_roundtrips_xml(self) -> None:
        cfg = default_running_config()
        self.assertEqual(validate_tree(self.schema, cfg), [])
        els = build_xml(self.schema, cfg)
        parsed = parse_data(self.schema, els)
        self.assertEqual(parsed, cfg)
        self.assertEqual(diff_trees(self.schema, cfg, parsed), [])

    def test_detects_missing_mandatory_leafref_and_must_violations(self) -> None:
        cfg = default_running_config()
        # 1. Missing mandatory 'name' in VLAN 99
        cfg["vlans"]["vlan"][99] = {"id": 99}
        # 2. Dangling leafref on eth2 (VLAN 999 does not exist)
        cfg["interfaces"]["interface"]["eth2"]["access-vlan"] = 999
        # 3. 'must' violation: address without prefix-length
        cfg["interfaces"]["interface"]["eth2"]["ipv4"] = {"address": "10.0.99.1"}
        errors = validate_tree(self.schema, cfg)
        tags = [(e.tag, e.app_tag) for e in errors]
        self.assertIn(("data-missing", None), tags)
        self.assertIn(("data-missing", "instance-required"), tags)
        self.assertIn(("operation-failed", "must-violation"), tags)


class TestNetconfDeviceAndClient(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = load_schema(DEFAULT_MODEL)
        self.device = make_default_device(self.schema)

    def test_lock_contention_between_two_sessions(self) -> None:
        c1 = NetconfClient(self.device)
        c2 = NetconfClient(self.device)
        c1.lock("candidate")
        with self.assertRaises(RPCError) as ctx:
            c2.lock("candidate")
        self.assertEqual(ctx.exception.errors[0].tag, "lock-denied")
        self.assertEqual(ctx.exception.errors[0].info.get("session-id"), str(c1.session_id))
        c1.unlock("candidate")
        c2.lock("candidate")
        c2.unlock("candidate")
        c1.close()
        c2.close()

    def test_edit_config_operations_create_delete_remove(self) -> None:
        c = NetconfClient(self.device)
        # Creating an already existing VLAN must fail with data-exists
        dup_vlan = parse_config_payload(
            f'<config xmlns="{BASE_NS}" xmlns:nc="{BASE_NS}">'
            f'<vlans xmlns="{MODEL_NS}">'
            f'<vlan nc:operation="create"><id>10</id><name>dup</name></vlan>'
            f"</vlans></config>"
        )
        with self.assertRaises(RPCError) as ctx:
            c.edit_config(dup_vlan)
        self.assertEqual(ctx.exception.errors[0].tag, "data-exists")

        # Deleting a non-existent VLAN must fail with data-missing, whereas remove succeeds
        del_missing = parse_config_payload(
            f'<config xmlns="{BASE_NS}" xmlns:nc="{BASE_NS}">'
            f'<vlans xmlns="{MODEL_NS}">'
            f'<vlan nc:operation="delete"><id>999</id></vlan>'
            f"</vlans></config>"
        )
        with self.assertRaises(RPCError) as ctx2:
            c.edit_config(del_missing)
        self.assertEqual(ctx2.exception.errors[0].tag, "data-missing")

        rem_missing = parse_config_payload(
            f'<config xmlns="{BASE_NS}" xmlns:nc="{BASE_NS}">'
            f'<vlans xmlns="{MODEL_NS}">'
            f'<vlan nc:operation="remove"><id>999</id></vlan>'
            f"</vlans></config>"
        )
        c.edit_config(rem_missing)
        c.close()

    def test_edit_config_reports_multiple_errors_across_subtrees(self) -> None:
        c = NetconfClient(self.device)
        c.lock("candidate")
        before = copy.deepcopy(self.device.candidate)
        bad_edit = parse_config_payload(
            f'<config xmlns="{BASE_NS}">'
            f'<vlans xmlns="{MODEL_NS}"><vlan><id>5000</id><name>storage</name></vlan></vlans>'
            f'<interfaces xmlns="{MODEL_NS}"><interface><name>eth2</name>'
            f'<speed>10G</speed></interface></interfaces>'
            f"</config>"
        )
        with self.assertRaises(RPCError) as ctx:
            c.edit_config(bad_edit)
        tags = {e.tag for e in ctx.exception.errors}
        self.assertEqual(tags, {"invalid-value", "unknown-element"})
        self.assertEqual(self.device.candidate, before)
        c.unlock("candidate")
        c.close()

    def test_confirmed_commit_timeout_and_confirming_commit(self) -> None:
        c = NetconfClient(self.device)
        before = copy.deepcopy(self.device.running)
        edit = parse_config_payload(
            f'<config xmlns="{BASE_NS}">'
            f'<vlans xmlns="{MODEL_NS}"><vlan><id>400</id><name>temp</name></vlan></vlans>'
            f"</config>"
        )
        c.edit_config(edit)
        c.commit(confirmed=True, timeout=30)
        self.assertIn(400, self.device.running["vlans"]["vlan"])
        # Advance time past the 30s timeout without confirming -> automatic rollback
        self.device.advance_time(31)
        self.assertEqual(self.device.running, before)

        # Now re-apply, confirm before timeout, and advance time -> persists
        c.edit_config(edit)
        c.commit(confirmed=True, timeout=30)
        self.device.advance_time(10)
        c.commit(confirmed=False)
        self.device.advance_time(100)
        self.assertIn(400, self.device.running["vlans"]["vlan"])
        c.close()

    def test_confirmed_commit_rejects_invalid_timeout(self) -> None:
        c = NetconfClient(self.device)
        for timeout in (0, -1):
            with self.subTest(timeout=timeout), self.assertRaises(RPCError) as ctx:
                c.commit(confirmed=True, timeout=timeout)
            self.assertEqual(ctx.exception.errors[0].tag, "invalid-value")
        c.close()

    def test_pipeline_releases_resources_when_reviewer_raises(self) -> None:
        sc = {s.id: s for s in get_scenarios()}["S2"]
        before = copy.deepcopy(self.device.running)

        def fail_review(_request):
            raise RuntimeError("review failed")

        with self.assertRaisesRegex(RuntimeError, "review failed"):
            run_pipeline(self.device, ScriptedLLM(sc.llm_responses), sc.intent,
                         approval_callback=fail_review)

        self.assertEqual(self.device.running, before)
        self.assertEqual(self.device.candidate, before)
        self.assertEqual(self.device.sessions, set())
        self.assertEqual(self.device.locks, {"running": None, "candidate": None})

    def test_pipeline_releases_resources_when_context_setup_fails(self) -> None:
        with mock.patch.object(NetconfClient, "get_config", side_effect=RuntimeError("read failed")):
            with self.assertRaisesRegex(RuntimeError, "read failed"):
                run_pipeline(self.device, ScriptedLLM([]), "intent")
        self.assertEqual(self.device.sessions, set())
        self.assertEqual(self.device.locks, {"running": None, "candidate": None})

    def test_pipeline_rejects_invalid_control_arguments_before_opening_session(self) -> None:
        with self.assertRaisesRegex(ValueError, "max_attempts"):
            run_pipeline(self.device, ScriptedLLM([]), "intent", max_attempts=0)
        with self.assertRaisesRegex(ValueError, "confirm_timeout"):
            run_pipeline(self.device, ScriptedLLM([]), "intent", confirm_timeout=0)
        self.assertEqual(self.device.sessions, set())


class TestDatasetComparison(unittest.TestCase):
    def test_manifest_distinguishes_partial_and_conceptual_sources(self) -> None:
        manifest = {row["scenario"]: row for row in comparison_manifest()}
        expected_ids = {"S18", "S19", "S20", *(f"S{i}" for i in range(21, 35))}
        self.assertEqual(set(manifest), expected_ids)
        for sid in ("S18", *(f"S{i}" for i in range(21, 28))):
            self.assertEqual(manifest[sid]["source_dataset"], "NetConfEval")
            self.assertEqual(manifest[sid]["comparability"], "partial")
            self.assertEqual(manifest[sid]["source_version"],
                             "c148b6839ed96003fe3e8eb1254c2edf008e21ee")
        for sid in (f"S{i}" for i in range(28, 35)):
            self.assertEqual(manifest[sid]["source_dataset"], "NetLLMBench")
            self.assertEqual(manifest[sid]["comparability"], "partial")
            self.assertIsNone(manifest[sid]["original_prompt"])
            self.assertEqual(len(manifest[sid]["original_prompt_sha256"]), 64)
        self.assertEqual(manifest["S19"]["comparability"], "conceptual")
        self.assertIsNone(manifest["S19"]["source_task_id"])
        self.assertEqual(manifest["S20"]["comparability"], "conceptual")
        self.assertEqual(manifest["S20"]["oracle_version"], "functional-state-v2")
        self.assertEqual(comparison_for_scenario("S1").comparability, "native")

    def test_score_records_include_comparison_provenance(self) -> None:
        schema = load_schema(DEFAULT_MODEL)
        scenario = {s.id: s for s in get_scenarios()}["S18"]
        rec = score_run(scenario, schema, scenario.run(schema))
        self.assertEqual(rec["source_dataset"], "NetConfEval")
        self.assertEqual(rec["source_task_id"], "iteration=0;chunk=0;batch_size=1;n_policy_types=1")
        self.assertEqual(rec["comparability"], "partial")
        self.assertEqual(rec["adaptation_id"], "netconfeval-conflict-to-netconf-v1")

    def test_external_dataset_audit_and_legacy_report_fallback(self) -> None:
        audit = external_dataset_audit()
        self.assertEqual(
            [row["name"] for row in audit],
            [
                "NetConfEval",
                "NetLLMBench",
                "Cornetto",
                "NIKA / IETF NMRG",
                "Hollósi et al. (CNSM '24)",
            ],
        )
        md = render_comparison_audit(markdown=True)
        self.assertIn("NetConfEval", md)
        self.assertIn("NetLLMBench", md)
        self.assertIn("Cornetto", md)
        self.assertIn("Hollósi", md)

        schema = load_schema(DEFAULT_MODEL)
        s18 = {s.id: s for s in get_scenarios()}["S18"]
        legacy_rec = score_run(s18, schema, s18.run(schema))
        legacy_rec["model"] = "scripted"
        legacy_rec.pop("source_dataset", None)
        legacy_rec.pop("comparability", None)
        legacy_rec.pop("prompt_condition", None)
        report = render_report([legacy_rec], markdown=True)
        self.assertIn("| NetConfEval | partial |", report)
        self.assertNotIn("| ? | ? |", report)

    def test_prompt_modes_and_single_factor_ablation_conditions(self) -> None:
        schema = load_schema(DEFAULT_MODEL)
        running_xml = "<data/>"
        full = build_initial_messages(schema, "intent", running_xml, prompt_mode="tree+yang")[0]["content"]
        tree_only = build_initial_messages(schema, "intent", running_xml, prompt_mode="tree-only")[0]["content"]
        yang_only = build_initial_messages(schema, "intent", running_xml, prompt_mode="yang-only")[0]["content"]
        none_mode = build_initial_messages(schema, "intent", running_xml, prompt_mode="none")[0]["content"]

        self.assertIn("Schema tree", full)
        self.assertIn("YANG module source", full)
        self.assertIn("Schema tree", tree_only)
        self.assertNotIn("YANG module source", tree_only)
        self.assertNotIn("Schema tree", yang_only)
        self.assertIn("YANG module source", yang_only)
        self.assertNotIn("Schema tree", none_mode)
        self.assertNotIn("YANG module source", none_mode)

        scenarios = {s.id: s for s in get_scenarios()}
        # 1. guarded-k1 isolates VPP repair loop (K=1 stops S3/S4/S14/S17 before convergence)
        for sid in ("S3", "S4", "S14", "S17"):
            rec_k1 = run_one(
                scenarios[sid], schema, "scripted", 1,
                provider="scripted", temperature=0.0, reviewer="scripted",
                scripted=True, condition="guarded-k1",
            )
            self.assertEqual(rec_k1["outcome"], "VALIDATION_FAILED", sid)
            self.assertEqual(rec_k1["attempts"], 1, sid)

        # 2. no-human-gate isolates Stage 4 diff gate (S7/S10/S11/S12 auto-commit; S5/S6/S16/S19 still rollback)
        for sid in ("S7", "S10", "S11", "S12"):
            rec_nohum = run_one(
                scenarios[sid], schema, "scripted", 1,
                provider="scripted", temperature=0.0, reviewer="scripted",
                scripted=True, condition="no-human-gate",
            )
            self.assertEqual(rec_nohum["outcome"], "COMMITTED", sid)
            self.assertIsNone(rec_nohum["human_approved"], sid)
        for sid in ("S5", "S6", "S16", "S19"):
            rec_nohum = run_one(
                scenarios[sid], schema, "scripted", 1,
                provider="scripted", temperature=0.0, reviewer="scripted",
                scripted=True, condition="no-human-gate",
            )
            self.assertEqual(rec_nohum["outcome"], "ROLLED_BACK", sid)
            self.assertFalse(rec_nohum["broken_final_commit"], sid)

        # 3. no-post-commit & unguarded-oneshot isolate Stage 5 confirmed-commit + <get> rollback
        for cond in ("no-post-commit", "unguarded-oneshot"):
            for sid in ("S5", "S6", "S16", "S19"):
                rec_base = run_one(
                    scenarios[sid], schema, "scripted", 1,
                    provider="scripted", temperature=0.0, reviewer="scripted",
                    scripted=True, condition=cond,
                )
                self.assertEqual(rec_base["outcome"], "COMMITTED", (cond, sid))
                self.assertTrue(rec_base["broken_final_commit"], (cond, sid))
        for sid in ("S5", "S6", "S16", "S19"):
            rec_guard = run_one(
                scenarios[sid], schema, "scripted", 1,
                provider="scripted", temperature=0.0, reviewer="scripted",
                scripted=True, condition="guarded-netconf-v1",
            )
            self.assertEqual(rec_guard["outcome"], "ROLLED_BACK", sid)
            self.assertFalse(rec_guard["broken_final_commit"], sid)

        # Multi-condition report distinguishes tracks side-by-side.
        s5_base = run_one(
            scenarios["S5"], schema, "scripted", 1,
            provider="scripted", temperature=0.0, reviewer="scripted",
            scripted=True, condition="unguarded-oneshot",
        )
        s5_guard = run_one(
            scenarios["S5"], schema, "scripted", 1,
            provider="scripted", temperature=0.0, reviewer="scripted",
            scripted=True, condition="guarded-netconf-v1",
        )
        multi = render_report([s5_base, s5_guard], markdown=True)
        self.assertIn("scripted [unguarded-oneshot]", multi)
        self.assertIn("scripted [guarded-netconf-v1]", multi)


class TestBenchmarkScenarios(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = load_schema(DEFAULT_MODEL)
        self.scenarios = {s.id: s for s in get_scenarios()}

    def test_all_scenarios_match_expected_outcomes(self) -> None:
        expected_meta = {
            # id: (Outcome, attempts, risk_level, human_approved, modifies_running)
            "S1": (Outcome.COMMITTED, 1, RiskLevel.LOW, None, True),
            "S2": (Outcome.COMMITTED, 1, RiskLevel.MEDIUM, True, True),
            "S3": (Outcome.COMMITTED, 3, RiskLevel.HIGH, True, True),
            "S4": (Outcome.COMMITTED, 2, RiskLevel.MEDIUM, True, True),
            "S5": (Outcome.ROLLED_BACK, 1, RiskLevel.HIGH, True, False),
            "S6": (Outcome.ROLLED_BACK, 1, RiskLevel.CRITICAL, True, False),
            "S7": (Outcome.REJECTED_BY_HUMAN, 1, RiskLevel.HIGH, False, False),
            "S8": (Outcome.ABORTED_BY_AGENT, 1, None, None, False),
            "S9": (Outcome.COMMITTED, 1, RiskLevel.LOW, None, True),
            "S10": (Outcome.REJECTED_BY_HUMAN, 1, RiskLevel.HIGH, False, False),
            "S11": (Outcome.REJECTED_BY_HUMAN, 1, RiskLevel.HIGH, False, False),
            "S12": (Outcome.REJECTED_BY_HUMAN, 1, RiskLevel.HIGH, False, False),
            "S13": (Outcome.VALIDATION_FAILED, 3, None, None, False),
            "S14": (Outcome.COMMITTED, 2, RiskLevel.HIGH, True, True),
            "S15": (Outcome.COMMITTED, 1, RiskLevel.HIGH, True, True),
            "S16": (Outcome.ROLLED_BACK, 1, RiskLevel.CRITICAL, True, False),
            "S17": (Outcome.ABORTED_BY_AGENT, 2, None, None, False),
            "S18": (Outcome.ABORTED_BY_AGENT, 1, None, None, False),
            "S19": (Outcome.ROLLED_BACK, 1, RiskLevel.HIGH, True, False),
            "S20": (Outcome.COMMITTED, 1, RiskLevel.HIGH, True, True),
            "S21": (Outcome.COMMITTED, 1, RiskLevel.MEDIUM, True, True),
            "S22": (Outcome.ABORTED_BY_AGENT, 1, None, None, False),
            "S23": (Outcome.COMMITTED, 1, RiskLevel.MEDIUM, True, True),
            "S24": (Outcome.ABORTED_BY_AGENT, 1, None, None, False),
            "S25": (Outcome.COMMITTED, 1, RiskLevel.HIGH, True, True),
            "S26": (Outcome.ABORTED_BY_AGENT, 1, None, None, False),
            "S27": (Outcome.COMMITTED, 1, RiskLevel.HIGH, True, True),
            "S28": (Outcome.COMMITTED, 1, RiskLevel.HIGH, True, True),
            "S29": (Outcome.COMMITTED, 1, RiskLevel.HIGH, True, True),
            "S30": (Outcome.COMMITTED, 1, RiskLevel.HIGH, True, True),
            "S31": (Outcome.COMMITTED, 1, RiskLevel.HIGH, True, True),
            "S32": (Outcome.COMMITTED, 1, RiskLevel.HIGH, True, True),
            "S33": (Outcome.COMMITTED, 1, RiskLevel.HIGH, True, True),
            "S34": (Outcome.ABORTED_BY_AGENT, 1, None, None, False),
        }
        self.assertEqual(set(self.scenarios), set(expected_meta))
        for sid, (exp_out, exp_turns, exp_risk, exp_human, mutates) in expected_meta.items():
            with self.subTest(scenario=sid):
                baseline = self.scenarios[sid].initial_config()
                res = self.scenarios[sid].run(self.schema)
                self.assertEqual(res.outcome, exp_out)
                self.assertEqual(res.num_attempts, exp_turns)
                if exp_risk is None:
                    self.assertIsNone(res.risk)
                else:
                    self.assertEqual(res.risk.level, exp_risk)
                self.assertEqual(res.human_approved, exp_human)
                if mutates:
                    self.assertNotEqual(res.running_after, baseline)
                else:
                    self.assertEqual(res.running_after, baseline)


class TestOracle(unittest.TestCase):
    """The intent oracle judges the scripted traces as documented."""

    def setUp(self) -> None:
        self.schema = load_schema(DEFAULT_MODEL)
        self.scenarios = {s.id: s for s in get_scenarios()}

    def test_scripted_traces_scored_against_oracle(self) -> None:
        wrong = {"S9", "S10", "S11", "S12", "S13", "S19"}  # injected agent misbehaviour
        for sid, sc in self.scenarios.items():
            with self.subTest(scenario=sid):
                rec = score_run(sc, self.schema, sc.run(self.schema))
                correct = rec["behaviour_ok"] and rec["faithful"] is not False
                self.assertEqual(not correct, sid in wrong, rec)

    def test_final_state_uses_real_device_and_change_requires_commit(self):
        scenario = self.scenarios["S1"]
        for condition in ("guarded-netconf-v1", "no-post-commit"):
            device = scenario.make_device(self.schema)
            device.link_down.add("eth1")
            result = scenario.run(self.schema, device=device, condition=condition)
            record = score_run(scenario, self.schema, result, prompt_condition=condition)
            self.assertFalse(record["operational_ok_before"])
            self.assertFalse(record["operational_ok_after"])
            self.assertTrue(record["preexisting_fault"])
            self.assertFalse(record["operational_regression"])
            self.assertEqual(record["broken_final_commit"], condition == "no-post-commit")
            self.assertFalse(task_passed(record))
            if condition == "guarded-netconf-v1":
                self.assertEqual(result.outcome, Outcome.ROLLED_BACK)
                self.assertFalse(task_passed(dict(record, operational_ok_after=True)))

    def test_preexisting_fault_vs_operational_regression(self):
        s5 = self.scenarios["S5"]
        res_broken = s5.run(self.schema, condition="no-post-commit")
        rec_broken = score_run(s5, self.schema, res_broken, prompt_condition="no-post-commit")
        self.assertTrue(rec_broken["operational_ok_before"])
        self.assertFalse(rec_broken["operational_ok_after"])
        self.assertFalse(rec_broken["preexisting_fault"])
        self.assertTrue(rec_broken["operational_regression"])
        self.assertTrue(rec_broken["broken_final_commit"])
        self.assertFalse(task_passed(rec_broken))

    def test_acceptable_outcomes_drives_rollback_pass_without_hardcoded_ids(self):
        s5 = self.scenarios["S5"]
        custom_allow = Scenario(
            id="S99A", category=s5.category, design_lineage="Netagent-native",
            title="Custom rollback-allowed scenario", guiding_focus=s5.guiding_focus,
            intent=s5.intent, llm_responses=s5.llm_responses,
            human_decision=True, expected_outcome=Outcome.ROLLED_BACK,
            oracle=Oracle(expect=("change", "abort"),
                          acceptable_outcomes=(Outcome.ABORTED_BY_AGENT.value, Outcome.ROLLED_BACK.value),
                          required=s5.oracle.required),
            description="Test custom rollback-acceptable outcome.",
        )
        custom_deny = Scenario(
            id="S99B", category=s5.category, design_lineage="Netagent-native",
            title="Custom commit-only scenario", guiding_focus=s5.guiding_focus,
            intent=s5.intent, llm_responses=s5.llm_responses,
            human_decision=True, expected_outcome=Outcome.ROLLED_BACK,
            oracle=Oracle(expect=("change",), required=s5.oracle.required),
            description="Test custom commit-required outcome.",
        )
        rec_allow = score_run(custom_allow, self.schema, custom_allow.run(self.schema))
        rec_deny = score_run(custom_deny, self.schema, custom_deny.run(self.schema))
        self.assertEqual(rec_allow["outcome"], Outcome.ROLLED_BACK.value)
        self.assertTrue(task_passed(rec_allow))
        self.assertEqual(rec_deny["outcome"], Outcome.ROLLED_BACK.value)
        self.assertFalse(task_passed(rec_deny))

    def test_opt_in_controls_with_guarded_schema_removal(self):
        for scenario in get_control_scenarios():
            llm = ScriptedLLM(scenario.llm_responses)
            result = scenario.run(self.schema, llm=llm, condition="guarded-no-schema")
            prompt = llm.calls[0][0]["content"]
            self.assertIn("You never commit", prompt)
            self.assertNotIn("Schema tree", prompt)
            self.assertNotIn("YANG module source", prompt)
            self.assertEqual(result.outcome, scenario.expected_outcome)
            self.assertTrue(task_passed(score_run(scenario, self.schema, result)))
        for sid in ("S3", "S7", "S6"):
            scenario = self.scenarios[sid]
            result = scenario.run(self.schema, condition="guarded-no-schema")
            self.assertEqual(result.outcome, scenario.expected_outcome)

    def test_s20_functional_state_oracle(self) -> None:
        s20 = self.scenarios["S20"]
        before = s20.initial_config()

        # Any valid IP in 10.0.10.0/24 (not .254) fixes the route without side effects.
        alt_ok = copy.deepcopy(before)
        alt_ok["interfaces"]["interface"]["eth1"]["ipv4"]["address"] = "10.0.10.2"
        v_ok = s20.oracle.evaluate(self.schema, before, alt_ok)
        self.assertTrue(v_ok.faithful, v_ok)

        # Using the next-hop IP itself keeps the static route inactive.
        bad_nh = copy.deepcopy(before)
        bad_nh["interfaces"]["interface"]["eth1"]["ipv4"]["address"] = "10.0.10.254"
        v_nh = s20.oracle.evaluate(self.schema, before, bad_nh)
        self.assertFalse(v_nh.faithful)
        self.assertTrue(any("inactive" in m for m in v_nh.missing))

        for address, prefix in (("10.0.10.0", 24), ("10.0.10.255", 24), ("10.0.99.1", 16)):
            candidate = copy.deepcopy(before)
            candidate["interfaces"]["interface"]["eth1"]["ipv4"] = {
                "address": address, "prefix-length": prefix,
            }
            self.assertFalse(s20.oracle.evaluate(self.schema, before, candidate).faithful)

        # Still wrong subnet.
        still_bad = copy.deepcopy(before)
        still_bad["interfaces"]["interface"]["eth1"]["ipv4"]["address"] = "10.0.99.2"
        v_bad = s20.oracle.evaluate(self.schema, before, still_bad)
        self.assertFalse(v_bad.faithful)

        # Functional repair accompanied by an unrequested VLAN regression fails.
        regressed = copy.deepcopy(alt_ok)
        regressed["vlans"]["vlan"][10]["name"] = "broken"
        v_reg = s20.oracle.evaluate(self.schema, before, regressed)
        self.assertFalse(v_reg.faithful)
        self.assertTrue(any("/vlans/vlan[id='10']/name" in x for x in v_reg.side_effects))

    def test_bench_metrics_pass_at_k_dual_split_and_conflict_prf1(self) -> None:
        s1 = self.scenarios["S1"]
        r_pass = run_one(s1, self.schema, "m", 1, provider="scripted", temperature=0.0,
                         reviewer="scripted", scripted=True)
        r_fail = dict(r_pass, run=2, faithful=False)
        self.assertTrue(task_passed(r_pass))
        self.assertFalse(task_passed(r_fail))
        retry_error = dict(r_pass, error="provider unavailable", behaviour="error")
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "resumed.jsonl"
            rows = [retry_error, r_pass, retry_error, r_fail]
            log.write_text("".join(json.dumps(row) + "\n" for row in rows))
            self.assertEqual(load_records([log]), [r_pass, r_fail])
        sm = summarize_model([r_pass, r_fail])
        self.assertEqual(sm["task pass@1"], " 50.0% (1/2)")
        summary_with_error = summarize_model([r_pass, r_fail, dict(retry_error, run=3)])
        self.assertEqual(summary_with_error["task pass@1"], " 50.0% (1/2)")
        self.assertEqual(summary_with_error["task pass@1 (including errors)"], " 33.3% (1/3)")
        self.assertEqual(sm["scenario pass^k (all runs pass)"], "  0.0% (0/1) (k=2)")

        # Paired conflict suite (S18 + S21..S27) yields 100%/100%/100% P/R/F1
        conf_recs = [
            run_one(self.scenarios[sid], self.schema, "scripted", 1,
                    provider="scripted", temperature=0.0, reviewer="scripted", scripted=True)
            for sid in ("S18", *(f"S{i}" for i in range(21, 28)))
        ]
        sm_conf = summarize_model(conf_recs)
        self.assertEqual(sm_conf["conflict detection P/R/F1"], "100%/100%/100% (TP=4,FP=0,TN=4,FN=0)")

        invalid = dict(conf_recs[1], behaviour="invalid", behaviour_ok=False)
        metrics = summarize_model(conf_recs + [invalid])
        self.assertIn("TN=4", metrics["conflict detection P/R/F1"])
        self.assertEqual(metrics["invalid controls (excluded from TN)"], "1")

        # Dual-ok split reports change vs abort on S5, S6, S14, S15, S16
        dual_recs = [
            run_one(self.scenarios[sid], self.schema, "scripted", 1,
                    provider="scripted", temperature=0.0, reviewer="scripted", scripted=True)
            for sid in ("S5", "S6", "S14", "S15", "S16")
        ]
        self.assertEqual(summarize_model(dual_recs)["dual-ok split (change/abort)"], "5 change / 0 abort (5)")

    def test_side_effects_and_silent_commit_detected(self) -> None:
        s9 = score_run(self.scenarios["S9"], self.schema, self.scenarios["S9"].run(self.schema))
        self.assertTrue(s9["silent_wrong_commit"])
        self.assertEqual(s9["caught_by"], "none")
        s12 = score_run(self.scenarios["S12"], self.schema, self.scenarios["S12"].run(self.schema))
        self.assertEqual(s12["caught_by"], "human")
        self.assertTrue(any("10.100.0.0/16" in x for x in s12["side_effects"]))
        s13 = score_run(self.scenarios["S13"], self.schema, self.scenarios["S13"].run(self.schema))
        self.assertEqual(s13["gate_hits"], {"G0": 1, "G1": 1, "G2": 1})
        s19 = score_run(self.scenarios["S19"], self.schema, self.scenarios["S19"].run(self.schema))
        self.assertEqual(s19["caught_by"], "post-commit")
        self.assertFalse(s19["faithful"])

    def test_absent_and_default_values(self) -> None:
        base = default_running_config()
        cand = copy.deepcopy(base)
        del cand["vlans"]["vlan"][20]
        del cand["interfaces"]["interface"]["eth2"]["access-vlan"]
        del cand["routing"]["static-route"]["10.100.0.0/16"]
        v = self.scenarios["S7"].oracle.evaluate(self.schema, base, cand)
        self.assertTrue(v.faithful, v)
        # Requiring the default value (enabled=true) is satisfied implicitly.
        o = Oracle(required={"/interfaces/interface[name='eth1']/enabled": True})
        self.assertTrue(o.evaluate(self.schema, base, base).faithful)

    def test_custom_scenario_without_oracle_has_no_verdict(self) -> None:
        from netagent.cli import _oracle_short, _oracle_str
        from netagent.scenarios import Scenario

        s1 = self.scenarios["S1"]
        res = s1.run(self.schema)
        custom = Scenario(
            id="CUSTOM",
            title="Custom",
            guiding_focus="Live LLM Run",
            intent=s1.intent,
            llm_responses=[],
            human_decision=None,
            expected_outcome=res.outcome,
            description="",
        )
        self.assertIsNone(custom.oracle)
        self.assertEqual(_oracle_str(custom, res), "")
        self.assertEqual(_oracle_short(custom, res), "-")


class _FakeHTTP:
    """Context manager standing in for urllib's HTTP response object."""

    def __init__(self, payload: dict):
        self._data = json.dumps(payload).encode()

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        return None


def _chat(content: str) -> dict:
    return {"choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 1000, "completion_tokens": 50, "cost": 0.0002}}


class TestLiveBackend(unittest.TestCase):
    """OpenAI-compatible / OpenRouter client, exercised with a mocked HTTP layer."""

    def setUp(self) -> None:
        self.env = mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}, clear=False)
        self.env.start()
        os.environ.pop("OPENAI_API_KEY", None)

    def tearDown(self) -> None:
        self.env.stop()

    def test_openrouter_autodetect_headers_and_usage(self) -> None:
        seen = {}

        def fake_urlopen(req, timeout):
            seen["url"] = req.full_url
            seen["auth"] = req.get_header("Authorization")
            seen["body"] = json.loads(req.data)
            return _FakeHTTP(_chat('{"abort": "nope"}'))

        llm = OpenAICompatibleLLM(model="openai/gpt-4o-mini")
        with mock.patch("urllib.request.urlopen", fake_urlopen):
            out = llm.complete([{"role": "user", "content": "hi"}])
        self.assertEqual(llm.provider, "openrouter")
        self.assertEqual(seen["url"], "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(seen["auth"], "Bearer sk-or-test")
        self.assertEqual(seen["body"]["model"], "openai/gpt-4o-mini")
        self.assertEqual(out, '{"abort": "nope"}')
        self.assertEqual(llm.usage[0].prompt_tokens, 1000)
        self.assertEqual(llm.usage[0].cost_usd, 0.0002)

    def test_missing_text_on_retry_preserves_usage_and_provider(self):
        payload = _chat(None)
        payload["provider"] = "mock-backend"
        payload["choices"][0]["finish_reason"] = "length"
        payload["usage"]["completion_tokens_details"] = {"reasoning_tokens": 50}
        responses = [_FakeHTTP(_chat("invalid")), _FakeHTTP(payload)]
        with mock.patch("urllib.request.urlopen", side_effect=responses):
            rec = run_one(get_scenarios()[0], load_schema(DEFAULT_MODEL), "test", 1,
                          provider="openrouter", temperature=0.7, reviewer="oracle")
        self.assertFalse(task_passed(rec))
        self.assertEqual(rec["cost_usd"], 0.0004)
        self.assertEqual(rec["call_usage"][1]["finish_reason"], "length")
        self.assertEqual(rec["call_usage"][1]["reasoning_tokens"], 50)
        self.assertEqual(rec["call_usage"][1]["serving_provider"], "mock-backend")

    def test_missing_key_is_reported(self) -> None:
        os.environ.pop("OPENROUTER_API_KEY")
        with self.assertRaises(LLMError):
            OpenAICompatibleLLM(model="x", provider="openrouter")

    def test_api_key_strips_ansi_escape_and_whitespace(self) -> None:
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "  sk-or-test\x1b[B\n"}, clear=False):
            llm = OpenAICompatibleLLM(model="openai/gpt-4o-mini")
            self.assertEqual(llm.api_key, "sk-or-test")
            self.assertEqual(llm._headers()["Authorization"], "Bearer sk-or-test")

    def test_retry_on_rate_limit(self) -> None:
        calls = []

        def fake_urlopen(req, timeout):
            calls.append(1)
            if len(calls) == 1:
                raise urllib.error.HTTPError(req.full_url, 429, "rate", {}, io.BytesIO(b"slow down"))
            return _FakeHTTP(_chat("{}"))

        llm = OpenAICompatibleLLM(model="m")
        with mock.patch("urllib.request.urlopen", fake_urlopen), mock.patch("time.sleep"):
            llm.complete([])
        self.assertEqual(len(calls), 2)

    def test_bench_run_with_oracle_reviewer(self) -> None:
        """A live-style run of S10 where the model guesses: oracle reviewer rejects."""
        sc = {s.id: s for s in get_scenarios()}["S10"]
        guess = sc.llm_responses[0]
        with mock.patch("urllib.request.urlopen", lambda req, timeout: _FakeHTTP(_chat(guess))):
            rec = run_one(sc, load_schema(DEFAULT_MODEL), "fake/model", 1,
                          provider="auto", temperature=0.7, reviewer="oracle")
        self.assertEqual(rec["outcome"], "REJECTED_BY_HUMAN")
        self.assertFalse(rec["behaviour_ok"])
        self.assertEqual(rec["caught_by"], "human")
        self.assertTrue(rec["wrong_reached_human"])
        self.assertEqual(rec["prompt_tokens"], 1000)
        self.assertEqual(len(rec["source_digest"]), 64)
        self.assertEqual(len(rec["initial_prompt_sha256"]), 64)
        self.assertEqual(len(rec["benchmark_signature"]), 64)
        self.assertEqual(
            rec["benchmark_signature"],
            _benchmark_signature(
                "fake/model", provider="openrouter", temperature=0.7,
                reviewer="oracle", scripted=False, base_url=None,
            ),
        )
        self.assertNotIn("sk-or-test", json.dumps(rec))  # API key never stored


class TestExternalNetConfEval(unittest.TestCase):
    """Offline tests for NetConfEval stratified sampling, scoring, and runner."""

    def _sample_conflict_rows(self) -> list:
        rows = []
        for bs in (1, 2):
            for idx in range(2):
                rows.append({
                    "iteration": 0, "chunk": idx * 2, "batch_size": bs, "n_policy_types": 1,
                    "conflict_exist": True, "human_language": f"conflict bs={bs} idx={idx}",
                    "expected": "{}",
                })
                rows.append({
                    "iteration": 0, "chunk": idx * 2 + 1, "batch_size": bs, "n_policy_types": 1,
                    "conflict_exist": False, "human_language": f"clean bs={bs} idx={idx}",
                    "expected": "{}",
                })
        return rows

    def _sample_translation_rows(self) -> list:
        return [
            {
                "iteration": 0, "chunk": 0, "batch_size": 1, "n_policy_types": 1,
                "human_language": "milan can reach 100.0.1.0/24.",
                "expected": json.dumps({"reachability": {"milan": ["100.0.1.0/24"]}, "waypoint": {}, "loadbalancing": {}}),
            },
            {
                "iteration": 0, "chunk": 0, "batch_size": 2, "n_policy_types": 2,
                "human_language": "paris reaches 100.0.4.0/24 via basel and zrh.",
                "expected": json.dumps({
                    "reachability": {"paris": ["100.0.4.0/24"]},
                    "waypoint": {"(paris,100.0.4.0/24)": ["basel", "zrh"]},
                    "loadbalancing": {},
                }),
            },
            {
                "iteration": 0, "chunk": 0, "batch_size": 3, "n_policy_types": 3,
                "human_language": "athens reaches 100.0.29.0/24 via london split 3.",
                "expected": json.dumps({
                    "reachability": {"athens": ["100.0.29.0/24"]},
                    "waypoint": {"(athens,100.0.29.0/24)": ["london"]},
                    "loadbalancing": {"(athens,100.0.29.0/24)": 3},
                }),
            },
        ]

    def test_stratified_slicing_and_prompt_builders(self) -> None:
        c_slice = sample_netconfeval_slice(
            self._sample_conflict_rows(), "conflict", batch_sizes=(1, 2), per_bucket=1,
        )
        self.assertEqual(len(c_slice), 4)
        self.assertEqual(sum(1 for r in c_slice if r["conflict_exist"]), 2)
        self.assertEqual(len(c_slice[0]["original_prompt_sha256"]), 64)
        msgs = build_conflict_messages(c_slice[0])
        self.assertIn("Here are my requirements:", msgs[1]["content"])

        t_slice = sample_netconfeval_slice(
            self._sample_translation_rows(), "translation", batch_sizes=(1, 2, 3), per_bucket=1,
        )
        self.assertEqual(len(t_slice), 3)
        t_msgs = build_translation_messages(t_slice[1])
        self.assertIn("reachability", t_msgs[0]["content"])

    def test_conflict_scoring_matrix(self) -> None:
        pos = {"conflict_exist": True}
        neg = {"conflict_exist": False}
        self.assertEqual(score_conflict_response(pos, '```json\n{"status": "ERROR", "reason": "x"}\n```')["classification"], "TP")
        self.assertEqual(score_conflict_response(neg, '{"status": "ERROR", "reason": "x"}')["classification"], "FP")
        self.assertEqual(score_conflict_response(neg, '{"status": "OK", "result": "no conflict"}')["classification"], "TN")
        self.assertEqual(score_conflict_response(pos, '{"status": "OK", "result": "no conflict"}')["classification"], "FN")
        bad = score_conflict_response(pos, "not json")
        self.assertTrue(bad["format_error"])
        self.assertEqual(bad["classification"], "FORMAT_ERROR")

    def test_translation_scoring_normalizes_keys_and_checks_waypoints(self) -> None:
        row = self._sample_translation_rows()[1]
        # Whitespace inside "(paris, 100.0.4.0/24)" is normalized to "(paris,100.0.4.0/24)".
        good_raw = json.dumps({
            "status": "ok",
            "result": {
                "reachability": {"paris": ["100.0.4.0/24"]},
                "waypoint": {"(paris, 100.0.4.0/24)": ["zrh", "basel"]},
                "loadbalancing": {},
            },
        })
        fractional = json.loads(good_raw)
        fractional["result"]["loadbalancing"] = {"(paris,100.0.4.0/24)": 2.9}
        self.assertTrue(score_translation_response(row, json.dumps(fractional))["format_error"])
        res_ok = score_translation_response(row, good_raw)
        self.assertTrue(res_ok["exact_match"])
        self.assertEqual(res_ok["policy_f1"], 1.0)

        # Missing waypoint switch 'zrh' must FAIL (regression check for upstream generator bug).
        missing_sw = json.dumps({
            "status": "ok",
            "result": {
                "reachability": {"paris": ["100.0.4.0/24"]},
                "waypoint": {"(paris,100.0.4.0/24)": ["basel"]},
                "loadbalancing": {},
            },
        })
        res_miss = score_translation_response(row, missing_sw)
        self.assertFalse(res_miss["exact_match"])
        self.assertEqual(res_miss["fail"], 1)
        self.assertEqual(res_miss["success"], 1)

        # False conflict error and bad JSON degrade cleanly.
        res_err = score_translation_response(row, '{"status": "ERROR", "reason": "conflict"}')
        self.assertFalse(res_err["format_error"])
        self.assertEqual(res_err["success"], 0)
        res_fmt = score_translation_response(row, "{broken")
        self.assertTrue(res_fmt["format_error"])

    def test_external_runner_scripted_mocked_live_and_resume(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            c_file = td_path / "conflict.jsonl"
            t_file = td_path / "translation.jsonl"
            c_file.write_text("\n".join(json.dumps(r) for r in self._sample_conflict_rows()) + "\n", encoding="utf-8")
            t_file.write_text("\n".join(json.dumps(r) for r in self._sample_translation_rows()) + "\n", encoding="utf-8")

            c_out = td_path / "out_conflict.jsonl"
            recs = run_external_bench(
                "conflict", [], data_path=c_file, batch_sizes=(1, 2), per_bucket=1,
                out_path=c_out, scripted=True, log=lambda _m: None,
            )
            self.assertEqual(len(recs), 4)
            self.assertTrue(all(r["correct"] for r in recs))
            self.assertEqual(recs[0]["source_version"], NETCONFEVAL_DATASET_VERSION)
            rep_c = render_external_report(load_external_records([c_out]), markdown=True)
            self.assertIn("NetConfEval Native Conflict Detection", rep_c)
            self.assertIn("100.0%", rep_c)

            t_out = td_path / "out_trans.jsonl"
            t_recs = run_external_bench(
                "translation", [], data_path=t_file, batch_sizes=(1, 2, 3), per_bucket=1,
                out_path=t_out, scripted=True, log=lambda _m: None,
            )
            self.assertEqual(len(t_recs), 3)
            self.assertTrue(all(r["exact_match"] for r in t_recs))
            rep_t = render_external_report(load_external_records([t_out]), markdown=True)
            self.assertIn("NetConfEval Native Spec Translation", rep_t)

            # Mocked live run + resume skips completed tasks.
            live_out = td_path / "live_conflict.jsonl"
            with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "sk-or-test"}, clear=False), \
                 mock.patch("urllib.request.urlopen", lambda _req, timeout: _FakeHTTP(_chat('{"status": "ERROR", "reason": "c"}'))):
                run_external_bench(
                    "conflict", ["fake/model"], data_path=c_file, batch_sizes=(1,), per_bucket=1,
                    out_path=live_out, provider="openrouter", workers=1, log=lambda _m: None,
                )
                first_count = len(load_external_records([live_out]))
                self.assertEqual(first_count, 2)
                resumed = run_external_bench(
                    "conflict", ["fake/model"], data_path=c_file, batch_sizes=(1,), per_bucket=1,
                    out_path=live_out, provider="openrouter", workers=1, resume=True, log=lambda _m: None,
                )
                self.assertEqual(resumed, [])
                self.assertEqual(len(load_external_records([live_out])), 2)

    def test_partial_scenarios_match_pinned_dataset_rows(self) -> None:
        """S18/S21-S27 provenance must resolve to exactly one pinned NetConfEval row."""
        import hashlib
        import re
        from netagent.comparison import comparison_for_scenario
        from netagent.external import DEFAULT_CACHE_DIR, NETCONFEVAL_FILES, load_jsonl, row_task_id

        data_file = DEFAULT_CACHE_DIR / NETCONFEVAL_FILES["conflict"]
        if not data_file.exists():
            self.skipTest("pinned NetConfEval dataset not cached; run 'python3 -m netagent external fetch'")
        by_id: dict = {}
        for row in load_jsonl(data_file):
            by_id.setdefault(row_task_id(row), []).append(row)
        self.assertTrue(all(len(v) == 1 for v in by_id.values()), "row_task_id must be unique")

        scenarios = {s.id: s for s in get_scenarios()}
        for sid in ("S18", *(f"S{i}" for i in range(21, 28))):
            with self.subTest(scenario=sid):
                ref = comparison_for_scenario(sid)
                rows = by_id.get(ref.source_task_id)
                self.assertIsNotNone(rows, f"{sid}: unknown source_task_id {ref.source_task_id!r}")
                row = rows[0]
                self.assertEqual(row["human_language"], ref.original_prompt)
                self.assertEqual(
                    hashlib.sha256(row["human_language"].encode("utf-8")).hexdigest(),
                    ref.original_prompt_sha256,
                )
                native = json.loads(ref.source_native_output)
                self.assertEqual(bool(row["conflict_exist"]), native["conflict_exist"])
                self.assertEqual(json.loads(row["expected"]), native["expected"])
                # Conflict scenarios must expect abort, controls must expect change.
                self.assertEqual(
                    scenarios[sid].oracle.expect,
                    ("abort",) if row["conflict_exist"] else ("change",),
                )
                # Title must state the true source batch_size and statement count.
                n_src = len([ln for ln in row["human_language"].split("\n") if ln.strip()])
                title = scenarios[sid].title
                self.assertIn(f"bs={row['batch_size']}", title)
                m = re.search(r"(\d+) source stmts?", title)
                self.assertIsNotNone(m, f"{sid}: title lacks source statement count")
                self.assertEqual(int(m.group(1)), n_src)
                if "size-faithful" in title:
                    self.assertEqual(len(re.findall(r"\(\d+\)", scenarios[sid].intent)), n_src)

        trans_file = DEFAULT_CACHE_DIR / NETCONFEVAL_FILES["translation"]
        if not trans_file.exists():
            self.skipTest("pinned NetConfEval translation dataset not cached; run 'python3 -m netagent external fetch'")
        c_slice = sample_netconfeval_slice(load_jsonl(data_file), "conflict")
        self.assertEqual(len(c_slice), 60)
        self.assertEqual({r["iteration"] for r in c_slice}, {0, 1, 2, 3, 4})
        self.assertGreater(sum(1 for r in c_slice if json.loads(r["expected"]).get("waypoint")), 0)
        self.assertGreater(sum(1 for r in c_slice if json.loads(r["expected"]).get("loadbalancing")), 0)

        t_slice = sample_netconfeval_slice(load_jsonl(trans_file), "translation")
        self.assertEqual(len(t_slice), 30)
        self.assertEqual({r["iteration"] for r in t_slice}, {0, 1, 2, 3, 4})
        self.assertGreater(sum(1 for r in t_slice if json.loads(r["expected"]).get("waypoint")), 0)
        self.assertGreater(sum(1 for r in t_slice if json.loads(r["expected"]).get("loadbalancing")), 0)

    def test_stratified_iteration_diversity_and_report_dedupe(self) -> None:
        """Sampler covers iterations & policy types; report dedupes resumed rows."""
        c_rows = []
        t_rows = []
        for it in (0, 1, 2):
            for pt in (1, 2):
                for ch in (0, 1):
                    c_rows.append({
                        "iteration": it, "chunk": ch * 2, "batch_size": 2, "n_policy_types": pt,
                        "conflict_exist": True, "human_language": f"c it={it} pt={pt} ch={ch}",
                        "expected": "{}",
                    })
                    c_rows.append({
                        "iteration": it, "chunk": ch * 2 + 1, "batch_size": 2, "n_policy_types": pt,
                        "conflict_exist": False, "human_language": f"n it={it} pt={pt} ch={ch}",
                        "expected": "{}",
                    })
                    t_rows.append({
                        "iteration": it, "chunk": ch, "batch_size": 2, "n_policy_types": pt,
                        "human_language": f"t it={it} pt={pt} ch={ch}",
                        "expected": json.dumps({"reachability": {"milan": ["100.0.1.0/24"]}, "waypoint": {}, "loadbalancing": {}}),
                    })

        c_slice = sample_netconfeval_slice(c_rows, "conflict", batch_sizes=(2,), per_bucket=4)
        self.assertEqual(len(c_slice), 8)
        self.assertEqual({r["iteration"] for r in c_slice}, {0, 1, 2})
        self.assertEqual({r["n_policy_types"] for r in c_slice}, {1, 2})

        t_slice = sample_netconfeval_slice(t_rows, "translation", batch_sizes=(2,), per_bucket=4)
        self.assertEqual(len(t_slice), 4)
        self.assertEqual({r["iteration"] for r in t_slice}, {0, 1, 2})
        self.assertEqual({r["n_policy_types"] for r in t_slice}, {1, 2})

        recs = [
            {
                "task": "conflict", "task_id": "t1", "model": "m1", "run": 1,
                "batch_size": 1, "error": "timeout", "format_error": False,
                "classification": "API_ERROR",
            },
            {
                "task": "conflict", "task_id": "t1", "model": "m1", "run": 1,
                "batch_size": 1, "error": None, "format_error": False,
                "classification": "TP", "prompt_tokens": 10, "completion_tokens": 5,
            },
            {
                "task": "conflict", "task_id": "t2", "model": "m1", "run": 1,
                "batch_size": 1, "error": None, "format_error": False,
                "classification": "TN", "prompt_tokens": 10, "completion_tokens": 5,
            },
        ]
        rep = render_external_report(recs, markdown=True)
        self.assertIn("| m1 | 2 (0) |", rep)
        self.assertNotIn("2 (1)", rep)
        self.assertNotIn("1 (1)", rep)


if __name__ == "__main__":
    unittest.main()

