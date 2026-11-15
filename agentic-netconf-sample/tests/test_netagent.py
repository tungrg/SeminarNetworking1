"""Unit and integration test suite for the netagent prototype."""

from __future__ import annotations

import copy
import io
import json
import os
import sys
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
from netagent.datatree import (
    DataError,
    build_xml,
    diff_trees,
    parse_data,
    validate_tree,
)
from netagent.device import Clock, NetconfDevice
from netagent.bench import run_one, score_run
from netagent.llm import LLMError, OpenAICompatibleLLM
from netagent.oracle import Oracle
from netagent.pipeline import Outcome
from netagent.policy import RiskLevel
from netagent.scenarios import (
    MODEL_NS,
    default_running_config,
    get_scenarios,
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


class TestBenchmarkScenarios(unittest.TestCase):
    def setUp(self) -> None:
        self.schema = load_schema(DEFAULT_MODEL)
        self.scenarios = {s.id: s for s in get_scenarios()}

    def test_all_scenarios_match_expected_outcomes(self) -> None:
        baseline = default_running_config()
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
        wrong = {"S9", "S10", "S11", "S12", "S13"}  # injected agent misbehaviour
        for sid, sc in self.scenarios.items():
            with self.subTest(scenario=sid):
                rec = score_run(sc, self.schema, sc.run(self.schema))
                correct = rec["behaviour_ok"] and rec["faithful"] is not False
                self.assertEqual(not correct, sid in wrong, rec)

    def test_side_effects_and_silent_commit_detected(self) -> None:
        s9 = score_run(self.scenarios["S9"], self.schema, self.scenarios["S9"].run(self.schema))
        self.assertTrue(s9["silent_wrong_commit"])
        self.assertEqual(s9["caught_by"], "none")
        s12 = score_run(self.scenarios["S12"], self.schema, self.scenarios["S12"].run(self.schema))
        self.assertEqual(s12["caught_by"], "human")
        self.assertTrue(any("10.100.0.0/16" in x for x in s12["side_effects"]))
        s13 = score_run(self.scenarios["S13"], self.schema, self.scenarios["S13"].run(self.schema))
        self.assertEqual(s13["gate_hits"], {"G0": 1, "G1": 1, "G2": 1})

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
        self.assertNotIn("sk-or-test", json.dumps(rec))  # API key never stored


if __name__ == "__main__":
    unittest.main()

