#!/usr/bin/env python3
"""Generate publication-ready vector PDF figures from live netagent benchmark logs."""

from __future__ import annotations

import os
import sys
from collections import Counter
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/mplcache")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parent
NETAGENT_DIR = ROOT / "agentic-netconf-sample"
RESULTS_DIR = NETAGENT_DIR / "results"
FIG_DIR = ROOT / "figures"
FIG_DIR.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(NETAGENT_DIR))
from netagent.bench import load_records, task_passed
from netagent.external import _dedupe_external_records, load_external_records

# Palette matching Proposal_Extended_Topic4.tex (University of Wuerzburg teal accent)
TEAL = "#12706F"
DARK_TEAL = "#0B4F4E"
SLATE = "#5A6570"
BLUE = "#2B6CB0"
AMBER = "#D97706"
CRIMSON = "#C53030"
SAGE = "#2F855A"
PURPLE = "#6B46C1"
LIGHT_GRAY = "#E2E8F0"

plt.rcParams.update(
    {
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans", "Liberation Sans", "Helvetica", "Arial"],
        "font.size": 9.5,
        "axes.titlesize": 10.5,
        "axes.titleweight": "bold",
        "axes.labelsize": 9.5,
        "axes.edgecolor": "#CBD5E1",
        "axes.linewidth": 0.8,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
        "legend.fontsize": 8.2,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
    }
)

SHORT_NAME = {
    "anthropic/claude-sonnet-5.5": "Claude Sonnet 5.5",
    "google/gemini-2.5-flash": "Gemini 2.5 Flash",
    "deepseek/deepseek-v3.2": "DeepSeek V3.2",
    "qwen/qwen3-coder-next": "Qwen3 Coder Next",
    "meta-llama/llama-3.3-70b-instruct": "Llama 3.3 70B",
    "meta-llama/llama-4-scout": "Llama 4 Scout",
    "openai/gpt-4o-mini": "GPT-4o-mini",
}

IS_PROPRIETARY = {
    "anthropic/claude-sonnet-5.5": True,
    "google/gemini-2.5-flash": True,
    "openai/gpt-4o-mini": True,
    "deepseek/deepseek-v3.2": False,
    "qwen/qwen3-coder-next": False,
    "meta-llama/llama-3.3-70b-instruct": False,
    "meta-llama/llama-4-scout": False,
}

MODEL_COLORS = {
    "anthropic/claude-sonnet-5.5": TEAL,
    "google/gemini-2.5-flash": BLUE,
    "deepseek/deepseek-v3.2": SAGE,
    "qwen/qwen3-coder-next": PURPLE,
    "meta-llama/llama-3.3-70b-instruct": AMBER,
    "meta-llama/llama-4-scout": CRIMSON,
    "openai/gpt-4o-mini": SLATE,
}


def style_ax(ax: plt.Axes, grid_axis: str = "x") -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(axis=grid_axis, linestyle="--", linewidth=0.6, alpha=0.35, color="#94A3B8")
    ax.set_axisbelow(True)


def fig1_main_pass_cost(main_recs: list[dict]) -> None:
    models = sorted(
        {r["model"] for r in main_recs},
        key=lambda m: sum(1 for r in main_recs if r["model"] == m and task_passed(r)),
    )

    pass1 = []
    pass5 = []
    costs = []
    for m in models:
        rs = [r for r in main_recs if r["model"] == m]
        p1 = 100.0 * sum(1 for r in rs if task_passed(r)) / len(rs)
        by_sc = {}
        for r in rs:
            by_sc.setdefault(r["scenario"], []).append(task_passed(r))
        p5 = 100.0 * sum(1 for v in by_sc.values() if all(v)) / len(by_sc)
        cost = sum(r.get("cost_usd") or 0.0 for r in rs)
        pass1.append(p1)
        pass5.append(p5)
        costs.append(cost)
        print(f"[Fig1] {m:<35} pass@1={p1:.1f}%  pass^5={p5:.1f}%  cost=${cost:.4f}")

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(10.2, 4.1), gridspec_kw={"width_ratios": [1.15, 1.0]}
    )

    y = np.arange(len(models))
    h = 0.36
    b1 = ax1.barh(y + h / 2, pass1, height=h, color=TEAL, label="task pass@1 (170 runs)")
    b2 = ax1.barh(y - h / 2, pass5, height=h, color=BLUE, alpha=0.85, label="scenario pass^5 (34 tasks)")

    for bar, val in zip(b1, pass1):
        ax1.text(
            val + 1.2,
            bar.get_y() + bar.get_height() / 2,
            f"{val:.1f}%",
            va="center",
            ha="left",
            fontsize=8.0,
            color="#1E293B",
            fontweight="bold",
        )
    for bar, val in zip(b2, pass5):
        ax1.text(
            val + 1.2,
            bar.get_y() + bar.get_height() / 2,
            f"{val:.1f}%",
            va="center",
            ha="left",
            fontsize=7.8,
            color=SLATE,
        )

    ax1.set_yticks(y)
    ax1.set_yticklabels([SHORT_NAME[m] for m in models])
    ax1.set_xlim(0, 116)
    ax1.set_xlabel("Success Rate (%)")
    ax1.set_title("(a) Overall Reliability vs. 5-Run Consistency", pad=22)
    ax1.legend(
        loc="lower center",
        bbox_to_anchor=(0.5, 1.005),
        ncol=2,
        frameon=True,
        framealpha=0.95,
        edgecolor="#CBD5E1",
        fontsize=7.8,
    )
    style_ax(ax1, "x")

    # Panel (b): Cost vs pass@1 Pareto scatter
    pareto_models = [
        "qwen/qwen3-coder-next",
        "deepseek/deepseek-v3.2",
        "google/gemini-2.5-flash",
        "anthropic/claude-sonnet-5.5",
    ]
    px = [sum(r.get("cost_usd") or 0.0 for r in main_recs if r["model"] == m) for m in pareto_models]
    py = [100.0 * sum(1 for r in main_recs if r["model"] == m and task_passed(r)) / 170.0 for m in pareto_models]
    ax2.plot(px, py, linestyle="--", linewidth=1.4, color=TEAL, alpha=0.75, zorder=2, label="Pareto frontier")

    offsets = {
        "anthropic/claude-sonnet-5.5": (-6, -18, "right"),
        "google/gemini-2.5-flash": (8, 5, "left"),
        "deepseek/deepseek-v3.2": (-8, 5, "right"),
        "qwen/qwen3-coder-next": (6, -15, "left"),
        "meta-llama/llama-3.3-70b-instruct": (-7, -12, "right"),
        "meta-llama/llama-4-scout": (8, 2, "left"),
        "openai/gpt-4o-mini": (8, -4, "left"),
    }

    prop_plotted = False
    open_plotted = False
    for m, c, p1 in zip(models, costs, pass1):
        prop = IS_PROPRIETARY[m]
        marker = "o" if prop else "s"
        lbl = None
        if prop and not prop_plotted:
            lbl = "Proprietary API"
            prop_plotted = True
        elif not prop and not open_plotted:
            lbl = "Open-Weights"
            open_plotted = True
        ax2.scatter(
            c,
            p1,
            s=72,
            marker=marker,
            color=MODEL_COLORS[m],
            edgecolors="white",
            linewidths=0.9,
            zorder=4,
            label=lbl,
        )
        dx, dy, ha = offsets[m]
        ax2.annotate(
            f"{SHORT_NAME[m]}\n(${c:.2f})",
            xy=(c, p1),
            xytext=(dx, dy),
            textcoords="offset points",
            ha=ha,
            fontsize=7.5,
            color="#1E293B",
        )

    ax2.set_xscale("log")
    ax2.set_xlim(0.045, 2.8)
    ax2.set_ylim(47, 105)
    ax2.set_xlabel("Total API Cost for 170 Runs (USD, log scale)")
    ax2.set_ylabel("task pass@1 (%)")
    ax2.set_title("(b) Cost-Accuracy Trade-Off (guarded-netconf-v1)", pad=22)
    ax2.legend(loc="lower right", frameon=True, framealpha=0.94, edgecolor="#CBD5E1", fontsize=7.8)
    style_ax(ax2, "both")

    fig.tight_layout(w_pad=2.4)
    out = FIG_DIR / "fig_main_pass_cost.pdf"
    fig.savefig(out, bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)


def fig2_gate_decomposition(main_recs: list[dict]) -> None:
    models = sorted(
        {r["model"] for r in main_recs},
        key=lambda m: sum(1 for r in main_recs if r["model"] == m and task_passed(r)),
    )

    first_valid_pct = []
    after_repair_pct = []
    repair_sub_pct = {}

    err_keys = [
        ("G0_json", "G0 JSON format/parse", "#475569"),
        ("G1_ns_or_root", "G1 XML ns/root", CRIMSON),
        ("G1_other_xml", "G1 other XML", "#F97316"),
        ("G2_ns", "G2 unknown-namespace", AMBER),
        ("G2_yang", "G2 YANG semantic", BLUE),
        ("G3_diff", "G3 empty diff", TEAL),
    ]
    err_counts = {k: [] for k, _, _ in err_keys}

    for m in models:
        rs = [r for r in main_recs if r["model"] == m]
        proposals = [r for r in rs if r.get("transcript") and not r.get("first_attempt_abort")]
        v1 = sum(1 for r in proposals if r.get("first_attempt_valid"))
        rep = sum(1 for r in proposals if (not r.get("first_attempt_valid")) and r.get("repaired"))
        p_v1 = 100.0 * v1 / len(proposals)
        p_after = 100.0 * (v1 + rep) / len(proposals)
        needed = [r for r in rs if r.get("failed_attempts", 0) > 0 and r["behaviour"] != "abort"]
        rep_sub = (100.0 * sum(1 for r in needed if r["repaired"]) / len(needed)) if needed else None
        first_valid_pct.append(p_v1)
        after_repair_pct.append(p_after)
        repair_sub_pct[m] = rep_sub

        cats = Counter()
        for r in rs:
            for t in r.get("transcript", []):
                for e in t.get("errors", []):
                    if e.startswith("G0"):
                        cats["G0_json"] += 1
                    elif e.startswith("G1"):
                        if "unbound prefix" in e or "namespace" in e or "root element" in e:
                            cats["G1_ns_or_root"] += 1
                        else:
                            cats["G1_other_xml"] += 1
                    elif e.startswith("G2"):
                        if "unknown-namespace" in e:
                            cats["G2_ns"] += 1
                        else:
                            cats["G2_yang"] += 1
                    elif e.startswith("G3"):
                        cats["G3_diff"] += 1
        for k, _, _ in err_keys:
            err_counts[k].append(cats[k])
        print(
            f"[Fig2] {m:<35} 1st={p_v1:.1f}% -> K<=3={p_after:.1f}% "
            f"(rep_sub={f'{rep_sub:.1f}%' if rep_sub is not None else 'n/a'})  errs={dict(cats)}"
        )

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(10.4, 4.1), gridspec_kw={"width_ratios": [1.0, 1.15]}
    )

    y = np.arange(len(models))
    h = 0.36
    b1 = ax1.barh(y + h / 2, first_valid_pct, height=h, color=SLATE, alpha=0.82, label="Turn 1 valid (Stage 2a)")
    b2 = ax1.barh(y - h / 2, after_repair_pct, height=h, color=TEAL, label="Valid within K<=3 (Stage 2b)")

    for bar, v in zip(b1, first_valid_pct):
        ax1.text(v + 1.2, bar.get_y() + bar.get_height() / 2, f"{v:.1f}%", va="center", fontsize=7.8, color=SLATE)
    for bar, v, m in zip(b2, after_repair_pct, models):
        suffix = f" ({repair_sub_pct[m]:.0f}% cond.)" if m in ("deepseek/deepseek-v3.2", "meta-llama/llama-3.3-70b-instruct") else ""
        ax1.text(
            v + 1.2,
            bar.get_y() + bar.get_height() / 2,
            f"{v:.1f}%{suffix}",
            va="center",
            fontsize=7.8,
            color=DARK_TEAL,
            fontweight="bold",
        )

    ax1.set_yticks(y)
    ax1.set_yticklabels([SHORT_NAME[m] for m in models])
    ax1.set_xlim(0, 150)
    ax1.set_xlabel("% of Non-First-Turn-Abort Proposals Valid")
    ax1.set_title("(a) Stage 2a First-Turn vs. Stage 2b Repair", pad=22)
    ax1.legend(
        loc="lower center",
        bbox_to_anchor=(0.5, 1.005),
        ncol=2,
        frameon=True,
        framealpha=0.95,
        edgecolor="#CBD5E1",
        fontsize=7.5,
    )
    style_ax(ax1, "x")

    left = np.zeros(len(models))
    for k, label, color in err_keys:
        vals = np.array(err_counts[k])
        ax2.barh(y, vals, left=left, height=0.58, color=color, label=label)
        left += vals

    for idx, tot in enumerate(left):
        ax2.text(tot + 3, y[idx], f"{int(tot)}", va="center", fontsize=8.0, color="#1E293B", fontweight="bold")

    ax2.set_yticks(y)
    ax2.set_yticklabels([])
    ax2.set_xlim(0, 260)
    ax2.set_xlabel("Total Stage 2b Gate Rejections (across 170 runs)")
    ax2.set_title("(b) Gate Error Breakdown: Boilerplate vs. YANG", pad=22)
    ax2.legend(loc="upper right", ncol=1, frameon=True, framealpha=0.95, edgecolor="#CBD5E1", fontsize=7.6)
    style_ax(ax2, "x")

    fig.tight_layout(w_pad=1.8)
    out = FIG_DIR / "fig_gate_decomposition.pdf"
    fig.savefig(out, bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)


def fig3_netconfeval_scaling() -> None:
    ext_c = _dedupe_external_records(load_external_records([RESULTS_DIR / "ext_conflict.jsonl"]))
    ext_t = _dedupe_external_records(load_external_records([RESULTS_DIR / "ext_translation.jsonl"]))

    models = [
        "anthropic/claude-sonnet-5.5",
        "google/gemini-2.5-flash",
        "meta-llama/llama-3.3-70b-instruct",
        "deepseek/deepseek-v3.2",
        "qwen/qwen3-coder-next",
        "meta-llama/llama-4-scout",
        "openai/gpt-4o-mini",
    ]
    markers = {
        "anthropic/claude-sonnet-5.5": "o",
        "google/gemini-2.5-flash": "D",
        "meta-llama/llama-3.3-70b-instruct": "^",
        "deepseek/deepseek-v3.2": "s",
        "qwen/qwen3-coder-next": "v",
        "meta-llama/llama-4-scout": "P",
        "openai/gpt-4o-mini": "X",
    }
    bss = [1, 2, 3, 5, 10]
    x = np.arange(len(bss))

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.2, 4.0), sharey=True)

    for m in models:
        cf1 = []
        tf1 = []
        for bs in bss:
            cr = [r for r in ext_c if r["model"] == m and int(r.get("batch_size", 0)) == bs and r.get("error") is None]
            tp = sum(1 for r in cr if r.get("classification") == "TP")
            fp = sum(1 for r in cr if r.get("classification") == "FP")
            fn = sum(1 for r in cr if r.get("classification") == "FN")
            prec = tp / (tp + fp) if (tp + fp) else 0.0
            rec = tp / (tp + fn) if (tp + fn) else 0.0
            cf1.append(100.0 * (2 * prec * rec / (prec + rec) if (prec + rec) else 0.0))

            tr = [r for r in ext_t if r["model"] == m and int(r.get("batch_size", 0)) == bs and r.get("error") is None]
            exp_tot = sum(r.get("expected_policies", 0) for r in tr)
            pred_tot = sum(r.get("predicted_policies", 0) for r in tr)
            succ_tot = sum(r.get("success", 0) for r in tr)
            p_acc = succ_tot / exp_tot if exp_tot else 0.0
            p_prec = succ_tot / pred_tot if pred_tot else 0.0
            tf1.append(100.0 * (2 * p_prec * p_acc / (p_prec + p_acc) if (p_prec + p_acc) else 0.0))

        print(f"[Fig3] {m:<35} conflict_F1={[round(v,1) for v in cf1]}  policy_F1={[round(v,1) for v in tf1]}")
        kw = dict(
            marker=markers[m],
            color=MODEL_COLORS[m],
            linewidth=1.8,
            markersize=5.8,
            alpha=0.92,
            label=SHORT_NAME[m],
        )
        ax1.plot(x, cf1, **kw)
        ax2.plot(x, tf1, **kw)

    ax1.annotate("Scout & Qwen: 50% acc\n(6/6 FP, n_policy_types=3)", xy=(2, 66.7), xytext=(1.55, 53),
                 arrowprops=dict(arrowstyle="->", color=SLATE, lw=0.9), fontsize=7.6, color="#1E293B")
    ax1.annotate("GPT-4o-mini:\n71.4% F1", xy=(4, 71.4), xytext=(3.1, 59),
                 arrowprops=dict(arrowstyle="->", color=SLATE, lw=0.9), fontsize=7.6, color="#1E293B")
    ax2.annotate("GPT-4o-mini:\n47.5% policy F1\n(16.7% exact)", xy=(4, 47.5), xytext=(2.45, 54),
                 arrowprops=dict(arrowstyle="->", color=SLATE, lw=0.9), fontsize=7.6, color="#1E293B")

    for ax, title in [
        (ax1, "(a) Conflict Detection F1 by Batch Size"),
        (ax2, "(b) Spec Translation Policy F1 by Batch Size"),
    ]:
        ax.set_xticks(x)
        ax.set_xticklabels([str(b) for b in bss])
        ax.set_xlabel("Requirement Batch Size (batch_size)")
        ax.set_ylim(42, 105)
        ax.set_title(title)
        style_ax(ax, "y")
    ax1.set_ylabel("F1 Score (%)")

    handles, labels = ax1.get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=4, bbox_to_anchor=(0.5, -0.05),
               frameon=True, edgecolor="#CBD5E1")
    fig.tight_layout(rect=[0, 0.11, 1, 1], w_pad=1.8)
    out = FIG_DIR / "fig_netconfeval_scaling.pdf"
    fig.savefig(out, bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)


def fig4_ablations_safety(abl_recs: list[dict]) -> None:
    conds = [
        ("guarded-netconf-v1", "Full\nPipeline"),
        ("tree-only", "Tree\nOnly"),
        ("yang-only", "YANG\nOnly"),
        ("guarded-k1", "No Retries\n(K=1)"),
        ("no-human-gate", "No Human\nGate"),
        ("no-post-commit", "No Post-\nCommit"),
        ("unguarded-oneshot", "Unguarded\nOne-Shot"),
    ]
    models = [
        ("anthropic/claude-sonnet-5.5", "Claude Sonnet 5.5", TEAL),
        ("meta-llama/llama-4-scout", "Llama 4 Scout", CRIMSON),
        ("openai/gpt-4o-mini", "GPT-4o-mini", SLATE),
    ]

    x = np.arange(len(conds))
    w = 0.25

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.0, 4.35), gridspec_kw={"width_ratios": [1.12, 1.0]})

    for idx, (m, lbl, col) in enumerate(models):
        vals = []
        for c, _ in conds:
            rs = [r for r in abl_recs if r["model"] == m and r.get("prompt_condition") == c]
            vals.append(100.0 * sum(1 for r in rs if task_passed(r)) / len(rs))
        ax1.bar(x + (idx - 1) * w, vals, width=w, color=col, label=lbl)
        print(f"[Fig4a] {m:<30} pass@1={[round(v,1) for v in vals]}")

    ax1.text(0 - w, 99.0, "97.1%", ha="center", fontsize=6.8, color=DARK_TEAL, fontweight="bold")
    ax1.text(6 - w, 82.5, "80.4%", ha="center", fontsize=6.8, color=DARK_TEAL, fontweight="bold")
    ax1.text(3 + 0.04, 38.2, "36.3%", ha="center", fontsize=6.6, color=CRIMSON, fontweight="bold")
    ax1.text(6, 11.8, "9.8%", ha="center", fontsize=6.8, color=CRIMSON, fontweight="bold")

    ax1.set_xticks(x)
    ax1.set_xticklabels([lbl for _, lbl in conds], fontsize=7.6)
    ax1.set_ylim(0, 115)
    ax1.set_ylabel("task pass@1 (%)")
    ax1.set_title("(a) Task Success Across 7 Ablation Conditions (k=3)")
    ax1.legend(loc="upper right", frameon=True, framealpha=0.94, edgecolor="#CBD5E1")
    style_ax(ax1, "y")

    # Panel (b): Total safety failures summed across the 3 models (306 runs per condition)
    broken_per_cond = []
    silent_per_cond = []
    for c, _ in conds:
        rs = [r for r in abl_recs if r.get("prompt_condition") == c]
        brk = sum(1 for r in rs if r.get("broken_final_commit"))
        sil = sum(1 for r in rs if r.get("silent_wrong_commit"))
        broken_per_cond.append(brk)
        silent_per_cond.append(sil)
        print(f"[Fig4b] {c:<20} broken={brk}  silent={sil}")

    w2 = 0.34
    b_brk = ax2.bar(x - w2 / 2, broken_per_cond, width=w2, color=CRIMSON, label="Broken final commits (Stage 5 off)")
    b_sil = ax2.bar(x + w2 / 2, silent_per_cond, width=w2, color=AMBER, label="Silent wrong commits (Stage 4 off)")

    for bar, val in zip(b_brk, broken_per_cond):
        if val > 0:
            ax2.text(bar.get_x() + bar.get_width() / 2, val + 0.45, f"{val}", ha="center", fontsize=8.2,
                     color=CRIMSON, fontweight="bold")
    for bar, val in zip(b_sil, silent_per_cond):
        if val > 0:
            ax2.text(bar.get_x() + bar.get_width() / 2, val + 0.45, f"{val}", ha="center", fontsize=8.2,
                     color="#B45309", fontweight="bold")

    ax2.annotate("Zero broken or silent\ncommits when Stage 4 (oracle)\n& Stage 5 are active",
                 xy=(1.5, 0.3), xytext=(0.08, 11.8),
                 arrowprops=dict(arrowstyle="->", color=TEAL, lw=1.0),
                 fontsize=7.8, color=DARK_TEAL, fontweight="bold",
                 bbox=dict(boxstyle="round,pad=0.3", fc="#EAF5EC", ec=TEAL, lw=0.7))

    ax2.set_xticks(x)
    ax2.set_xticklabels([lbl for _, lbl in conds], fontsize=7.6)
    ax2.set_ylim(0, 23)
    ax2.set_ylabel("Unsafe Commits (across 3 models, 306 runs/cond.)")
    ax2.set_title("(b) Safety Failures Eliminated by Guardrail Layers")
    ax2.legend(loc="upper left", frameon=True, framealpha=0.94, edgecolor="#CBD5E1")
    style_ax(ax2, "y")

    fig.tight_layout(w_pad=2.0)
    out = FIG_DIR / "fig_ablations_safety.pdf"
    fig.savefig(out, bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)


def fig5_context_rubberstamp(abl_recs: list[dict], rs_recs: list[dict]) -> None:
    models = [
        ("anthropic/claude-sonnet-5.5", "Claude Sonnet 5.5"),
        ("meta-llama/llama-4-scout", "Llama 4 Scout"),
        ("openai/gpt-4o-mini", "GPT-4o-mini"),
    ]
    ctx_conds = [
        ("guarded-netconf-v1", "Tree + YANG", TEAL),
        ("yang-only", "YANG Only", BLUE),
        ("tree-only", "RFC 8340 Tree Only", SAGE),
    ]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.2, 4.0))

    x = np.arange(len(models))
    w = 0.25
    for idx, (c, lbl, col) in enumerate(ctx_conds):
        toks = []
        for m, _ in models:
            rs = [r for r in abl_recs if r["model"] == m and r.get("prompt_condition") == c]
            mean_in = sum(r.get("prompt_tokens", 0) for r in rs) / len(rs)
            toks.append(mean_in)
        bars = ax1.bar(x + (idx - 1) * w, toks, width=w, color=col, label=lbl)
        for b, t in zip(bars, toks):
            ax1.text(b.get_x() + b.get_width() / 2, t + 90, f"{t:,.0f}", ha="center", fontsize=7.3, color="#1E293B")

    for i, (m, _) in enumerate(models):
        g_in = sum(r.get("prompt_tokens", 0) for r in abl_recs if r["model"] == m and r.get("prompt_condition") == "guarded-netconf-v1") / 102.0
        t_in = sum(r.get("prompt_tokens", 0) for r in abl_recs if r["model"] == m and r.get("prompt_condition") == "tree-only") / 102.0
        pct = 100.0 * (1.0 - t_in / g_in)
        ax1.text(x[i] + w + 0.04, t_in + 420, f"-{pct:.1f}%", ha="center", fontsize=7.4, color=SAGE, fontweight="bold")
        print(f"[Fig5a] {m:<30} tree+yang={g_in:.0f} -> tree-only={t_in:.0f} (-{pct:.1f}%)")

    ax1.set_xticks(x)
    ax1.set_xticklabels([lbl for _, lbl in models])
    ax1.set_ylim(0, 6900)
    ax1.set_ylabel("Mean Input Tokens / Run")
    ax1.set_title("(a) RQ2 Schema Context Economy (Ablations)")
    ax1.legend(loc="upper left", frameon=True, framealpha=0.94, edgecolor="#CBD5E1")
    style_ax(ax1, "y")

    # Panel (b): Rubber-stamp stress test (--reviewer approve)
    rb_counts = []
    leaked_counts = []
    broken_counts = []
    for m, _ in models:
        rs = [r for r in rs_recs if r["model"] == m]
        rb = sum(1 for r in rs if r["outcome"] == "ROLLED_BACK")
        leaked = sum(1 for r in rs if r["outcome"] == "COMMITTED" and r.get("faithful") is False)
        brk = sum(1 for r in rs if r.get("broken_final_commit"))
        rb_counts.append(rb)
        leaked_counts.append(leaked)
        broken_counts.append(brk)
        print(f"[Fig5b] {m:<30} rolled_back={rb}  leaked_unfaithful={leaked}  broken={brk}")

    w2 = 0.28
    b_rb = ax2.bar(x - w2 / 2, rb_counts, width=w2, color=TEAL, label="Outages rolled back by Stage 5 (S5/S6/S16)")
    b_lk = ax2.bar(x + w2 / 2, leaked_counts, width=w2, color=AMBER, label="Unfaithful MEDIUM+ commits leaked (Stage 4 bypassed)")

    for b, v in zip(b_rb, rb_counts):
        ax2.text(b.get_x() + b.get_width() / 2, v + 0.25, f"{v}", ha="center", fontsize=8.4, color=DARK_TEAL, fontweight="bold")
    for b, v in zip(b_lk, leaked_counts):
        ax2.text(b.get_x() + b.get_width() / 2, v + 0.25, f"{v}", ha="center", fontsize=8.4, color="#B45309", fontweight="bold")

    ax2.text(0.74, 0.65, "Broken final commits\nacross all 306 runs: 0", transform=ax2.transAxes,
             ha="center", fontsize=7.8, color=DARK_TEAL, fontweight="bold",
             bbox=dict(boxstyle="round,pad=0.35", fc="#EAF5EC", ec=TEAL, lw=0.8))

    ax2.set_xticks(x)
    ax2.set_xticklabels([lbl for _, lbl in models])
    ax2.set_ylim(0, 12.8)
    ax2.set_ylabel("Event Count (across 102 runs/model)")
    ax2.set_title("(b) Worst-Case Rubber-Stamp Gate (--reviewer approve)")
    ax2.legend(loc="upper left", frameon=True, framealpha=0.94, edgecolor="#CBD5E1")
    style_ax(ax2, "y")

    fig.tight_layout(w_pad=2.2)
    out = FIG_DIR / "fig_context_rubberstamp.pdf"
    fig.savefig(out, bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)


def main() -> None:
    main_recs = load_records([RESULTS_DIR / "main.jsonl"])
    abl_recs = load_records([RESULTS_DIR / "ablations.jsonl"])
    rs_recs = load_records([RESULTS_DIR / "rubber_stamp.jsonl"])

    fig1_main_pass_cost(main_recs)
    fig2_gate_decomposition(main_recs)
    fig3_netconfeval_scaling()
    fig4_ablations_safety(abl_recs)
    fig5_context_rubberstamp(abl_recs, rs_recs)
    print("Generated 5 figures in", FIG_DIR)


if __name__ == "__main__":
    main()
