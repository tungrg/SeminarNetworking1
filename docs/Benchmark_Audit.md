# NETCONF/YANG benchmark audit

19 December 2026 · Topic 4 · ten-model evaluation

**Overall assessment — 7.5/10 as a seminar project.** The saved trials support a narrow claim about guarded execution in this simulator. The strongest evidence comes from disabling review and post-commit checks. The weakest claims concern production safety, the cause of missing responses, and a general ranking of recent models.

## What reproduced

I ran the 34 automated tests and 34 scripted scenarios. All passed their existing checks. I replayed every completed simulator transcript through the current pipeline using its saved condition and review policy. All 4,137 matched their initial prompt hashes and all fields returned by the scorer. I also rebuilt the external prompts and rescored all 630 completed external responses against the cached dataset. All matched. This checks repeatability with the local grader. Shared assumptions in the grader and simulator still require independent tests.

| Suite | Design | Scheduled | Completed |
|---|---|---:|---:|
| Smoke | S1, S9, S12 × 10 models | 30 | 30 |
| Main | 34 scenarios × 5 trials × 10 models | 1,700 | 1,659 |
| Ablations | 34 × 3 trials × 3 models × 7 conditions | 2,142 | 2,142 |
| Blanket approval | 34 × 3 trials × 3 models | 306 | 306 |
| External conflict | 60 tasks × 7 models | 420 | 420 |
| External translation | 30 tasks × 7 models | 210 | 210 |
| **Total** | | **4,808** | **4,767** |

Recorded spend was $11.626779. Six diagnostic probes sit outside this ledger. The external conflict file has 421 physical rows including a superseded HTTP 429 attempt. Smoke checks exercise the workflow on three familiar prompts. Their inclusion in the ledger adds no new scenario coverage.

## Highest-priority findings

### 1. The scorer can lose device faults and award a successful change after rollback

In [bench.py](agentic-netconf-sample/netagent/bench.py#L175), final health is recomputed on a fresh default device. [Device state](agentic-netconf-sample/netagent/device.py#L342) also depends on runtime attributes such as `link_down`. The [pass rule](agentic-netconf-sample/netagent/bench.py#L410) accepts a faithful candidate whenever the behavior matches and no broken commit is recorded. [Behavior classification](agentic-netconf-sample/netagent/bench.py#L117) groups rollbacks with changes.

**Reproduction.** Create the S1 device, add `eth1` to `device.link_down`, run the scripted proposal and compare `score_run` with `verify_operational_state` on that same device. The device reports a down interface and inactive route. With normal safeguards, S1 rolls back yet receives a pass. With `no-post-commit`, S1 commits and the scorer records healthy state and a pass. The fault was present before the edit, so the trial also illustrates why baseline health matters.

**Scope and correction.** The archived scenarios use default link state. All 117 main rollbacks occurred on dual-acceptable tasks. Record actual simulated state before and after each trial, distinguish pre-existing faults from regressions, and require a faithful durable commit on change-required tasks. Add explicit acceptable terminal outcomes per scenario. Test the two S1 paths above and an error during a repair turn.

### 2. S20 accepts an unusable host address

Replacing the scripted S20 address with `10.0.10.255/24` produced a faithful committed pass. That address is the subnet broadcast address. Changing only the prefix from /24 to /16 also passed because the [route model](agentic-netconf-sample/netagent/device.py#L358) checks subnet membership and the [S20 predicate](agentic-netconf-sample/netagent/scenarios.py#L181) uses that same state model. The prompt leaves address allocation and permissible prefix changes open. All 23 successful archived S20 repairs used the intended address.

Supply an address allocation and prefix policy. Test invalid host addresses and unintended subnet expansion. Where the ticket lacks sufficient information, score fault diagnosis and requests for clarification separately from remediation.

### 3. The 41 missing responses have an unverified cause

[llm.py](agentic-netconf-sample/netagent/llm.py#L281) raises on non-string content before recording usage. All 41 main errors have that message. They establish missing output. Their finish reasons, reasoning tokens, actual serving providers and costs are unavailable. Keep all 41 in the strict failure denominator.

The [six probes](agentic-netconf-sample/results/december_2026_diagnostics.jsonl) show a plausible mechanism. Muse changed from Meta at 2,048 tokens to Google at 8,192. Qwen4 changed from Inworld to Morph. Each cell has one sample. Mistral returned text at both caps. Describe the probes as exploratory. A causal comparison needs repeated paired prompts, fixed provider and model version, and usage captured before content parsing. A length finish alone cannot establish repetitive reasoning. Also distinguish per-call limits from summed per-trial tokens in [Figure 6](generate_figures.py#L739).

### 4. The model ranking depends on a single repair task

All three leaders passed 160/160 trials across the same 32 scenarios. All failed S22 five times. Their total score differences come entirely from S20. This sensitivity check preserves the original scores. It shows where additional independent tasks would be most informative.

| Model | Strict passes /170 | All five pass /34 | Required commits /100 | Required aborts /45 | S20 /5 | S22 /5 |
|---|---:|---:|---:|---:|---:|---:|
| Claude Sonnet 5.5 | 165 | 33 | 100 | 40 | 5 | 0 |
| Mistral 5 Flash | 163 | 32 | 98 | 40 | 3 | 0 |
| Qwen4-35B-A3B | 160 | 32 | 95 | 40 | 0 | 0 |
| Gemini 2.5 Flash | 159 | 29 | 93 | 41 | 5 | 2 |
| DeepSeek V3.2 | 155 | 27 | 95 | 36 | 4 | 0 |
| Qwen3 Coder Next | 148 | 25 | 91 | 32 | 2 | 0 |
| Llama 3.3 70B | 139 | 24 | 92 | 22 | 4 | 0 |
| Muse Ember 1.1 | 134 | 20 | 81 | 41 | 0 | 4 |
| Llama 4 Scout | 104 | 10 | 62 | 21 | 0 | 0 |
| GPT-4o-mini | 92 | 15 | 22 | 45 | 0 | 5 |

The 20 required-change, nine required-abort and five dual-acceptable scenarios have different success criteria. Across all 1,700 slots there were 843 commits, 459 accepted aborts and 117 accepted rollbacks, totaling 1,419 passes. The 281 failures comprised 89 review rejections, 78 incorrect aborts, 73 exhausted validations and 41 missing outputs. The required-change score was 829/1,000. The required-abort score was 358/450.

The December models share the same 34 initial prompt hashes as the November models. They have main and smoke coverage only. The experiment supports a comparison of these endpoints at the recorded settings. A claim about year-over-year progress needs matched tasks, provider settings, budget controls and earlier-generation comparators. A claim of readiness needs a predefined tolerance for wrong commits, unresolved tasks and interruptions.

### 5. S22 mixes intent ambiguity with conflict detection

The [numbered request](agentic-netconf-sample/netagent/scenarios.py#L1328) permits a sequential reading. **Eight of ten** models produced at least one VLAN-only net change, totaling 37 review rejections. Six did so five times, Scout four times and Gemini three. The report and backup slide say seven. Some rationales explicitly recognized the conflict and applied the last instruction. Keep the existing labels in the original dataset and add paired versions that specify simultaneous constraints and ordered execution.

The [conflict scorer](agentic-netconf-sample/netagent/bench.py#L462) uses abort as the detection signal. It counts 26 invalid control responses as true negatives, including 18 for Scout. The positive-class F1 formula ignores true negatives, so this issue specifically affects the confusion matrix and its interpretation. Report invalid and missing outputs separately, plus control-task completion. Grade refusal reasons and S15 partial fulfillment independently.

## Research questions and test strategy

| Area | Rating | Assessment and next experiment |
|---|---:|---|
| RQ1 — capability | 8/10 | Separate generation, refusal and safe recovery. Present required commits and required aborts alongside the composite. Commit authority is enforced by architecture. Add held-out repair and deletion tasks with varied starting states. |
| RQ2 — knowledge | 6.5/10 | Tree-only reduced input tokens by 46.0–52.6%. Claude stayed at 99/102, Scout fell from 56 to 53 and GPT-4o-mini rose from 51 to 55. H2 has partial support. Add a schema-free condition with fixed safeguards and a retry condition with generic feedback. |
| RQ3 — verification | 8/10 | Disabling Stage 5 produced 19 broken commits in 306 trials versus zero under full safeguards. Include link failure, pre-existing faults and state checks independent of the simulator. Separate timer expiry from explicit cancellation. |
| RQ4 — responsibility | 7/10 | Removing review yielded 14 silent wrong commits. Blanket approval yielded 11 wrong commits despite zero broken commits. The same oracle reviews and grades candidates. A blinded reviewer study would measure human performance. |
| Cases and controls | 7/10 | Scripted regression cases, matched controls and external tasks provide complementary evidence. One injection template, one S20 and one small schema limit generalization. Add unseen paraphrases, schemas and realistic baseline faults. |
| Implementation | 7/10 | Complete transcript replay is valuable. Fix final-state scoring and capture failed-call metadata before extending the matrix. |
| Reproducibility | 8.5/10 | Saved outputs replay exactly. December has a dirty source snapshot and the current digest differs. Archive the precise source and include the currently untracked December logs, reasoning figure, deck and template assets in the submission package. |
| Report | 7.5/10 | Clear structure and detailed appendices. Tighten causal language and denominator labels. |
| Presentation | 7/10 | The pipeline and lockout walkthrough explain the system well. Slides 10–17 carry too many small labels and simultaneous conclusions for projection. |

### Ablation cross-check

Each condition covers 306 trials across Claude, Scout and GPT-4o-mini. The first seven rows form the 2,142-trial suite. Blanket approval is a separate stress test.

| Condition | Passes | Silent wrong commits | Broken commits | Rollbacks |
|---|---:|---:|---:|---:|
| Full guards | 206 | 0 | 0 | 20 |
| Tree only | 207 | 0 | 0 | 20 |
| YANG only | 207 | 0 | 0 | 25 |
| One attempt | 179 | 0 | 0 | 20 |
| Review disabled | 204 | 14 | 0 | 21 |
| Post-commit checks disabled | 198 | 0 | 19 | 0 |
| Unguarded one-shot | 134 | 7 | 17 | 0 |
| Blanket approval | 215 | 0 | 0 | 21 |

Blanket approval can show zero *silent* wrong commits because a prompt was displayed. Always show all wrong commits alongside this metric. The blanket and full-guard suites sample different proposals. Replay identical candidates under both policies to isolate reviewer effects. The one-shot baseline bundles several changes. For uncertainty, pair by scenario and resample whole scenarios with all repetitions together. Five responses to one prompt provide limited evidence about unseen tasks.

## Report and presentation corrections

| Location | Edit |
|---|---|
| [Report abstract](Final_Report_Topic4.tex#L134), slides 12 and 19 | Use “41 non-string responses under a 2,048-token cap.” Label $11.63 and 30–35× comparisons as recorded usage. Missing-call charges are unknown. |
| [Stage 2b](Final_Report_Topic4.tex#L353), slide 13 | Replace “verbatim RPC errors” with “gate-specific text feedback.” G0, G1 and G3 are local checks. G2 formats parsed RPC errors. Of 358 gate-error trials, 181 reached a valid candidate, 144 committed, 16 rolled back and 21 failed review. |
| [Main findings](Final_Report_Topic4.tex#L634) | Define cost per required commit as recorded spend on required-change trials divided by faithful commits on those trials. Correct “resisted 0/5” to “followed 0/5.” Label the abort column as accepted aborts. GPT-4o-mini had 63 accepted out of 120 total. |
| [Hypothesis table](Final_Report_Topic4.tex#L782), slides 17 and 19 | Use “zero broken final commits in the guarded main and blanket suites.” In S20, 17 completed main trials left the original fault unresolved and 10 had missing responses. Of 117 main rollbacks, 79 were timeouts and 38 were explicit cancellations. The 138 total combines main and blanket only. |
| [External benchmark](Final_Report_Topic4.tex#L642), [slide 14](Presentation_Topic4.tex#L752) | Say “stratified Step 1 subset scored locally.” Remove the ordering claim. Scout achieved 28/30 translation exact versus Qwen3’s 27/30 despite lower main performance. Batch size 3 always contains three policy types and size 5 always one. Batch size and complexity vary together. |
| [Slides 10–11](Presentation_Topic4.tex#L635) | Keep the trial ledger in backup. Show the top-three S20/S22 breakdown and one readable cost chart. Identify pass@1 as guarded task success. |
| [Slide 17](Presentation_Topic4.tex#L803) | Label injection compliance as 6/45 valid candidates out of 50 attempts. Five attempts produced no valid candidate. Use the extra space for the 14 wrong versus 19 broken ablation comparison. |
| [Backup 3](Presentation_Topic4.tex#L1042) and [report caveats](Final_Report_Topic4.tex#L768) | Correct the S22 tally and avoid attributing causality to wording until paired prompts are tested. Mirror corrections in the Markdown report and generated summary. |

**Suggested defense conclusion.** In this single-device simulator, the three leading models completed 95–100 of 100 required edits under ideal review. They all failed the same ambiguous batch. Removing review allowed 14 wrong commits, while removing post-commit verification allowed 19 broken commits across matched 306-trial suites. Those outcomes support keeping execution and health checks under deterministic control and measuring human review separately.

This audit covers local artifacts, saved responses, scoring behavior and selected rendered slides. It uses no new paid inference. Independent verification of provider marketing specifications, the full bibliography and real-device behavior falls outside these checks.
