#!/usr/bin/env python3
"""Generate publication-ready vector PDF figures from live netagent benchmark logs."""

from __future__ import annotations

import json
import os
import sys
from collections import Counter
from pathlib import Path

os.environ.setdefault("MPLCONFIGDIR", "/tmp/mplcache")

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
NETAGENT_DIR = ROOT / "agentic-netconf-sample"
RESULTS_DIR = NETAGENT_DIR / "results"
FIG_DIR = ROOT / "figures"
FIG_DIR.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(NETAGENT_DIR))
from netagent.bench import load_records, task_passed
from netagent.external import _dedupe_external_records, load_external_records

# Palette matching University of Wuerzburg Seminar Topic 4 teal accent
TEAL = "#12706F"
DARK_TEAL = "#0B4F4E"
CYAN_TEAL = "#0E7490"
SLATE = "#5A6570"
BLUE = "#2B6CB0"
AMBER = "#D97706"
CRIMSON = "#C53030"
SAGE = "#2F855A"
PURPLE = "#7E22CE"
VIOLET = "#4F46E5"
MAGENTA = "#BE185D"
LIGHT_GRAY = "#E2E8F0"

plt.rcParams.update(
    {
        "font.family": "sans-serif",
        "font.sans-serif": ["DejaVu Sans", "Liberation Sans", "Helvetica", "Arial"],
        "font.size": 9.3,
        "axes.titlesize": 10.2,
        "axes.titleweight": "bold",
        "axes.labelsize": 9.2,
        "axes.edgecolor": "#CBD5E1",
        "axes.linewidth": 0.8,
        "xtick.labelsize": 8.4,
        "ytick.labelsize": 8.4,
        "legend.fontsize": 8.0,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
    }
)

SHORT_NAME = {
    "meta/muse-glimmer-1.5": "Muse Glimmer 1.5",
    "anthropic/claude-sonnet-5.5": "Claude Sonnet 5.5",
    "mistralai/mistral-5-flash": "Mistral 5 Flash",
    "qwen/qwen4-35b-a3b": "Qwen4-35B-A3B",
    "google/gemini-2.5-flash": "Gemini 2.5 Flash",
    "deepseek/deepseek-v3.2": "DeepSeek V3.2",
    "qwen/qwen3-coder-next": "Qwen3 Coder Next",
    "meta-llama/llama-3.3-70b-instruct": "Llama 3.3 70B",
    "meta/muse-ember-1.1": "Muse Ember 1.1",
    "meta-llama/llama-4-scout": "Llama 4 Scout",
    "openai/gpt-4o-mini": "GPT-4o-mini",
}

IS_PROPRIETARY = {
    "anthropic/claude-sonnet-5.5": True,
    "google/gemini-2.5-flash": True,
    "openai/gpt-4o-mini": True,
    "meta/muse-ember-1.1": True,
    "meta/muse-glimmer-1.5": False,
    "mistralai/mistral-5-flash": False,
    "qwen/qwen4-35b-a3b": False,
    "deepseek/deepseek-v3.2": False,
    "qwen/qwen3-coder-next": False,
    "meta-llama/llama-3.3-70b-instruct": False,
    "meta-llama/llama-4-scout": False,
}

MODEL_COLORS = {
    "meta/muse-glimmer-1.5": "#059669",
    "anthropic/claude-sonnet-5.5": TEAL,
    "mistralai/mistral-5-flash": CYAN_TEAL,
    "qwen/qwen4-35b-a3b": VIOLET,
    "google/gemini-2.5-flash": BLUE,
    "deepseek/deepseek-v3.2": SAGE,
    "qwen/qwen3-coder-next": PURPLE,
    "meta-llama/llama-3.3-70b-instruct": AMBER,
    "meta/muse-ember-1.1": MAGENTA,
    "meta-llama/llama-4-scout": CRIMSON,
    "openai/gpt-4o-mini": SLATE,
}


def style_ax(ax: plt.Axes, grid_axis: str = "x") -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(axis=grid_axis, linestyle="--", linewidth=0.6, alpha=0.35, color="#94A3B8")
    ax.set_axisbelow(True)


def _strict_pass(rec: dict) -> bool:
    return rec.get("error") is None and task_passed(rec)


def _sorted_main_models(main_recs: list[dict]) -> list[str]:
    return sorted(
        {r["model"] for r in main_recs},
        key=lambda m: (
            sum(1 for r in main_recs if r["model"] == m and _strict_pass(r)),
            -sum(r.get("cost_usd") or 0.0 for r in main_recs if r["model"] == m),
        ),
    )


def fig1_main_pass_cost(main_recs: list[dict]) -> None:
    models = _sorted_main_models(main_recs)

    pass1_all = []
    pass1_ok = []
    pass5 = []
    costs = []
    errs_cnt = []
    for m in models:
        rs = [r for r in main_recs if r["model"] == m]
        ok = [r for r in rs if r.get("error") is None]
        n_pass = sum(1 for r in ok if task_passed(r))
        p_all = 100.0 * n_pass / len(rs)
        p_ok = 100.0 * n_pass / len(ok) if ok else 0.0
        by_sc: dict[str, list[bool]] = {}
        for r in rs:
            by_sc.setdefault(r["scenario"], []).append(_strict_pass(r))
        p5 = 100.0 * sum(1 for v in by_sc.values() if len(v) == 5 and all(v)) / len(by_sc)
        cost = sum(r.get("cost_usd") or 0.0 for r in rs)
        pass1_all.append(p_all)
        pass1_ok.append(p_ok)
        pass5.append(p5)
        costs.append(cost)
        errs_cnt.append(len(rs) - len(ok))
        print(
            f"[Fig1] {m:<35} pass@1(all)={p_all:.1f}%  pass@1(ok)={p_ok:.1f}% "
            f"(err={len(rs)-len(ok):2d})  pass^5={p5:.1f}%  cost=${cost:.4f}"
        )

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(10.8, 4.95), gridspec_kw={"width_ratios": [1.18, 1.0]}
    )

    y = np.arange(len(models))
    h = 0.37

    # Hatched extension bar behind solid pass@1 for models with missing output
    hatched_labeled = False
    for idx, (p_all, p_ok, n_err) in enumerate(zip(pass1_all, pass1_ok, errs_cnt)):
        if n_err > 0 and p_ok > p_all:
            lbl = "pass@1 (returned only)" if not hatched_labeled else None
            hatched_labeled = True
            ax1.barh(
                y[idx] + h / 2,
                p_ok - p_all,
                left=p_all,
                height=h,
                facecolor="#CCFBF1",
                edgecolor=DARK_TEAL,
                hatch="////",
                linewidth=0.7,
                label=lbl,
                zorder=2,
            )

    b1 = ax1.barh(
        y + h / 2,
        pass1_all,
        height=h,
        color=TEAL,
        label="task pass@1 (all 170 trials)",
        zorder=3,
    )
    b2 = ax1.barh(
        y - h / 2,
        pass5,
        height=h,
        color=BLUE,
        alpha=0.85,
        label="scenario pass^5 (34 tasks)",
        zorder=3,
    )

    for bar, p_all, p_ok, n_err in zip(b1, pass1_all, pass1_ok, errs_cnt):
        if n_err > 0:
            txt = f"{p_all:.1f}% ({p_ok:.1f}% ok)" if p_ok < 99.95 else f"{p_all:.1f}% (100% ok)"
            x_pos = p_ok + 1.4
        else:
            txt = f"{p_all:.1f}%"
            x_pos = p_all + 1.4
        ax1.text(
            x_pos,
            bar.get_y() + bar.get_height() / 2,
            txt,
            va="center",
            ha="left",
            fontsize=7.6,
            color="#1E293B",
            fontweight="bold",
        )
    for bar, val in zip(b2, pass5):
        ax1.text(
            val + 1.4,
            bar.get_y() + bar.get_height() / 2,
            f"{val:.1f}%",
            va="center",
            ha="left",
            fontsize=7.4,
            color=SLATE,
        )

    ax1.set_yticks(y)
    ax1.set_yticklabels([SHORT_NAME[m] for m in models])
    ax1.set_xlim(0, 146)
    ax1.set_xlabel("Success Rate (%)")
    ax1.set_title("(a) Overall Reliability vs. 5-Run Consistency (11 Models)", pad=38)
    ax1.legend(
        loc="lower center",
        bbox_to_anchor=(0.48, 1.01),
        ncol=2,
        frameon=True,
        framealpha=0.95,
        edgecolor="#CBD5E1",
        fontsize=7.3,
        columnspacing=0.9,
        handlelength=1.4,
    )
    style_ax(ax1, "x")

    # Panel (b): Cost vs strict pass@1 Pareto scatter across all 11 models
    # Open-weight 3-model Pareto frontier: Qwen4-35B -> Mistral 5 Flash -> Muse Glimmer 1.5
    pareto_models = [
        "qwen/qwen4-35b-a3b",
        "mistralai/mistral-5-flash",
        "meta/muse-glimmer-1.5",
    ]
    px = [sum(r.get("cost_usd") or 0.0 for r in main_recs if r["model"] == m) for m in pareto_models]
    py = [100.0 * sum(1 for r in main_recs if r["model"] == m and _strict_pass(r)) / 170.0 for m in pareto_models]
    ax2.plot(px, py, linestyle="--", linewidth=1.5, color=TEAL, alpha=0.85, zorder=2, label="Pareto frontier (open-wt)")

    # Subtle vertical marker for Muse Ember 1.1 returned-only 100.0%
    muse_idx = models.index("meta/muse-ember-1.1")
    muse_c, muse_p_all, muse_p_ok = costs[muse_idx], pass1_all[muse_idx], pass1_ok[muse_idx]
    ax2.plot([muse_c, muse_c], [muse_p_all + 1.2, muse_p_ok - 1.2], linestyle=":", linewidth=1.1, color=MAGENTA, alpha=0.75, zorder=3)
    ax2.scatter(
        muse_c,
        muse_p_ok,
        s=58,
        marker="o",
        facecolors="white",
        edgecolors=MAGENTA,
        linewidths=1.4,
        zorder=4,
    )
    ax2.annotate(
        "Muse Ember (returned:\n100%, 134/134)",
        xy=(muse_c, muse_p_ok),
        xytext=(0.13, 103.5),
        textcoords="data",
        ha="left",
        va="center",
        fontsize=6.8,
        color=MAGENTA,
        arrowprops=dict(arrowstyle="->", color=MAGENTA, lw=0.75, alpha=0.8),
    )

    # Carefully placed data-coordinate label targets (zero overlap across all 11 models)
    label_pos = {
        "meta/muse-glimmer-1.5": (0.295, 98.4, "left", True),
        "anthropic/claude-sonnet-5.5": (1.62, 90.0, "right", True),
        "mistralai/mistral-5-flash": (0.044, 102.0, "right", True),
        "qwen/qwen4-35b-a3b": (0.043, 86.0, "right", True),
        "google/gemini-2.5-flash": (0.275, 92.2, "left", True),
        "deepseek/deepseek-v3.2": (0.175, 86.2, "left", True),
        "qwen/qwen3-coder-next": (0.115, 78.2, "left", True),
        "meta-llama/llama-3.3-70b-instruct": (0.435, 73.2, "center", True),
        "meta/muse-ember-1.1": (0.055, 72.5, "right", True),
        "meta-llama/llama-4-scout": (0.185, 61.5, "left", False),
        "openai/gpt-4o-mini": (0.060, 53.8, "right", True),
    }

    prop_plotted = False
    open_plotted = False
    for m, c, p1 in zip(models, costs, pass1_all):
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
            s=66,
            marker=marker,
            color=MODEL_COLORS[m],
            edgecolors="white",
            linewidths=0.85,
            zorder=5,
            label=lbl,
        )
        tx, ty, ha, arr = label_pos[m]
        arrow_kw = dict(arrowstyle="-", color="#94A3B8", lw=0.7, shrinkA=1, shrinkB=4) if arr else None
        ax2.annotate(
            f"{SHORT_NAME[m]}\n(${c:.2f})",
            xy=(c, p1),
            xytext=(tx, ty),
            textcoords="data",
            ha=ha,
            va="center",
            fontsize=7.0,
            color="#1E293B",
            arrowprops=arrow_kw,
        )

    ax2.set_xscale("log")
    ax2.set_xlim(0.0155, 2.75)
    ax2.set_ylim(48, 108.0)
    ax2.set_xlabel("Total Recorded API Cost for 170 Trials (USD, log scale)")
    ax2.set_ylabel("task pass@1 (all 170 trials, %)")
    ax2.set_title("(b) Cost-Accuracy Trade-Off (guarded-netconf-v1)", pad=38)
    ax2.legend(loc="lower right", frameon=True, framealpha=0.95, edgecolor="#CBD5E1", fontsize=7.4)
    style_ax(ax2, "both")

    fig.tight_layout(w_pad=2.1)
    out = FIG_DIR / "fig_main_pass_cost.pdf"
    fig.savefig(out, bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)


def fig2_gate_decomposition(main_recs: list[dict]) -> None:
    models = _sorted_main_models(main_recs)

    first_valid_pct = []
    after_repair_pct = []
    repair_sub_pct: dict[str, float | None] = {}
    repair_counts: dict[str, tuple[int, int]] = {}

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
        rs = [r for r in main_recs if r["model"] == m and r.get("error") is None]
        proposals = [r for r in rs if r.get("transcript") and not r.get("first_attempt_abort")]
        v1 = sum(1 for r in proposals if r.get("first_attempt_valid"))
        rep = sum(1 for r in proposals if (not r.get("first_attempt_valid")) and r.get("repaired"))
        p_v1 = 100.0 * v1 / len(proposals)
        p_after = 100.0 * (v1 + rep) / len(proposals)
        needed = [r for r in rs if r.get("failed_attempts", 0) > 0 and r["behaviour"] != "abort"]
        n_rep = sum(1 for r in needed if r.get("repaired"))
        rep_sub = (100.0 * n_rep / len(needed)) if needed else None
        first_valid_pct.append(p_v1)
        after_repair_pct.append(p_after)
        repair_sub_pct[m] = rep_sub
        repair_counts[m] = (n_rep, len(needed))

        cats: Counter[str] = Counter()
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
            f"(rep={n_rep}/{len(needed)})  errs={dict(cats)}"
        )

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(10.8, 4.9), gridspec_kw={"width_ratios": [1.05, 1.12]}
    )

    y = np.arange(len(models))
    h = 0.37
    b1 = ax1.barh(y + h / 2, first_valid_pct, height=h, color=SLATE, alpha=0.82, label="Turn 1 valid (Stage 2a)")
    b2 = ax1.barh(y - h / 2, after_repair_pct, height=h, color=TEAL, label="Valid within K<=3 (Stage 2b)")

    for bar, v in zip(b1, first_valid_pct):
        ax1.text(v + 1.3, bar.get_y() + bar.get_height() / 2, f"{v:.1f}%", va="center", fontsize=7.5, color=SLATE)
    for bar, v, m in zip(b2, after_repair_pct, models):
        n_rep, n_need = repair_counts[m]
        if m in ("deepseek/deepseek-v3.2", "meta-llama/llama-3.3-70b-instruct"):
            suffix = f" ({repair_sub_pct[m]:.0f}% cond.)"
        elif m in ("mistralai/mistral-5-flash", "qwen/qwen4-35b-a3b", "meta/muse-ember-1.1") and n_need > 0:
            suffix = f" ({n_rep}/{n_need})"
        else:
            suffix = ""
        ax1.text(
            v + 1.3,
            bar.get_y() + bar.get_height() / 2,
            f"{v:.1f}%{suffix}",
            va="center",
            fontsize=7.5,
            color=DARK_TEAL,
            fontweight="bold",
        )

    ax1.set_yticks(y)
    ax1.set_yticklabels([SHORT_NAME[m] for m in models])
    ax1.set_xlim(0, 152)
    ax1.set_xlabel("% of Returned Non-First-Turn-Abort Proposals Valid")
    ax1.set_title("(a) Stage 2a First-Turn vs. Stage 2b Repair (11 Models)", pad=28)
    ax1.legend(
        loc="lower center",
        bbox_to_anchor=(0.5, 1.01),
        ncol=2,
        frameon=True,
        framealpha=0.95,
        edgecolor="#CBD5E1",
        fontsize=7.4,
    )
    style_ax(ax1, "x")

    left = np.zeros(len(models))
    for k, label, color in err_keys:
        vals = np.array(err_counts[k])
        ax2.barh(y, vals, left=left, height=0.58, color=color, label=label)
        left += vals

    for idx, tot in enumerate(left):
        ax2.text(tot + 3.0, y[idx], f"{int(tot)}", va="center", fontsize=7.8, color="#1E293B", fontweight="bold")

    ax2.set_yticks(y)
    ax2.set_yticklabels([])
    ax2.set_xlim(0, 260)
    ax2.set_xlabel("Total Stage 2b Gate Rejections (returned runs)")
    ax2.set_title("(b) Gate Error Breakdown: Boilerplate vs. YANG", pad=28)
    ax2.legend(loc="upper right", ncol=1, frameon=True, framealpha=0.95, edgecolor="#CBD5E1", fontsize=7.5)
    style_ax(ax2, "x")

    fig.tight_layout(w_pad=1.6)
    out = FIG_DIR / "fig_gate_decomposition.pdf"
    fig.savefig(out, bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)


def fig3_netconfeval_scaling() -> None:
    ext_c = _dedupe_external_records(load_external_records([
        RESULTS_DIR / "ext_conflict.jsonl",
        RESULTS_DIR / "glimmer_15_ext_conflict.jsonl",
    ]))
    ext_t = _dedupe_external_records(load_external_records([
        RESULTS_DIR / "ext_translation.jsonl",
        RESULTS_DIR / "glimmer_15_ext_translation.jsonl",
    ]))

    models = [
        "meta/muse-glimmer-1.5",
        "anthropic/claude-sonnet-5.5",
        "google/gemini-2.5-flash",
        "meta-llama/llama-3.3-70b-instruct",
        "deepseek/deepseek-v3.2",
        "qwen/qwen3-coder-next",
        "meta-llama/llama-4-scout",
        "openai/gpt-4o-mini",
    ]
    markers = {
        "meta/muse-glimmer-1.5": "*",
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
    for m, _ in models:
        rs = [r for r in rs_recs if r["model"] == m]
        rb = sum(1 for r in rs if r["outcome"] == "ROLLED_BACK")
        leaked = sum(1 for r in rs if r["outcome"] == "COMMITTED" and r.get("faithful") is False)
        brk = sum(1 for r in rs if r.get("broken_final_commit"))
        rb_counts.append(rb)
        leaked_counts.append(leaked)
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


def fig6_reasoning_budget(main_recs: list[dict], diag_path: Path) -> None:
    """Compare output-token consumption across all 11 models and 2048 vs 8192 cap probes."""
    reasoning_models = {
        "meta/muse-glimmer-1.5",
        "mistralai/mistral-5-flash",
        "qwen/qwen4-35b-a3b",
        "meta/muse-ember-1.1",
    }

    # Panel (a): Mean completion tokens per completed run sorted ascending
    rows = []
    for m in sorted({r["model"] for r in main_recs}):
        rs = [r for r in main_recs if r["model"] == m]
        ok = [r for r in rs if r.get("error") is None]
        mean_out = sum(r.get("completion_tokens") or 0 for r in ok) / len(ok)
        n_err = len(rs) - len(ok)
        rows.append((mean_out, n_err, m))
    rows.sort(key=lambda x: x[0])

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(10.6, 4.3), gridspec_kw={"width_ratios": [1.12, 1.0]}
    )

    y = np.arange(len(rows))
    bar_colors = [MAGENTA if m in reasoning_models else TEAL for _, _, m in rows]
    bars = ax1.barh(y, [r[0] for r in rows], height=0.60, color=bar_colors, alpha=0.88)

    for b, (val, n_err, m) in zip(bars, rows):
        suffix = f" ({n_err} errs)" if n_err > 0 else ""
        col = MAGENTA if n_err > 0 else "#1E293B"
        ax1.text(
            val + 26,
            b.get_y() + b.get_height() / 2,
            f"{val:,.0f}{suffix}",
            va="center",
            fontsize=7.5,
            color=col,
            fontweight="bold" if n_err > 0 else "normal",
        )

    ax1.set_yticks(y)
    ax1.set_yticklabels([SHORT_NAME[m] for _, _, m in rows])
    ax1.set_xlim(0, 2240)
    ax1.set_xlabel("Mean Completion Tokens per Trial (all calls)")
    ax1.set_title("(a) Completed Trials Across 11 Models")
    # Custom legend placed cleanly in empty mid-right area beside the bars
    from matplotlib.patches import Patch
    ax1.legend(
        handles=[
            Patch(facecolor=TEAL, alpha=0.88, label="Standard instruct / code models"),
            Patch(facecolor=MAGENTA, alpha=0.88, label="Reasoning-enabled models"),
        ],
        loc="center right",
        bbox_to_anchor=(0.88, 0.36),
        frameon=True,
        framealpha=0.95,
        edgecolor="#CBD5E1",
        fontsize=7.4,
    )
    style_ax(ax1, "x")

    # Panel (b): Diagnostic probes (2048 vs 8192 cap) showing reasoning vs visible tokens
    probes = [json.loads(l) for l in diag_path.read_text().splitlines() if l.strip()]
    short_diag = {
        "qwen/qwen4-35b-a3b": "Qwen4",
        "mistralai/mistral-5-flash": "Mistral 5F",
        "meta/muse-ember-1.1": "Muse 1.1",
    }
    probe_labels = []
    reas_vals = []
    vis_vals = []
    status_tags = []
    for p in probes:
        u = p.get("usage", {})
        ct = u.get("completion_tokens", 0)
        rt = u.get("completion_tokens_details", {}).get("reasoning_tokens", 0)
        vt = max(0, ct - rt)
        probe_labels.append(f"{short_diag[p['model']]} ({p['scenario']})\ncap={p['max_tokens']:,}")
        reas_vals.append(rt)
        vis_vals.append(vt)
        fin = p.get("finish_reason", "")
        chars = p.get("content_chars")
        if chars is None:
            status_tags.append("NULL text (length)")
        elif fin == "length":
            status_tags.append("trunc. (length)")
        else:
            status_tags.append(f"OK ({chars} ch)")
        print(f"[Fig6b] {p['model']:<28} {p['scenario']} cap={p['max_tokens']} reas={rt} vis={vt} {status_tags[-1]}")

    y2 = np.arange(len(probes))[::-1]
    ax2.barh(y2, reas_vals, height=0.56, color=AMBER, alpha=0.9, label="Internal reasoning tokens")
    ax2.barh(y2, vis_vals, left=reas_vals, height=0.56, color=TEAL, label="Visible output / overhead")
    for idx, (rt, vt, tag) in enumerate(zip(reas_vals, vis_vals, status_tags)):
        tot = rt + vt
        is_bad = "NULL" in tag or "trunc" in tag
        ax2.text(
            tot + 140,
            y2[idx],
            tag,
            va="center",
            fontsize=7.3,
            color=CRIMSON if is_bad else DARK_TEAL,
            fontweight="bold",
        )

    ax2.set_yticks(y2)
    ax2.set_yticklabels(probe_labels, fontsize=7.6)
    ax2.set_xlim(0, 11400)
    ax2.set_xlabel("Tokens Consumed in Single Diagnostic Call")
    ax2.set_title("(b) Exploratory Cap Probes (2,048 vs. 8,192)")
    ax2.legend(loc="lower right", frameon=True, framealpha=0.95, edgecolor="#CBD5E1", fontsize=7.4)
    style_ax(ax2, "x")

    fig.tight_layout(w_pad=2.0)
    out = FIG_DIR / "fig_reasoning_budget.pdf"
    fig.savefig(out, bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)


def main() -> None:
    main_recs = load_records([
        RESULTS_DIR / "main.jsonl",
        RESULTS_DIR / "december_2026_main.jsonl",
        RESULTS_DIR / "glimmer_15_main.jsonl",
    ])
    abl_recs = load_records([RESULTS_DIR / "ablations.jsonl"])
    rs_recs = load_records([RESULTS_DIR / "rubber_stamp.jsonl"])

    fig1_main_pass_cost(main_recs)
    fig2_gate_decomposition(main_recs)
    fig3_netconfeval_scaling()
    fig4_ablations_safety(abl_recs)
    fig5_context_rubberstamp(abl_recs, rs_recs)
    fig6_reasoning_budget(main_recs, RESULTS_DIR / "december_2026_diagnostics.jsonl")
    print("Generated 6 figures in", FIG_DIR)


if __name__ == "__main__":
    main()
