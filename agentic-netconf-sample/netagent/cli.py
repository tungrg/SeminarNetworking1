"""Command-line interface for the agentic NETCONF/YANG sample prototype."""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from .datatree import to_xml_string
from .llm import OpenAICompatibleLLM, ScriptedLLM
from .pipeline import Outcome, PipelineResult, ReviewRequest, run_pipeline
from .policy import RiskLevel
from .scenarios import Scenario, get_scenarios, make_default_device
from .yang.schema import DEFAULT_MODEL, load_schema
from xml.etree import ElementTree as ET


def _format_step_actor(actor: str) -> str:
    return f"[{actor:<13}]"


def print_scenario_report(sc: Scenario, res: PipelineResult, show_transcript: bool = False) -> None:
    bar = "=" * 78
    print(bar)
    print(f"{sc.id}: {sc.title}")
    print(f"Guiding Focus : {sc.guiding_focus}")
    print(f"Operator Intent: \"{sc.intent}\"")
    print("-" * 78)
    for step in res.steps:
        mark = "OK  " if step.passed else "FAIL"
        print(f"  {mark} {_format_step_actor(step.actor)} {step.stage:<34} {step.summary}")
    if res.changes:
        print("  Candidate Diff:")
        for ch in res.changes:
            print(f"    {ch}")
    print("-" * 78)
    risk_str = res.risk.level.name if res.risk else "N/A"
    matched = "PASS" if res.outcome == sc.expected_outcome else "MISMATCH"
    print(
        f"Outcome: {res.outcome.value} (expected {sc.expected_outcome.value} -> {matched}) | "
        f"LLM Attempts: {res.num_attempts} | Risk: {risk_str}"
    )
    if show_transcript:
        print("-" * 78)
        print("NETCONF XML Transcript:")
        for direction, raw_xml in res.netconf_transcript:
            try:
                pretty = to_xml_string(ET.fromstring(raw_xml))
            except Exception:
                pretty = raw_xml
            print(f"--- [{direction}] ---")
            print(pretty)


def print_summary_table(results: List[tuple]) -> None:
    print("\n" + "=" * 78)
    print("BENCHMARK SUMMARY ACROSS REPRESENTATIVE NETCONF/YANG SCENARIOS")
    print("=" * 78)
    header = (
        f"{'ID':<4} {'Guiding Dimension':<27} {'Turns':<5} "
        f"{'Risk':<8} {'Human':<8} {'Outcome':<18} {'Check':<5}"
    )
    print(header)
    print("-" * 78)
    all_ok = True
    for sc, res in results:
        risk_str = res.risk.level.name if res.risk else "-"
        if res.human_approved is None:
            hum_str = "auto/na"
        elif res.human_approved:
            hum_str = "approve"
        else:
            hum_str = "reject"
        ok = res.outcome == sc.expected_outcome
        all_ok = all_ok and ok
        print(
            f"{sc.id:<4} {sc.guiding_focus:<27} {res.num_attempts:<5} "
            f"{risk_str:<8} {hum_str:<8} {res.outcome.value:<18} {'PASS' if ok else 'FAIL':<5}"
        )
    print("-" * 78)
    print(f"Total: {len(results)} scenarios | All matched expected outcome: {all_ok}")


def _interactive_approval(req: ReviewRequest) -> bool:
    print("\n" + "!" * 72)
    print(f"HUMAN APPROVAL REQUIRED (Risk Level: {req.risk.level.name})")
    print("Reasons:")
    for r in req.risk.reasons:
        print(f"  - {r}")
    print(f"Agent Rationale: {req.rationale}")
    print("Candidate Diff:")
    for ch in req.changes:
        print(f"  {ch}")
    print("Proposed <edit-config> XML:")
    print(req.edit_config_xml)
    print("!" * 72)
    ans = input("Approve and apply via confirmed commit? [y/N]: ").strip().lower()
    return ans in ("y", "yes")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="netagent",
        description=(
            "Sample prototype for Topic 4: Agentic Configuration and Change "
            "Management over NETCONF/YANG."
        ),
    )
    sub = parser.add_subparsers(dest="cmd")

    p_all = sub.add_parser("scenarios", help="Run all 8 benchmark scenarios (default)")
    p_all.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    p_all.add_argument(
        "--transcript", action="store_true", help="Show full NETCONF XML transcripts"
    )

    p_one = sub.add_parser("scenario", help="Run a single benchmark scenario by ID (S1..S8)")
    p_one.add_argument("id", help="Scenario ID, e.g. S1, S3, S5, S6")
    p_one.add_argument(
        "--transcript", action="store_true", help="Show full NETCONF XML transcript"
    )
    p_one.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    sub.add_parser("tree", help="Print the RFC 8340 YANG schema tree for sample-net.yang")

    p_run = sub.add_parser(
        "run",
        help="Run the pipeline on a custom intent using an OpenAI-compatible LLM endpoint",
    )
    p_run.add_argument("intent", help="Natural-language configuration change request")
    p_run.add_argument(
        "--model",
        default="gpt-4o-mini",
        help="Model name for the OpenAI-compatible endpoint (default: gpt-4o-mini)",
    )
    p_run.add_argument(
        "--base-url",
        default=None,
        help="OpenAI-compatible base URL (or set OPENAI_BASE_URL)",
    )
    p_run.add_argument(
        "--approve",
        choices=["ask", "yes", "no"],
        default="ask",
        help="Human approval policy for MEDIUM/HIGH/CRITICAL changes (default: ask)",
    )
    p_run.add_argument(
        "--transcript", action="store_true", help="Show full NETCONF XML transcript"
    )

    args = parser.parse_args(argv)
    schema = load_schema(DEFAULT_MODEL)

    if args.cmd == "tree":
        print(schema.tree_text(), end="")
        return 0

    if args.cmd == "scenario":
        by_id = {s.id.upper(): s for s in get_scenarios()}
        sc = by_id.get(args.id.upper())
        if sc is None:
            print(f"Unknown scenario {args.id!r}. Available: {', '.join(by_id)}", file=sys.stderr)
            return 2
        res = sc.run(schema)
        if args.json:
            print(json.dumps({"id": sc.id, **res.to_dict()}, indent=2))
        else:
            print_scenario_report(sc, res, show_transcript=args.transcript)
        return 0 if res.outcome == sc.expected_outcome else 1

    if args.cmd == "run":
        device = make_default_device(schema)
        llm = OpenAICompatibleLLM(model=args.model, base_url=args.base_url)
        if args.approve == "yes":
            cb = lambda _req: True
        elif args.approve == "no":
            cb = lambda _req: False
        else:
            cb = _interactive_approval
        res = run_pipeline(
            device=device,
            llm=llm,
            intent=args.intent,
            approval_callback=cb,
        )
        dummy_sc = Scenario(
            id="CUSTOM",
            title="Custom Operator Request",
            guiding_focus="Live LLM Run",
            intent=args.intent,
            llm_responses=[],
            human_decision=None,
            expected_outcome=res.outcome,
            description="",
        )
        print_scenario_report(dummy_sc, res, show_transcript=args.transcript)
        return 0

    # Default: run all scenarios
    show_json = getattr(args, "json", False)
    show_transcript = getattr(args, "transcript", False)
    pairs = []
    for sc in get_scenarios():
        res = sc.run(schema)
        pairs.append((sc, res))
    if show_json:
        print(
            json.dumps(
                [{"id": sc.id, "title": sc.title, **res.to_dict()} for sc, res in pairs],
                indent=2,
            )
        )
    else:
        for sc, res in pairs:
            print_scenario_report(sc, res, show_transcript=show_transcript)
        print_summary_table(pairs)
    return 0 if all(r.outcome == s.expected_outcome for s, r in pairs) else 1

