"""Unit and integration test suite for the netagent prototype."""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path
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

    def test_all_eight_scenarios_match_expected_outcomes(self) -> None:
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
        }
        self.assertEqual(set(self.scenarios), set(expected_meta))
        for sid, (exp_out, exp_turns, exp_risk, exp_human, mutates) in expected_meta.items():
            with self.subTest(scenario=sid):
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


if __name__ == "__main__":
    unittest.main()

