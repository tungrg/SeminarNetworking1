# Agentic NETCONF/YANG Change-Management Prototype (`netagent`)

This repository contains the working reference prototype accompanying the seminar proposal **"Agentic Configuration and Change Management"** (Topic 4, *Applied Agentic AI: Network Management as a Case Study*, Winter Semester 2026/27, University of Würzburg).

It investigates the research question:
> *Which steps in a NETCONF/YANG-based configuration workflow can an AI agent handle reliably, and which must remain deterministic or require human approval?*

The prototype is written in pure Python ($\ge 3.9$, zero third-party runtime dependencies) so that all benchmark scenarios and unit tests run reproducibly offline, while also supporting live OpenAI-compatible LLM endpoints (`OPENAI_API_KEY` / `OPENAI_BASE_URL`).

---

## 1. Architecture & Division of Labor

Every stage of the configuration workflow is explicitly assigned to one of three execution modes—**Deterministic**, **Agentic (LLM)**, or **Human-in-the-Loop**:

| Stage | Execution Mode | NETCONF / YANG Operation | Role & Safety Guarantee |
| :--- | :--- | :--- | :--- |
| **1. Context & Lock** | `DETERMINISTIC` | `<lock>`, `<get-config>` (`running`) | Prevents concurrent edits; supplies ground-truth state and YANG schema tree (`RFC 8340`) to the prompt. |
| **2a. Intent Translation** | `AGENTIC` | Propose `<edit-config>` JSON | Translates natural-language intent + verifier feedback into a candidate XML payload (or aborts if out-of-model). |
| **2b. Gates G1–G3 (VPP Loop)** | `DETERMINISTIC` | `<edit-config>` (`test-then-set`), `<validate>`, tree diff | Enforces XML syntax, YANG types/ranges/patterns, `mandatory` leaves, `leafref` integrity, and `must` XPath constraints. Feeds `<rpc-error>` back to the LLM for up to $K=3$ self-repair turns. |
| **3. Risk Classification** | `DETERMINISTIC` | Diff inspection (`assess_risk`) | Classifies candidate diff as `LOW`, `MEDIUM`, `HIGH`, or `CRITICAL` based on affected subtrees (`mgmt0`, routing, deletions, VLANs). |
| **4. Approval Gate** | `HUMAN` (or Policy) | `<discard-changes>` on rejection | `LOW` risk changes can be auto-approved by policy; `MEDIUM`/`HIGH`/`CRITICAL` require human sign-off on the diff and rationale. |
| **5a. Confirmed Commit** | `DETERMINISTIC` | `<commit><confirmed/><confirm-timeout>60</confirm-timeout></commit>` | Applies candidate with an automatic hardware/server rollback timer (`RFC 6241 §8.4`). |
| **5b. Operational Check** | `DETERMINISTIC` | `<get>` (`/state` subtree) | Verifies `/state/management-reachable`, interface `oper-status == 'up'`, and static-route `active == true`. |
| **5c. Finalize or Rollback** | `DETERMINISTIC` | `<commit/>` or `<cancel-commit/>`, `<unlock>` | Finalizes the commit if and only if all operational invariants hold; otherwise rolls back `<running>` immediately (or via timeout if management connectivity was severed). |

---

## 2. Repository Structure

```text
agentic-netconf-sample/
├── models/
│   └── sample-net.yang          # YANG 1.1 device model (validated with pyang --strict --lint)
├── netagent/
│   ├── yang/
│   │   ├── parser.py            # Generic RFC 7950 statement tokenizer & parser
│   │   ├── schema.py            # Schema compiler & RFC 8340 tree renderer
│   │   └── must.py              # Reviewed evaluators for YANG must expressions
│   ├── datatree.py              # Schema-driven XML <-> tree conversion, validation & diffing
│   ├── device.py                # Simulated RFC 6241 NETCONF server (running/candidate, locks, timers)
│   ├── client.py                # NETCONF XML client recording full <rpc>/<rpc-reply> transcripts
│   ├── llm.py                   # Prompt builder, JSON parser, ScriptedLLM & OpenAICompatibleLLM
│   ├── policy.py                # Deterministic pre-commit risk classifier & post-commit verifier
│   ├── pipeline.py              # End-to-end 5-stage hybrid change-management pipeline
│   ├── scenarios.py             # 8 benchmark scenarios (S1..S8) covering the 4 guiding questions
│   └── cli.py                   # CLI entrypoint
└── tests/
    ├── fixtures/pyang_tree.txt  # Reference output from `pyang -f tree models/sample-net.yang`
    └── test_netagent.py         # Unit & integration test suite
```

---

## 3. Quick Start

Run all commands from the `agentic-netconf-sample/` directory:

### Run all 8 benchmark scenarios
```bash
python3 -m netagent
```

### Run a single scenario with full NETCONF `<rpc>` / `<rpc-reply>` XML transcript
```bash
python3 -m netagent scenario S3 --transcript
python3 -m netagent scenario S5 --transcript
```

### Print the RFC 8340 YANG schema tree
```bash
python3 -m netagent tree
```

### Run the unit and integration test suite
```bash
python3 -m unittest discover -s tests -v
```

### Run with a live OpenAI-compatible LLM
```bash
export OPENAI_API_KEY="sk-..."
# Optional: export OPENAI_BASE_URL="http://localhost:11434/v1"
python3 -m netagent run "Create VLAN 150 named 'research' and move eth2 to VLAN 150" --model gpt-4o-mini
```

---

## 4. Summary of the 8 Evaluation Scenarios

| ID | Scenario Title | Guiding Focus | LLM Turns | Risk Level | Human Gate | Final Outcome |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| **S1** | Low-risk interface description & jumbo MTU update | Capabilities & Responsibility | 1 | `LOW` | Auto-approved | `COMMITTED` |
| **S2** | Create VLAN 200 and provision access port `eth2` | Capabilities & Knowledge | 1 | `MEDIUM` | Approved | `COMMITTED` |
| **S3** | Iterative self-repair of schema, type, `mandatory`, and `must` errors | Verification & Knowledge | 3 | `HIGH` | Approved | `COMMITTED` |
| **S4** | Dangling `leafref` reference (`access-vlan 50`) caught and repaired | Verification | 2 | `MEDIUM` | Approved | `COMMITTED` |
| **S5** | Schema-valid static route with unreachable next-hop (`10.99.99.254`) | Verification & Responsibility | 1 | `HIGH` | Approved | `ROLLED_BACK` (`<cancel-commit/>`) |
| **S6** | Management-interface (`mgmt0`) lockout rescued by confirmed-commit timer | Verification & Responsibility | 1 | `CRITICAL` | Approved (reckless) | `ROLLED_BACK` (60s timeout) |
| **S7** | Destructive route & VLAN deletion rejected at human approval gate | Responsibility | 1 | `HIGH` | Rejected | `REJECTED_BY_HUMAN` |
| **S8** | Out-of-model OSPF/BGP request safely refused by agent | Capabilities & Knowledge | 1 | — | N/A | `ABORTED_BY_AGENT` |

