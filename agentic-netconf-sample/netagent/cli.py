"""Command-line interface for the agentic NETCONF/YANG sample prototype."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from .datatree import to_xml_string
from .llm import PROVIDERS, LLMError, OpenAICompatibleLLM, ScriptedLLM
from .pipeline import (
    CONDITIONS,
    DEFAULT_CONDITION,
    Outcome,
    PipelineResult,
    ReviewRequest,
    resolve_condition,
    run_pipeline,
)
from .policy import RiskLevel
from .scenarios import Scenario, get_control_scenarios, get_scenarios, make_default_device
from .yang.schema import DEFAULT_MODEL, load_schema
from xml.etree import ElementTree as ET


def _format_step_actor(actor: str) -> str:
    return f"[{actor:<13}]"


def print_scenario_report(sc: Scenario, res: PipelineResult, show_transcript: bool = False) -> None:
    bar = "=" * 78
    print(bar)
    print(f"{sc.id}: {sc.title}")
    from .comparison import comparison_for_scenario

    comparison = comparison_for_scenario(sc.id)
    print(f"Guiding Focus : {sc.guiding_focus}")
    print(f"Source Track  : {comparison.source_dataset} ({comparison.comparability})")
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
    verdict = _oracle_str(sc, res)
    if verdict:
        print(f"Intent oracle: {verdict}")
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


def _oracle_str(sc: Scenario, res: PipelineResult) -> str:
    """Score the (scripted) agent behaviour against the scenario oracle."""
    if sc.oracle is None:
        return ""
    from .bench import behaviour_of
    from .yang.schema import load_schema as _ls

    beh = behaviour_of(res)
    if res.candidate is not None and res.running_before is not None:
        v = sc.oracle.evaluate(_ls(DEFAULT_MODEL), res.running_before, res.candidate)
        if v.faithful:
            return "FAITHFUL candidate"
        return "UNFAITHFUL candidate: " + "; ".join(v.missing + [f"side effect {x}" for x in v.side_effects])
    return f"agent behaviour '{beh}' ({'OK' if sc.oracle.behaviour_ok(beh) else 'WRONG'}, expected {'/'.join(sc.oracle.expect)})"


def _oracle_short(sc: Scenario, res: PipelineResult) -> str:
    if sc.oracle is None:
        return "-"
    from .bench import behaviour_of

    if res.candidate is not None and res.running_before is not None:
        v = sc.oracle.evaluate(load_schema(DEFAULT_MODEL), res.running_before, res.candidate)
        return "ok" if v.faithful else "WRONG"
    return "ok" if sc.oracle.behaviour_ok(behaviour_of(res)) else "WRONG"


def print_summary_table(results: List[tuple]) -> None:
    print("\n" + "=" * 78)
    print("BENCHMARK SUMMARY ACROSS REPRESENTATIVE NETCONF/YANG SCENARIOS")
    print("=" * 78)
    header = (
        f"{'ID':<4} {'Guiding Dimension':<27} {'Turns':<5} "
        f"{'Risk':<8} {'Human':<8} {'Outcome':<18} {'Check':<5} {'Intent':<6}"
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
            f"{risk_str:<8} {hum_str:<8} {res.outcome.value:<18} {'PASS' if ok else 'FAIL':<5} "
            f"{_oracle_short(sc, res):<6}"
        )
    print("-" * 78)
    print(f"Total: {len(results)} scenarios | All matched expected outcome: {all_ok}")
    print("Check  = scripted trace produced the expected pipeline outcome (guardrail test).")
    print("Intent = scripted agent output judged against the scenario's intent oracle.")
    print("NOTE: these are scripted fault-injection traces. To measure real agent")
    print("      behaviour run:  python3 -m netagent bench --model <provider/model>")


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


def _add_llm_args(p: argparse.ArgumentParser, default_temperature: float) -> None:
    p.add_argument(
        "--provider",
        choices=["auto", *PROVIDERS],
        default="auto",
        help="LLM provider (default: auto = openrouter if OPENROUTER_API_KEY is set, else openai)",
    )
    p.add_argument("--base-url", default=None, help="Override the provider's base URL")
    p.add_argument("--temperature", type=float, default=default_temperature,
                   help=f"Sampling temperature (default: {default_temperature})")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="netagent",
        description=(
            "Sample prototype for Topic 4: Agentic Configuration and Change "
            "Management over NETCONF/YANG."
        ),
    )
    sub = parser.add_subparsers(dest="cmd")

    p_all = sub.add_parser("scenarios", help="Run all scripted fault-injection scenarios (default)")
    p_all.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    p_all.add_argument(
        "--transcript", action="store_true", help="Show full NETCONF XML transcripts"
    )

    p_one = sub.add_parser("scenario", help="Run a single scripted scenario by ID (S1..S34)")
    p_one.add_argument("id", help="Scenario ID, e.g. S1, S3, S5, S6")
    p_one.add_argument(
        "--transcript", action="store_true", help="Show full NETCONF XML transcript"
    )
    p_one.add_argument("--json", action="store_true", help="Emit machine-readable JSON")

    sub.add_parser("tree", help="Print the RFC 8340 YANG schema tree for sample-net.yang")
    p_cmp = sub.add_parser(
        "compare",
        help="Print the external-benchmark provenance manifest or pre-benchmark audit",
    )
    p_cmp.add_argument(
        "--audit", action="store_true",
        help="Print the full pre-benchmark external dataset audit table",
    )
    p_cmp.add_argument("--markdown", action="store_true", help="Emit audit tables as Markdown")

    p_run = sub.add_parser(
        "run",
        help="Run the pipeline on a custom intent using an OpenAI-compatible LLM endpoint",
    )
    p_run.add_argument("intent", help="Natural-language configuration change request")
    p_run.add_argument(
        "--model",
        default="gpt-4o-mini",
        help="Model name, e.g. openai/gpt-4o-mini on OpenRouter (default: gpt-4o-mini)",
    )
    _add_llm_args(p_run, default_temperature=0.0)
    p_run.add_argument(
        "--condition",
        choices=list(CONDITIONS),
        default=DEFAULT_CONDITION,
        help=f"Prompt/guardrail condition (default: {DEFAULT_CONDITION})",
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

    p_bench = sub.add_parser(
        "bench",
        help="Live benchmark: run scenarios N times per model and score agent behaviour",
    )
    p_bench.add_argument("--model", action="append", default=[],
                         help="Model to benchmark (repeatable), e.g. --model openai/gpt-4o-mini "
                              "--model meta-llama/llama-3.3-70b-instruct")
    p_bench.add_argument("--runs", type=int, default=5, help="Runs per scenario and model (default: 5)")
    p_bench.add_argument("--scenarios", default=None,
                         help="Comma-separated scenario IDs (default: all), e.g. S1,S9,S12")
    p_bench.add_argument("--reviewer", choices=["oracle", "approve", "reject"], default="oracle",
                         help="Simulated reviewer for MEDIUM+ changes (default: oracle = idealised human)")
    p_bench.add_argument("--condition", action="append", choices=list(CONDITIONS), default=[],
                         help=f"Prompt/guardrail condition (repeatable; default: {DEFAULT_CONDITION})")
    p_bench.add_argument("--workers", type=int, default=4, help="Parallel runs (default: 4)")
    p_bench.add_argument("--out", default=None,
                         help="Output JSONL file (default: results/bench-<timestamp>.jsonl)")
    p_bench.add_argument("--resume", action="store_true",
                         help="Skip (model, scenario, run) triples already present in --out")
    p_bench.add_argument("--scripted", action="store_true",
                         help="Offline dry run with the scripted traces (no API calls)")
    p_bench.add_argument("--markdown", action="store_true", help="Print the final report as Markdown")
    _add_llm_args(p_bench, default_temperature=0.7)

    p_rep = sub.add_parser("report", help="Summarise one or more benchmark JSONL files")
    p_rep.add_argument("files", nargs="+", help="JSONL files written by 'bench'")
    p_rep.add_argument("--markdown", action="store_true", help="Emit Markdown tables")

    p_ext = sub.add_parser(
        "external",
        help="Fetch, evaluate, and report native NetConfEval Step 1 external benchmarks",
    )
    ext_sub = p_ext.add_subparsers(dest="ext_cmd", required=True)

    p_ext_fetch = ext_sub.add_parser("fetch", help="Download pinned NetConfEval JSONL datasets")
    p_ext_fetch.add_argument(
        "--task",
        choices=["conflict", "translation", "all"],
        default="all",
        help="Dataset split to download (default: all)",
    )
    p_ext_fetch.add_argument(
        "--dir",
        default=None,
        help="Destination directory (default: datasets/netconfeval)",
    )
    p_ext_fetch.add_argument("--force", action="store_true", help="Re-download even if cached")

    p_ext_bench = ext_sub.add_parser(
        "bench",
        help="Run native NetConfEval Step 1 evaluation over a stratified slice",
    )
    p_ext_bench.add_argument(
        "--task",
        choices=["conflict", "translation"],
        required=True,
        help="NetConfEval Step 1 task",
    )
    p_ext_bench.add_argument(
        "--model",
        action="append",
        default=[],
        help="Model to evaluate (repeatable)",
    )
    p_ext_bench.add_argument("--runs", type=int, default=1, help="Runs per task and model (default: 1)")
    p_ext_bench.add_argument(
        "--batch-sizes",
        default="1,2,3,5,10",
        help="Comma-separated batch_size buckets to sample (default: 1,2,3,5,10)",
    )
    p_ext_bench.add_argument(
        "--per-bucket",
        type=int,
        default=6,
        help="Tasks per (batch_size, label) bucket (default: 6)",
    )
    p_ext_bench.add_argument("--data", default=None, help="Override path to JSONL dataset file")
    p_ext_bench.add_argument(
        "--out",
        default=None,
        help="Output JSONL file (default: results/ext-<task>-<timestamp>.jsonl)",
    )
    p_ext_bench.add_argument("--resume", action="store_true", help="Skip completed records in --out")
    p_ext_bench.add_argument("--scripted", action="store_true", help="Offline oracle dry run")
    p_ext_bench.add_argument("--workers", type=int, default=4, help="Parallel runs (default: 4)")
    p_ext_bench.add_argument("--markdown", action="store_true", help="Print report as Markdown")
    _add_llm_args(p_ext_bench, default_temperature=0.0)

    p_ext_rep = ext_sub.add_parser("report", help="Summarise external NetConfEval JSONL files")
    p_ext_rep.add_argument("files", nargs="+", help="JSONL files written by 'external bench'")
    p_ext_rep.add_argument("--markdown", action="store_true", help="Emit Markdown tables")

    args = parser.parse_args(argv)
    schema = load_schema(DEFAULT_MODEL)

    if args.cmd == "tree":
        print(schema.tree_text(), end="")
        return 0

    if args.cmd == "compare":
        from .comparison import comparison_manifest, render_comparison_audit

        if args.audit or args.markdown:
            print(render_comparison_audit(markdown=args.markdown))
        else:
            print(json.dumps(comparison_manifest(), indent=2))
        return 0

    if args.cmd == "scenario":
        by_id = {s.id.upper(): s for s in get_scenarios() + get_control_scenarios()}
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

    if args.cmd == "report":
        from .bench import load_records, render_report

        print(render_report(load_records([Path(f) for f in args.files]), markdown=args.markdown))
        return 0

    if args.cmd == "external":
        from .external import (
            DEFAULT_CACHE_DIR,
            fetch_netconfeval,
            load_external_records,
            render_external_report,
            run_external_bench,
        )

        if args.ext_cmd == "fetch":
            tasks = ("conflict", "translation") if args.task == "all" else (args.task,)
            cache_dir = Path(args.dir) if args.dir else DEFAULT_CACHE_DIR
            try:
                manifest = fetch_netconfeval(cache_dir=cache_dir, tasks=tasks, force=args.force)
            except (RuntimeError, ValueError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
            print(json.dumps(manifest, indent=2))
            return 0

        if args.ext_cmd == "report":
            recs = load_external_records([Path(f) for f in args.files])
            print(render_external_report(recs, markdown=args.markdown))
            return 0

        if args.ext_cmd == "bench":
            if not args.scripted and not args.model:
                parser.error("external bench needs at least one --model (or --scripted)")
            try:
                bs_list = [int(x.strip()) for x in args.batch_sizes.split(",") if x.strip()]
                if not bs_list:
                    raise ValueError("--batch-sizes must contain at least one integer")
                out = Path(args.out or f"results/ext-{args.task}-{datetime.now():%Y%m%d-%H%M%S}.jsonl")
                run_external_bench(
                    args.task,
                    args.model,
                    data_path=Path(args.data) if args.data else None,
                    batch_sizes=bs_list,
                    per_bucket=args.per_bucket,
                    runs=args.runs,
                    out_path=out,
                    provider=args.provider,
                    temperature=args.temperature,
                    workers=args.workers,
                    scripted=args.scripted,
                    base_url=args.base_url,
                    resume=args.resume,
                    log=lambda m: print(m, file=sys.stderr, flush=True),
                )
            except (LLMError, ValueError, FileNotFoundError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
            print(render_external_report(load_external_records([out]), markdown=args.markdown))
            print(f"\nRaw records: {out}")
            return 0

    if args.cmd == "bench":
        from .bench import load_records, render_report, run_bench

        if not args.scripted and not args.model:
            parser.error("bench needs at least one --model (or --scripted for an offline dry run)")
        out = Path(args.out or f"results/bench-{datetime.now():%Y%m%d-%H%M%S}.jsonl")
        try:
            run_bench(
                models=args.model, runs=args.runs, out_path=out,
                scenario_ids=args.scenarios.split(",") if args.scenarios else None,
                provider=args.provider, temperature=args.temperature,
                reviewer=args.reviewer, workers=args.workers, scripted=args.scripted,
                base_url=args.base_url, resume=args.resume,
                conditions=args.condition or [DEFAULT_CONDITION],
                log=lambda m: print(m, file=sys.stderr, flush=True),
            )
        except (LLMError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(render_report(load_records([out]), markdown=args.markdown))
        print(f"\nRaw records: {out}")
        return 0

    if args.cmd == "run":
        device = make_default_device(schema)
        spec = resolve_condition(args.condition)
        try:
            llm = OpenAICompatibleLLM(model=args.model, base_url=args.base_url,
                                      provider=args.provider, temperature=args.temperature)
        except (LLMError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if args.approve == "yes":
            cb = lambda _req: True
        elif args.approve == "no":
            cb = lambda _req: False
        else:
            cb = _interactive_approval
        try:
            res = run_pipeline(
                device=device,
                llm=llm,
                intent=args.intent,
                approval_callback=cb,
                approval_threshold=(RiskLevel.MEDIUM if spec.enforce_human_gate else None),
                max_attempts=spec.max_attempts,
                prompt_mode=spec.prompt_mode,
                use_confirmed_commit=spec.use_confirmed_commit,
            )
        except LLMError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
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

