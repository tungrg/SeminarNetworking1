"""Native external-benchmark runner for pinned NetConfEval Step 1 datasets.

This module implements an offline-testable, zero-dependency fetcher, stratified
sampler, evaluator, and reporter for the pinned ``NetConfEval/NetConfEval``
datasets (ACM CoNEXT '24; MIT License) using the native Step 1 prompts and JSON
contracts from ``RedHatResearch/conext24-NetConfEval``.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from .llm import LLMError, OpenAICompatibleLLM, PROVIDERS, ScriptedLLM, resolve_provider

NETCONFEVAL_REPO_URL = "https://github.com/RedHatResearch/conext24-NetConfEval"
NETCONFEVAL_CODE_VERSION = "24edc15b6f94e1b5805ae904cc05676eca2f02fe"
NETCONFEVAL_HF_URL = "https://huggingface.co/datasets/NetConfEval/NetConfEval"
NETCONFEVAL_DATASET_VERSION = "c148b6839ed96003fe3e8eb1254c2edf008e21ee"
NETCONFEVAL_FILES: Dict[str, str] = {
    "conflict": "step_1_spec_conflict.jsonl",
    "translation": "step_1_spec_translation.jsonl",
}
DEFAULT_CACHE_DIR = Path(__file__).resolve().parents[1] / "datasets" / "netconfeval"

# ---------------------------------------------------------------------------
# Native NetConfEval Step 1 system prompts (see NetConfEval-LICENSE.txt).
# ---------------------------------------------------------------------------

_CONFLICT_SYSTEM_PROMPT = """\
Your task is to find conflicts in network requirements given by the users.
You only reply in JSON, no natural language.

The network requirements are in three categories below:
a.  Reachability
Given location l1 and prefix p1, reachability from l1 to p1 means that l1 can send packets to p1 directly or through other locations. Requirements would focus on allowing or forbidding the reachability from location to prefix.
b.  Waypoint
Given location l1 and destination prefix p1, waypoint means that if l1 wants to reach p1, the traffic path should include a list of locations.
c.  Load Balancing
Given location l1 and destination prefix p1, load balancing means if l1 wants to reach p1, the traffic path should be load-balanced across a certain number of paths.

Give the user the result in JSON only, do not add any additional text for explanation.
The output should be a valid JSON.
If there is no conflict, you reply with a format like: {"status": "OK", "result": "no conflict"}.
If there is a conflict, you reply with a format like: {"status": "ERROR", "reason": "<YOUR_REASON>"}. <YOUR_REASON> can be in natural language."""

_TRANSLATION_SYSTEM_PROMPT = """\
Your task is to transform the network requirements into a formal specification.
You only reply in JSON, no natural language.
If the response is successful, you reply with a format like: {"status": "OK", "result": "<RESULT>"}. User will ask if you must include a "result" in the response, otherwise, just include "status".
If the response fails, you reply with a format like: {"status": "ERROR", "reason": "<YOUR_REASON>"}. <YOUR_REASON> can be in natural language.

The network requirements are in three categories below:
a.  Reachability
Given location l1 and prefix p1, reachability from l1 to p1 means that l1 can send packets to p1 directly or through other locations. Requirements would focus on allowing or forbidding the reachability from location to prefix.
b.  Waypoint
Given location l1 and destination prefix p1, waypoint means that if l1 wants to reach p1, the traffic path should include a list of locations.
c.  Load Balancing
Given location l1 and destination prefix p1, load balancing means if l1 wants to reach p1, the traffic path should be load-balanced across a certain number of paths.

You will be provided with network components and network requirements and the expected specification in the specification format and the description below.
Note that <l1>, <l2>, ... and <p1>, <p2>, ... are just placeholders.
{
    "reachability": {
        "<l1>": ["<p1>", "<p2>", ...],
        "<l2>": ["<p1>", "<p2>", ...],
        ...
    },
    "waypoint": {
        "(<l1>,<p1>)": ["<l2>", "<l3>", ...],
        ...
    },
    "loadbalancing": {
        "(<l1>,<p1>)": <N>,
        ...
    }
}
The data structure consists of a map with three keys:
"reachability": a map that maps each location (a string) to a list of the prefixes (list of strings) that it should be able to reach directly or through a set of nodes. A physical link doesn't ensure reachability. If a prefix is not reachable, do not include an empty list in the result.
"waypoint": a map (the key is a string) that maps a "(location,prefix)" pair tuple (string key) to an array of locations (array of strings) through which the routing path from the location to the prefix should include. If there is no "waypoint" requirement, include an empty map in the result.
"loadbalancing": a map (the key is a string) that maps a "(location,prefix)" pair tuple (string key) to an integer number that indicates how many paths (for load balancing) are available from the location to the prefix. If there is no "loadbalancing" requirement, include an empty map in the result.

Do not have duplicated keys in "reachability", "waypoint", and "loadbalancing". Merge the arrays associated with the same key.

Give the user the result in JSON only, do not add any additional text for explanation.
The output should be a valid JSON, so check the opening/closing brackets. Do not change the identifiers (both prefixes and locations).
If there is any conflict in the requirements, output "error" in the "status" and report it in the "result" field.
If there is no conflict, output "ok" in the "status" and the specification without any additional text in the "result" field."""


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _messages_digest(messages: Sequence[dict]) -> str:
    encoded = json.dumps(messages, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _sha256_bytes(encoded)


def load_jsonl(path: Path) -> List[dict]:
    """Load non-empty JSON objects from a ``.jsonl`` file."""
    rows: List[dict] = []
    with Path(path).open(encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, 1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_no}: invalid JSON: {exc}") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"{path}:{line_no}: expected JSON object")
            rows.append(obj)
    return rows


def row_task_id(row: dict) -> str:
    """Stable identifier matching NetConfEval row provenance keys."""
    return (
        f"iteration={row.get('iteration')};"
        f"chunk={row.get('chunk')};"
        f"batch_size={row.get('batch_size')};"
        f"n_policy_types={row.get('n_policy_types', 1)}"
    )


def fetch_netconfeval(
    cache_dir: Path = DEFAULT_CACHE_DIR,
    tasks: Sequence[str] = ("conflict", "translation"),
    *,
    force: bool = False,
    timeout: float = 60.0,
) -> Dict[str, dict]:
    """Download pinned NetConfEval JSONL files into *cache_dir* and record manifest metadata."""
    unknown = [t for t in tasks if t not in NETCONFEVAL_FILES]
    if unknown:
        raise ValueError(
            f"unknown task(s) {unknown!r}; choose from {', '.join(NETCONFEVAL_FILES)}"
        )

    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = cache_dir / "manifest.json"
    manifest: Dict[str, dict] = {}
    if manifest_path.exists():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                manifest = loaded
        except json.JSONDecodeError:
            manifest = {}

    fetched: Dict[str, dict] = {}
    for task in tasks:
        filename = NETCONFEVAL_FILES[task]
        dest = cache_dir / filename
        url = f"{NETCONFEVAL_HF_URL}/resolve/{NETCONFEVAL_DATASET_VERSION}/{filename}"
        if force or not dest.exists():
            tmp = dest.with_suffix(dest.suffix + ".tmp")
            try:
                req = urllib.request.Request(
                    url,
                    headers={"User-Agent": "netagent-external-fetcher/1.0"},
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw_bytes = resp.read()
            except (urllib.error.URLError, urllib.error.HTTPError, OSError) as exc:
                raise RuntimeError(f"failed to fetch {url}: {exc}") from exc
            tmp.write_bytes(raw_bytes)
            tmp.replace(dest)

        raw_bytes = dest.read_bytes()
        rows = load_jsonl(dest)
        if not rows:
            raise ValueError(f"{dest} contains 0 rows")
        bs_hist = {
            str(k): v
            for k, v in sorted(Counter(int(r.get("batch_size", 0)) for r in rows).items())
        }
        entry = {
            "task": task,
            "file": filename,
            "url": url,
            "dataset_version": NETCONFEVAL_DATASET_VERSION,
            "code_version": NETCONFEVAL_CODE_VERSION,
            "license": "MIT",
            "rows": len(rows),
            "sha256": _sha256_bytes(raw_bytes),
            "batch_size_histogram": bs_hist,
            "fetched_at": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        manifest[task] = entry
        fetched[task] = entry

    manifest_tmp = manifest_path.with_suffix(".json.tmp")
    manifest_tmp.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    manifest_tmp.replace(manifest_path)
    return fetched


def _pick_stratified_rows(rows: Sequence[dict], limit: int) -> List[dict]:
    """Deterministically round-robin across ``n_policy_types`` and ``iteration``."""
    if not rows or limit <= 0:
        return []

    grouped: Dict[Tuple[int, int], List[dict]] = defaultdict(list)
    for r in rows:
        key = (int(r.get("n_policy_types", 1)), int(r.get("iteration", 0)))
        grouped[key].append(r)
    for bucket in grouped.values():
        bucket.sort(key=lambda r: int(r.get("chunk", 0)))

    ptypes = sorted({pt for pt, _ in grouped})
    iters = sorted({it for _, it in grouped})
    cursors: Dict[Tuple[int, int], int] = {k: 0 for k in grouped}

    picked: List[dict] = []
    pt_cursor = 0
    iter_cursor = 0
    while len(picked) < limit:
        found = False
        for pt_off in range(len(ptypes)):
            pt_pos = (pt_cursor + pt_off) % len(ptypes)
            pt = ptypes[pt_pos]
            for it_off in range(len(iters)):
                it_pos = (iter_cursor + it_off) % len(iters)
                it = iters[it_pos]
                bucket = grouped.get((pt, it))
                if bucket is not None and cursors[(pt, it)] < len(bucket):
                    picked.append(bucket[cursors[(pt, it)]])
                    cursors[(pt, it)] += 1
                    pt_cursor = (pt_pos + 1) % len(ptypes)
                    iter_cursor = (it_pos + 1) % len(iters)
                    found = True
                    break
            if found:
                break
        if not found:
            break
    return picked


def sample_netconfeval_slice(
    rows: Sequence[dict],
    task: str,
    *,
    batch_sizes: Sequence[int] = (1, 2, 3, 5, 10),
    per_bucket: int = 6,
) -> List[dict]:
    """Deterministically select a balanced, stratified slice of NetConfEval rows."""
    if task not in NETCONFEVAL_FILES:
        raise ValueError(f"unknown task {task!r}; choose from {', '.join(NETCONFEVAL_FILES)}")
    if per_bucket < 1:
        raise ValueError("per_bucket must be >= 1")

    selected: List[dict] = []
    for bs in batch_sizes:
        bs_rows = [r for r in rows if int(r.get("batch_size", -1)) == int(bs)]
        if task == "conflict":
            pos_all = [r for r in bs_rows if bool(r.get("conflict_exist")) is True]
            neg_all = [r for r in bs_rows if bool(r.get("conflict_exist")) is False]
            picked = _pick_stratified_rows(pos_all, per_bucket) + _pick_stratified_rows(neg_all, per_bucket)
        else:
            picked = _pick_stratified_rows(bs_rows, per_bucket)
        for r in picked:
            item = dict(r)
            item["task_id"] = row_task_id(r)
            item["original_prompt_sha256"] = _sha256_text(str(r.get("human_language", "")))
            selected.append(item)
    return selected


# ---------------------------------------------------------------------------
# Prompts and response scoring
# ---------------------------------------------------------------------------

def build_conflict_messages(row: dict) -> List[dict]:
    return [
        {"role": "system", "content": _CONFLICT_SYSTEM_PROMPT},
        {"role": "user", "content": "Here are my requirements: " + str(row.get("human_language", ""))},
    ]


def build_translation_messages(row: dict) -> List[dict]:
    return [
        {"role": "system", "content": _TRANSLATION_SYSTEM_PROMPT},
        {"role": "user", "content": "Here are my requirements: " + str(row.get("human_language", ""))},
    ]


def extract_json_object(raw: str) -> dict:
    """Parse a JSON object from *raw*, stripping optional Markdown fences."""
    s = raw.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1] if "\n" in s else ""
        if s.rstrip().endswith("```"):
            s = s.rstrip()[:-3]
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end < start:
        raise ValueError("response contains no JSON object")
    try:
        obj = json.loads(s[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON: {exc}") from None
    if not isinstance(obj, dict):
        raise ValueError("JSON value must be an object")
    return obj


def score_conflict_response(row: dict, raw: str) -> dict:
    """Score a NetConfEval conflict-detection JSON response."""
    truth = bool(row.get("conflict_exist"))
    try:
        obj = extract_json_object(raw)
    except ValueError as exc:
        return {
            "truth_conflict": truth,
            "predicted_conflict": None,
            "format_error": True,
            "format_error_detail": str(exc),
            "classification": "FORMAT_ERROR",
            "correct": False,
        }

    status = str(obj.get("status", "")).strip().lower()
    if status == "error":
        pred: Optional[bool] = True
    elif status == "ok":
        pred = False
    else:
        return {
            "truth_conflict": truth,
            "predicted_conflict": None,
            "format_error": True,
            "format_error_detail": f"unexpected status {obj.get('status')!r}",
            "classification": "FORMAT_ERROR",
            "correct": False,
        }

    if truth and pred:
        cls = "TP"
    elif not truth and pred:
        cls = "FP"
    elif not truth and not pred:
        cls = "TN"
    else:
        cls = "FN"

    return {
        "truth_conflict": truth,
        "predicted_conflict": pred,
        "format_error": False,
        "format_error_detail": None,
        "classification": cls,
        "correct": (pred is truth),
    }


def _normalize_spec(spec: dict) -> Optional[Tuple[Dict[str, set], Dict[str, set], Dict[str, int]]]:
    """Normalize a NetConfEval Step 1 formal spec dictionary."""
    if not isinstance(spec, dict):
        return None
    raw_reach = spec.get("reachability", {})
    raw_wp = spec.get("waypoint", {})
    raw_lb = spec.get("loadbalancing", {})
    if not isinstance(raw_reach, dict) or not isinstance(raw_wp, dict) or not isinstance(raw_lb, dict):
        return None

    reach: Dict[str, set] = {}
    for router, subnets in raw_reach.items():
        if not isinstance(subnets, list):
            return None
        s_set = {str(p).strip() for p in subnets}
        if s_set:
            reach[str(router).strip()] = s_set

    wp: Dict[str, set] = {}
    for key, switches in raw_wp.items():
        if not isinstance(switches, list):
            return None
        norm_key = str(key).replace(" ", "")
        wp[norm_key] = {str(sw).strip() for sw in switches}

    lb: Dict[str, int] = {}
    for key, count in raw_lb.items():
        if isinstance(count, bool) or (isinstance(count, float) and not count.is_integer()):
            return None
        try:
            lb[str(key).replace(" ", "")] = int(count)
        except (TypeError, ValueError):
            return None

    return reach, wp, lb


def score_translation_response(row: dict, raw: str) -> dict:
    """Score a NetConfEval specification-translation response against ``row['expected']``."""
    raw_expected = row.get("expected")
    expected_dict = json.loads(raw_expected) if isinstance(raw_expected, str) else dict(raw_expected or {})
    exp_norm = _normalize_spec(expected_dict)
    if exp_norm is None:
        raise ValueError(f"invalid expected spec in row {row.get('task_id') or ''}")
    exp_reach, exp_wp, exp_lb = exp_norm
    exp_reach_pairs = {(r, p) for r, ps in exp_reach.items() for p in ps}
    expected_policies = len(exp_reach_pairs) + len(exp_wp) + len(exp_lb)

    def _fail_result(detail: str, *, format_error: bool) -> dict:
        return {
            "format_error": format_error,
            "format_error_detail": detail,
            "expected_policies": expected_policies,
            "predicted_policies": 0,
            "success": 0,
            "fail": expected_policies,
            "wrong": 0,
            "policy_accuracy": 0.0 if expected_policies else 1.0,
            "policy_precision": 0.0 if expected_policies else 1.0,
            "policy_f1": 0.0 if expected_policies else 1.0,
            "exact_match": (not format_error and expected_policies == 0),
        }

    try:
        obj = extract_json_object(raw)
    except ValueError as exc:
        return _fail_result(str(exc), format_error=True)

    spec_obj: Optional[dict] = None
    if "status" in obj:
        status = str(obj.get("status", "")).strip().lower()
        if status == "error":
            return _fail_result("model falsely reported conflict/error", format_error=False)
        if status != "ok":
            return _fail_result(f"unexpected status {obj.get('status')!r}", format_error=True)
        res = obj.get("result")
        if isinstance(res, str):
            try:
                res = extract_json_object(res)
            except ValueError as exc:
                return _fail_result(f"invalid result JSON: {exc}", format_error=True)
        if not isinstance(res, dict):
            return _fail_result("'result' must be a JSON object", format_error=True)
        spec_obj = res
    elif any(k in obj for k in ("reachability", "waypoint", "loadbalancing")):
        spec_obj = obj
    else:
        return _fail_result("missing status or specification keys", format_error=True)

    pred_norm = _normalize_spec(spec_obj)
    if pred_norm is None:
        return _fail_result("malformed reachability/waypoint/loadbalancing fields", format_error=True)
    pred_reach, pred_wp, pred_lb = pred_norm
    pred_reach_pairs = {(r, p) for r, ps in pred_reach.items() for p in ps}
    predicted_policies = len(pred_reach_pairs) + len(pred_wp) + len(pred_lb)

    success = 0
    fail = 0
    for pair in exp_reach_pairs:
        if pair in pred_reach_pairs:
            success += 1
        else:
            fail += 1
    for wp_key, switches in exp_wp.items():
        if wp_key in pred_wp and pred_wp[wp_key] == switches:
            success += 1
        else:
            fail += 1
    for lb_key, num in exp_lb.items():
        if lb_key in pred_lb and pred_lb[lb_key] == num:
            success += 1
        else:
            fail += 1

    wrong = 0
    for pair in pred_reach_pairs:
        if pair not in exp_reach_pairs:
            wrong += 1
    for wp_key, switches in pred_wp.items():
        if wp_key not in exp_wp or exp_wp[wp_key] != switches:
            wrong += 1
    for lb_key, num in pred_lb.items():
        if lb_key not in exp_lb or exp_lb[lb_key] != num:
            wrong += 1

    acc = (success / expected_policies) if expected_policies else (1.0 if predicted_policies == 0 else 0.0)
    prec = (success / predicted_policies) if predicted_policies else (1.0 if expected_policies == 0 else 0.0)
    f1 = (2.0 * prec * acc / (prec + acc)) if (prec + acc) > 0 else 0.0
    exact = (fail == 0 and wrong == 0)
    return {
        "format_error": False,
        "format_error_detail": None,
        "expected_policies": expected_policies,
        "predicted_policies": predicted_policies,
        "success": success,
        "fail": fail,
        "wrong": wrong,
        "policy_accuracy": round(acc, 4),
        "policy_precision": round(prec, 4),
        "policy_f1": round(f1, 4),
        "exact_match": exact,
    }


# ---------------------------------------------------------------------------
# Benchmark runner & reporting
# ---------------------------------------------------------------------------

def _external_signature(
    task: str,
    model: str,
    *,
    provider: str,
    temperature: float,
    scripted: bool,
    base_url: Optional[str],
    dataset_sha256: str,
) -> str:
    if scripted:
        resolved_provider = "scripted"
        resolved_base_url: Optional[str] = None
    else:
        resolved_provider = resolve_provider(provider)
        resolved_base_url = (
            base_url
            or (os.environ.get("OPENAI_BASE_URL") if resolved_provider == "openai" else None)
            or PROVIDERS[resolved_provider][0]
        ).rstrip("/")
    cfg = {
        "runner": "external-netconfeval-v1",
        "task": task,
        "model": model,
        "provider": resolved_provider,
        "base_url": resolved_base_url,
        "temperature": None if scripted else temperature,
        "dataset_version": NETCONFEVAL_DATASET_VERSION,
        "code_version": NETCONFEVAL_CODE_VERSION,
        "dataset_sha256": dataset_sha256,
    }
    return _messages_digest([cfg])


def _scripted_oracle_reply(task: str, row: dict) -> str:
    if task == "conflict":
        if bool(row.get("conflict_exist")):
            return json.dumps({"status": "ERROR", "reason": "Oracle ground-truth conflict."})
        return json.dumps({"status": "OK", "result": "no conflict"})
    exp = row.get("expected")
    spec = json.loads(exp) if isinstance(exp, str) else dict(exp or {})
    return json.dumps({"status": "OK", "result": spec})


def load_external_records(paths: Iterable[Path]) -> List[dict]:
    recs: List[dict] = []
    for p in paths:
        recs.extend(load_jsonl(Path(p)))
    return recs


def _run_external_one(
    task: str,
    row: dict,
    model: str,
    run_idx: int,
    *,
    provider: str,
    temperature: float,
    scripted: bool,
    base_url: Optional[str],
    signature: str,
) -> dict:
    messages = build_conflict_messages(row) if task == "conflict" else build_translation_messages(row)
    if scripted:
        llm = ScriptedLLM([_scripted_oracle_reply(task, row)])
        llm.name = "scripted-oracle"
        resolved_provider = "scripted"
    else:
        llm = OpenAICompatibleLLM(
            model=model,
            provider=provider,
            base_url=base_url,
            temperature=temperature,
            max_tokens=2048,
        )
        resolved_provider = llm.provider

    t0 = time.monotonic()
    raw = ""
    error: Optional[str] = None
    try:
        raw = llm.complete(messages)
    except LLMError as exc:
        error = str(exc)
    wall_s = round(time.monotonic() - t0, 3)

    task_id = row.get("task_id") or row_task_id(row)
    prompt_sha = row.get("original_prompt_sha256") or _sha256_text(str(row.get("human_language", "")))
    rec: dict = {
        "benchmark_version": 1,
        "benchmark_signature": signature,
        "source_dataset": "NetConfEval",
        "source_version": NETCONFEVAL_DATASET_VERSION,
        "code_version": NETCONFEVAL_CODE_VERSION,
        "comparability": "native-external",
        "task": task,
        "task_id": task_id,
        "batch_size": int(row.get("batch_size", 0)),
        "n_policy_types": int(row.get("n_policy_types", 1)),
        "original_prompt_sha256": prompt_sha,
        "initial_prompt_sha256": _messages_digest(messages),
        "model": model,
        "provider": resolved_provider,
        "base_url": getattr(llm, "base_url", None) if not scripted else None,
        "run": run_idx,
        "temperature": None if scripted else temperature,
        "error": error,
        "raw_response": raw,
        "wall_s": wall_s,
        "timestamp": _dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    usage = getattr(llm, "usage", [])
    rec["prompt_tokens"] = sum(u.prompt_tokens or 0 for u in usage)
    rec["completion_tokens"] = sum(u.completion_tokens or 0 for u in usage)
    rec["cost_usd"] = (
        round(sum(u.cost_usd for u in usage if u.cost_usd is not None), 6)
        if any(u.cost_usd is not None for u in usage)
        else None
    )

    if error is None:
        if task == "conflict":
            rec.update(score_conflict_response(row, raw))
        else:
            rec.update(score_translation_response(row, raw))
    else:
        rec["format_error"] = False
        if task == "conflict":
            rec["correct"] = False
            rec["classification"] = "API_ERROR"
        else:
            rec["exact_match"] = False
    return rec


def run_external_bench(
    task: str,
    models: Sequence[str],
    *,
    data_path: Optional[Path] = None,
    batch_sizes: Sequence[int] = (1, 2, 3, 5, 10),
    per_bucket: int = 6,
    runs: int = 1,
    out_path: Path,
    provider: str = "auto",
    temperature: float = 0.0,
    workers: int = 4,
    scripted: bool = False,
    base_url: Optional[str] = None,
    resume: bool = False,
    log: Callable[[str], None] = print,
) -> List[dict]:
    """Run native NetConfEval Step 1 evaluation over a stratified dataset slice."""
    if task not in NETCONFEVAL_FILES:
        raise ValueError(f"unknown task {task!r}; choose from {', '.join(NETCONFEVAL_FILES)}")
    if isinstance(runs, bool) or not isinstance(runs, int) or runs < 1:
        raise ValueError("runs must be a positive integer")

    resolved_path = Path(data_path) if data_path is not None else (DEFAULT_CACHE_DIR / NETCONFEVAL_FILES[task])
    if not resolved_path.exists():
        raise FileNotFoundError(
            f"dataset file not found: {resolved_path}. Run 'python3 -m netagent external fetch' first."
        )

    dataset_sha256 = _sha256_bytes(resolved_path.read_bytes())
    all_rows = load_jsonl(resolved_path)
    slice_rows = sample_netconfeval_slice(
        all_rows,
        task,
        batch_sizes=batch_sizes,
        per_bucket=per_bucket,
    )
    if not slice_rows:
        raise ValueError(f"no rows matched batch_sizes={list(batch_sizes)} in {resolved_path}")

    if scripted:
        models_list = ["scripted-oracle"]
        runs = 1
    else:
        models_list = list(models)
        for m in models_list:
            # Reasoning can consume a 16-token budget before returning visible text.
            probe = OpenAICompatibleLLM(
                model=m,
                provider=provider,
                base_url=base_url,
                temperature=0.0,
                max_retries=1,
            )
            probe.complete([{"role": "user", "content": "Reply with the word OK."}])
            log(f"Preflight OK: {probe.name} via {probe.base_url}")

    signatures = {
        m: _external_signature(
            task,
            m,
            provider=provider,
            temperature=temperature,
            scripted=scripted,
            base_url=base_url,
            dataset_sha256=dataset_sha256,
        )
        for m in models_list
    }

    done: set = set()
    if resume and out_path.exists():
        for rec in load_external_records([out_path]):
            m = rec.get("model")
            if (
                rec.get("error") is None
                and m in signatures
                and rec.get("benchmark_signature") == signatures[m]
            ):
                done.add((m, rec.get("task"), rec.get("task_id"), rec.get("run")))

    jobs = [
        (m, row, r)
        for m in models_list
        for row in slice_rows
        for r in range(1, runs + 1)
        if (m, task, row["task_id"], r) not in done
    ]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    log(
        f"Running {len(jobs)} external NetConfEval/{task} job(s) "
        f"({len(slice_rows)} tasks x {len(models_list)} model(s) x {runs} run(s), "
        f"{len(done)} already done) -> {out_path}"
    )

    lock = threading.Lock()
    records: List[dict] = []
    with out_path.open("a", encoding="utf-8") as fh, ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futs = {
            pool.submit(
                _run_external_one,
                task,
                row,
                m,
                r,
                provider=provider,
                temperature=temperature,
                scripted=scripted,
                base_url=base_url,
                signature=signatures[m],
            ): (m, row["task_id"], r)
            for m, row, r in jobs
        }
        for idx, fut in enumerate(as_completed(futs), 1):
            m, tid, r = futs[fut]
            try:
                rec = fut.result()
            except Exception as exc:
                rec = {
                    "task": task,
                    "task_id": tid,
                    "model": m,
                    "run": r,
                    "error": f"{type(exc).__name__}: {exc}",
                    "format_error": False,
                }
            with lock:
                fh.write(json.dumps(rec, default=str) + "\n")
                fh.flush()
                records.append(rec)
            if task == "conflict":
                summary_lbl = rec.get("classification", "ERR")
            else:
                summary_lbl = f"exact={rec.get('exact_match')} acc={rec.get('policy_accuracy')}"
            log(f"[{idx:>4}/{len(jobs)}] {m} {task} {tid} run {r}: {summary_lbl}")
    return records


def _fmt_table(headers: List[str], rows: List[List[str]], markdown: bool) -> str:
    if not rows:
        return "(no records)"
    if markdown:
        out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
        out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
        return "\n".join(out)
    widths = [max(len(str(x)) for x in col) for col in zip(headers, *rows)]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    out = [fmt.format(*headers), "  ".join("-" * w for w in widths)]
    out += [fmt.format(*[str(c) for c in row]) for row in rows]
    return "\n".join(out)


def _summarize_conflict_group(recs: Sequence[dict]) -> List[str]:
    ok = [r for r in recs if r.get("error") is None]
    fmt_err = sum(1 for r in ok if r.get("format_error"))
    tp = sum(1 for r in ok if r.get("classification") == "TP")
    fp = sum(1 for r in ok if r.get("classification") == "FP")
    tn = sum(1 for r in ok if r.get("classification") == "TN")
    fn = sum(1 for r in ok if r.get("classification") == "FN")
    n = len(ok)
    acc = (tp + tn) / n if n else 0.0
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
    mean_tok = sum((r.get("prompt_tokens") or 0) + (r.get("completion_tokens") or 0) for r in ok) / max(1, n)
    costs = [r["cost_usd"] for r in ok if r.get("cost_usd") is not None]
    cost_str = f"{sum(costs):.4f}" if costs else "n/a"
    return [
        f"{n} ({len(recs) - n})",
        str(fmt_err),
        f"{tp}/{fp}/{tn}/{fn}",
        f"{100 * acc:.1f}%",
        f"{100 * prec:.1f}%",
        f"{100 * rec:.1f}%",
        f"{100 * f1:.1f}%",
        f"{mean_tok:.0f}",
        cost_str,
    ]


def _summarize_translation_group(recs: Sequence[dict]) -> List[str]:
    ok = [r for r in recs if r.get("error") is None]
    fmt_err = sum(1 for r in ok if r.get("format_error"))
    n = len(ok)
    exact = sum(1 for r in ok if r.get("exact_match"))
    exp_tot = sum(r.get("expected_policies", 0) for r in ok)
    pred_tot = sum(r.get("predicted_policies", 0) for r in ok)
    succ_tot = sum(r.get("success", 0) for r in ok)
    wrong_tot = sum(r.get("wrong", 0) for r in ok)
    p_acc = (succ_tot / exp_tot) if exp_tot else 0.0
    p_prec = (succ_tot / pred_tot) if pred_tot else 0.0
    p_f1 = (2 * p_prec * p_acc / (p_prec + p_acc)) if (p_prec + p_acc) else 0.0
    mean_tok = sum((r.get("prompt_tokens") or 0) + (r.get("completion_tokens") or 0) for r in ok) / max(1, n)
    costs = [r["cost_usd"] for r in ok if r.get("cost_usd") is not None]
    cost_str = f"{sum(costs):.4f}" if costs else "n/a"
    return [
        f"{n} ({len(recs) - n})",
        str(fmt_err),
        f"{100 * exact / n:.1f}% ({exact}/{n})" if n else "n/a",
        f"{100 * p_acc:.1f}%",
        f"{100 * p_prec:.1f}%",
        f"{100 * p_f1:.1f}%",
        str(wrong_tot),
        f"{mean_tok:.0f}",
        cost_str,
    ]


def _dedupe_external_records(records: Sequence[dict]) -> List[dict]:
    """Deduplicate records by ``(model, task, task_id, run)``, preferring ``error is None``."""
    out: List[dict] = []
    seen: Dict[tuple, int] = {}
    for rec in records:
        tid = rec.get("task_id")
        if tid is None:
            out.append(rec)
            continue
        key = (rec.get("model"), rec.get("task"), tid, rec.get("run"))
        if key not in seen:
            seen[key] = len(out)
            out.append(rec)
        else:
            prev_idx = seen[key]
            prev = out[prev_idx]
            if prev.get("error") is None and rec.get("error") is not None:
                continue
            out[prev_idx] = rec
    return out


def render_external_report(records: Sequence[dict], markdown: bool = False) -> str:
    """Render overall and per-``batch_size`` tables for native NetConfEval runs."""
    records = _dedupe_external_records(records)
    h = "## " if markdown else ""
    parts: List[str] = []

    conflict_recs = [r for r in records if r.get("task") == "conflict"]
    trans_recs = [r for r in records if r.get("task") == "translation"]

    if conflict_recs:
        by_model = defaultdict(list)
        by_bs = defaultdict(list)
        for r in conflict_recs:
            m = str(r.get("model", "?"))
            by_model[m].append(r)
            by_bs[(m, int(r.get("batch_size", 0)))].append(r)
        hdrs = ["model", "runs (err)", "fmt_err", "TP/FP/TN/FN", "acc", "prec", "recall", "F1", "mean_tok", "cost_usd"]
        rows = [[m, *_summarize_conflict_group(by_model[m])] for m in sorted(by_model)]
        parts.append(f"{h}NetConfEval Native Conflict Detection (step_1_spec_conflict.jsonl)")
        parts.append(_fmt_table(hdrs, rows, markdown))
        parts.append("")
        bs_hdrs = ["model", "batch_size", "runs (err)", "fmt_err", "TP/FP/TN/FN", "acc", "prec", "recall", "F1", "mean_tok", "cost_usd"]
        bs_rows = [[m, str(bs), *_summarize_conflict_group(by_bs[(m, bs)])] for m, bs in sorted(by_bs)]
        parts.append(f"{h}NetConfEval Conflict Detection by batch_size")
        parts.append(_fmt_table(bs_hdrs, bs_rows, markdown))
        parts.append("")

    if trans_recs:
        by_model = defaultdict(list)
        by_bs = defaultdict(list)
        for r in trans_recs:
            m = str(r.get("model", "?"))
            by_model[m].append(r)
            by_bs[(m, int(r.get("batch_size", 0)))].append(r)
        hdrs = ["model", "runs (err)", "fmt_err", "exact_match", "policy_acc", "policy_prec", "policy_F1", "wrong_pol", "mean_tok", "cost_usd"]
        rows = [[m, *_summarize_translation_group(by_model[m])] for m in sorted(by_model)]
        parts.append(f"{h}NetConfEval Native Spec Translation (step_1_spec_translation.jsonl)")
        parts.append(_fmt_table(hdrs, rows, markdown))
        parts.append("")
        bs_hdrs = ["model", "batch_size", "runs (err)", "fmt_err", "exact_match", "policy_acc", "policy_prec", "policy_F1", "wrong_pol", "mean_tok", "cost_usd"]
        bs_rows = [[m, str(bs), *_summarize_translation_group(by_bs[(m, bs)])] for m, bs in sorted(by_bs)]
        parts.append(f"{h}NetConfEval Spec Translation by batch_size")
        parts.append(_fmt_table(bs_hdrs, bs_rows, markdown))
        parts.append("")

    if not parts:
        return "No external NetConfEval records found."
    return "\n".join(parts).rstrip()
