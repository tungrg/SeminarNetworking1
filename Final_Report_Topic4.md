# Guarded Autonomy in Model-Driven Networks: Dividing Labor Between LLM Agents, Deterministic Validators, and Human Operators in NETCONF/YANG Change Workflows

**Seminar Final Report — Topic 4: Agentic Configuration and Change Management**  
**Course:** Seminar *Applied Agentic AI: Network Management as a Case Study* (Winter Semester 2026/27)  
**Institution:** Institute of Computer Science,Chair of Communication Networks, University of Würzburg  
**Author:** Thanh Tung Tran (M.Sc. Computer Science, Semester 1)  
**Advisor:** Prof. Dr. Andreas Mäder  
**Date:** November 2026  

---

## Abstract

Configuration changes are empirically recognized as the single largest contributor to production network outages. Recent advances in Large Language Models (LLMs) have sparked intense interest in autonomous network configuration agents capable of translating informal, natural-language operator intent directly into device-level configuration changes. Yet standalone LLMs suffer from fundamental reliability flaws when interacting with live network infrastructure: they hallucinate non-existent schema leaves, violate cross-subtree referential integrity (`leafref`) and co-occurrence (`must`) constraints, and lack visibility into runtime forwarding state or management-plane blast radius. Conversely, the IETF model-driven network management stack—comprising the Network Configuration Protocol (NETCONF, RFC 6241), the YANG 1.1 data modeling language (RFC 7950), and the Network Management Datastore Architecture (NMDA, RFC 8342)—provides rigorous transactional primitives, formal schema validation, scratchpad datastores (`<candidate>`), and automatic rollback timers (`:confirmed-commit:1.1`) that predate modern generative AI.

This report investigates a foundational architectural question: *Which steps in a NETCONF/YANG-based configuration and change-management workflow can an AI agent execute reliably, and which must remain strictly deterministic or require human approval?* Structured around the seminar's four guiding dimensions—**Capabilities**, **Knowledge**, **Verification**, and **Responsibility**—we design, implement, and evaluate a five-stage hybrid change-management architecture (`netagent`). Our architecture strictly confines the LLM to semantic intent translation and iterative self-repair on a locked `<candidate>` datastore, while delegating session locking, XML and YANG 1.1 constraint enforcement, structural tree diffing, blast-radius risk classification, confirmed-commit rollback timers, and post-commit operational state verification (`<get>`) to deterministic code and human governance. Using a zero-dependency Python reference implementation (~1,600 lines of code) backed by a strict YANG 1.1 device model (`sample-net.yang`) and a simulated RFC 6241 server, we evaluate the pipeline across eight representative scenarios ($\text{S1}$–$\text{S8}$). Our empirical findings demonstrate that: (1) feeding structured NETCONF `<rpc-error>` diagnostics (`error-tag`, `error-app-tag`, `error-path`, `error-message`) back into the agent prompt enables multi-turn self-repair of both local schema errors and cross-tree `leafref`/`must` violations within $\le 3$ turns; (2) static YANG validation alone is insufficient to prevent operational blackholes ($\text{S5}$) or management-plane lockouts ($\text{S6}$), which require deterministic post-commit `<get>` checks paired with `<cancel-commit/>` and confirmed-commit timers; and (3) deterministic diff classification effectively partitions authority between policy auto-approval for low-risk edits ($\text{S1}$) and mandatory human review for disruptive changes ($\text{S2}$–$\text{S7}$).

---

## Table of Contents

1. [Introduction](#1-introduction)
   - 1.1 [Operational Context: The Fragility of Network Changes](#11-operational-context-the-fragility-of-network-changes)
   - 1.2 [The Promise and Peril of LLM Agents in Network Operations](#12-the-promise-and-peril-of-llm-agents-in-network-operations)
   - 1.3 [Central Thesis: Guarded Autonomy via Model-Driven Primitives](#13-central-thesis-guarded-autonomy-via-model-driven-primitives)
   - 1.4 [Research Questions, Hypotheses, and Contributions](#14-research-questions-hypotheses-and-contributions)
2. [Background and Normative Standards](#2-background-and-normative-standards)
   - 2.1 [The Network Configuration Protocol (NETCONF, RFC 6241)](#21-the-network-configuration-protocol-netconf-rfc-6241)
   - 2.2 [The YANG 1.1 Modeling Language (RFC 7950) and Tree Diagrams (RFC 8340)](#22-the-yang-11-modeling-language-rfc-7950-and-tree-diagrams-rfc-8340)
   - 2.3 [Network Management Datastore Architecture (NMDA, RFC 8342)](#23-network-management-datastore-architecture-nmda-rfc-8342)
3. [Related Work and Failure Taxonomy of Standalone LLMs](#3-related-work-and-failure-taxonomy-of-standalone-llms)
   - 3.1 [Verified Prompt Programming (VPP) and Iterative Verifier Loops](#31-verified-prompt-programming-vpp-and-iterative-verifier-loops)
   - 3.2 [LLM Benchmarks for Network Configuration (NetConfEval and Beyond)](#32-llm-benchmarks-for-network-configuration-netconfeval-and-beyond)
   - 3.3 [Taxonomy of LLM Failure Modes in NETCONF/YANG Workflows](#33-taxonomy-of-llm-failure-modes-in-netconfyang-workflows)
4. [System Architecture and Principled Division of Labor](#4-system-architecture-and-principled-division-of-labor)
   - 4.1 [Architectural Design Principles](#41-architectural-design-principles)
   - 4.2 [Five-Stage Hybrid Change-Management Pipeline](#42-five-stage-hybrid-change-management-pipeline)
   - 4.3 [Division-of-Labor Attribution Matrix](#43-division-of-labor-attribution-matrix)
   - 4.4 [Stage 1 & Stage 2a: Grounding Context and Constrained Agent Proposal](#44-stage-1--stage-2a-grounding-context-and-constrained-agent-proposal)
   - 4.5 [Stage 2b: Deterministic Pre-Commit Gates (G0–G3) and VPP Loop](#45-stage-2b-deterministic-pre-commit-gates-g0g3-and-vpp-loop)
   - 4.6 [Stage 3 & Stage 4: Blast-Radius Risk Scoring and Human Authorization](#46-stage-3--stage-4-blast-radius-risk-scoring-and-human-authorization)
   - 4.7 [Stage 5: Confirmed Commit, Post-Commit State Verification, and Rollback](#47-stage-5-confirmed-commit-post-commit-state-verification-and-rollback)
5. [Reference Prototype Implementation (`netagent`)](#5-reference-prototype-implementation-netagent)
   - 5.1 [Software Architecture and Module Breakdown](#51-software-architecture-and-module-breakdown)
   - 5.2 [Device YANG 1.1 Data Model (`models/sample-net.yang`)](#52-device-yang-11-data-model-modelssample-netyang)
   - 5.3 [Custom RFC 7950 Compiler and Data Tree Engine](#53-custom-rfc-7950-compiler-and-data-tree-engine)
   - 5.4 [Simulated RFC 6241 Server and Operational State Computation](#54-simulated-rfc-6241-server-and-operational-state-computation)
6. [Empirical Evaluation and Scenario Walkthroughs (S1–S8)](#6-empirical-evaluation-and-scenario-walkthroughs-s1s8)
   - 6.1 [Experimental Setup and Baseline Device State](#61-experimental-setup-and-baseline-device-state)
   - 6.2 [Summary of Benchmark Results Across Scenarios S1–S8](#62-summary-of-benchmark-results-across-scenarios-s1s8)
   - 6.3 [Detailed Case Study 1 (S1 & S2): Single-Turn Synthesis and Risk-Tiered Governance](#63-detailed-case-study-1-s1--s2-single-turn-synthesis-and-risk-tiered-governance)
   - 6.4 [Detailed Case Study 2 (S3 & S4): Multi-Turn VPP Self-Repair via `<rpc-error>` Feedback](#64-detailed-case-study-2-s3--s4-multi-turn-vpp-self-repair-via-rpc-error-feedback)
   - 6.5 [Detailed Case Study 3 (S5): Post-Commit Detection of Unreachable Next-Hops](#65-detailed-case-study-3-s5-post-commit-detection-of-unreachable-next-hops)
   - 6.6 [Detailed Case Study 4 (S6): Management-Plane Lockout Recovery via Confirmed Commit](#66-detailed-case-study-4-s6-management-plane-lockout-recovery-via-confirmed-commit)
   - 6.7 [Detailed Case Study 5 (S7 & S8): Human Rejection and Agent Capability Refusal](#67-detailed-case-study-5-s7--s8-human-rejection-and-agent-capability-refusal)
   - 6.8 [Synthesis Along the Four Seminar Guiding Dimensions](#68-synthesis-along-the-four-seminar-guiding-dimensions)
7. [Discussion, Design Guidelines, and Limitations](#7-discussion-design-guidelines-and-limitations)
   - 7.1 [Six Architectural Rules for Guarded Agentic Network Management](#71-six-architectural-rules-for-guarded-agentic-network-management)
   - 7.2 [Context Window Economy: RFC 8340 Trees vs. Raw YANG Modules](#72-context-window-economy-rfc-8340-trees-vs-raw-yang-modules)
   - 7.3 [Limitations and Extensions to Network-Wide Transactions](#73-limitations-and-extensions-to-network-wide-transactions)
8. [Conclusion](#8-conclusion)
9. [References](#9-references)
10. [Appendix: Reproducibility Guide and Full YANG 1.1 Specification](#10-appendix-reproducibility-guide-and-full-yang-11-specification)

---

## 1. Introduction

### 1.1 Operational Context: The Fragility of Network Changes

Modern digital infrastructure relies on continuous, high-availability packet forwarding across enterprise campuses, data center fabrics, and wide-area carrier networks. Paradoxically, the greatest threat to network availability is not hardware failure or natural disaster, but routine human-initiated configuration change. Empirical post-mortem analyses from hyperscale operators—most notably Google's Site Reliability Engineering (SRE) studies [1]—consistently attribute approximately $70\%$ of production outages to changes applied to a live, running system. In traditional network operations, engineers translate high-level service tickets (e.g., *"Provision a new storage VLAN 300 on port eth2 with subnet 10.0.30.1/24"*) into imperative, vendor-specific Command-Line Interface (CLI) sequences executed over SSH.

This CLI-centric paradigm suffers from three structural weaknesses:
1. **Line-by-Line Immediate Execution:** In classic router CLIs (such as Cisco IOS), each command mutates the active configuration immediately upon pressing Enter. A multi-line change that temporarily breaks an access control list (ACL) or routing adjacency mid-script can sever the operator's own SSH session before the remaining lines are pasted.
2. **Lack of Formal Schema Enforcement:** CLI parsers check per-line syntax but rarely validate global cross-configuration invariants prior to activation.
3. **Opaque Rollback Semantics:** Inverting a failed CLI change requires synthesizing the exact negation commands (`no ...`) in the reverse dependency order—a notoriously error-prone manual procedure during an active incident.

To overcome these operational hazards, the Internet Engineering Task Force (IETF) spent two decades standardizing a **model-driven network management architecture** built upon three pillars: the **Network Configuration Protocol (NETCONF, RFC 6241)** [2], the **YANG 1.1 data modeling language (RFC 7950)** [3], and the **Network Management Datastore Architecture (NMDA, RFC 8342)** [5]. Rather than treating configuration as an unstructured stream of text commands, NETCONF and YANG model the device state as a formally typed XML/JSON data tree governed by a strict schema. Changes are staged in an isolated scratchpad datastore (`<candidate>`), checked against syntactic and semantic integrity constraints (`<validate>`), and activated atomically (`<commit>`) with optional hardware-enforced rollback timers (`<commit><confirmed/></commit>`).

### 1.2 The Promise and Peril of LLM Agents in Network Operations

Despite the safety guarantees of NETCONF and YANG, authoring valid XML configuration payloads across complex, deeply nested YANG modules remains tedious and requires specialized expertise in both the protocol (`urn:ietf:params:xml:ns:netconf:base:1.0`) and the target vendor or IETF YANG schemas. Large Language Models (LLMs) offer a compelling opportunity to bridge this usability gap: an LLM agent can accept declarative, natural-language operator intent, inspect the current device state, and automatically synthesize the corresponding structured configuration edit [8], [9].

However, deploying an autonomous LLM agent with direct write access to network devices introduces severe reliability risks. LLMs are probabilistic next-token predictors, not formal compilers. When tasked with generating network configurations, standalone LLMs exhibit three recurring classes of failure:
- **Hallucinated Data Nodes and Lexical Violations:** LLMs frequently invent plausible-sounding XML tags borrowed from other vendors or standards (e.g., emitting `<speed>10G</speed>` on an interface model that only defines `<mtu>`) or violate numeric bounds (e.g., assigning VLAN ID `5000` when IEEE 802.1Q restricts VLAN IDs to `1..4094`).
- **Cross-Subtree Referential and Co-Occurrence Violations:** Even when individual leaves are syntactically valid, LLMs often overlook global datastore invariants defined in distant parts of the YANG model—such as assigning an interface's `<access-vlan>` (`leafref`) to a VLAN ID that has not yet been instantiated under `/vlans/vlan`, or configuring an IPv4 `<address>` while omitting the co-required `<prefix-length>` enforced by an XPath `must` statement.
- **Runtime Operational and Blast-Radius Blindness:** Crucially, **a configuration change can be 100% valid according to the static YANG schema and still cause a catastrophic network outage**. For example, adding a static route toward next-hop `10.99.99.254` satisfies every YANG regex and type constraint on `ipv4-address`, yet if `10.99.99.254` is not reachable via any connected operational subnet, the route remains inactive (`active = false`) and blackholes traffic. Worse still, an LLM instructed to perform maintenance on `mgmt0` may generate `<enabled>false</enabled>`—a tiny, schema-valid boolean flip that immediately severs out-of-band management connectivity and permanently locks out both the agent and human operators.

### 1.3 Central Thesis: Guarded Autonomy via Model-Driven Primitives

The central thesis of this work is that **we do not need to invent ad-hoc AI guardrails from scratch to make LLM network agents safe; the IETF NETCONF/YANG architecture already provides the exact deterministic primitives required to bound, verify, and recover from LLM unreliability—if and only if we enforce a strict division of labor.**

Specifically, an AI agent should *never* interact directly with the `<running>` datastore, *never* execute unvalidated edits, and *never* hold unilateral authority to issue a permanent `<commit/>`. Instead, the LLM must be sandboxed inside a deterministic state machine where:
1. Its role is strictly restricted to proposing incremental `<edit-config>` payloads targeting a locked `<candidate>` datastore (or explicitly refusing out-of-scope requests).
2. Deterministic protocol and schema validators act as an automated **Verified Prompt Programming (VPP)** [8] oracle, intercepting schema, `leafref`, and `must` violations and feeding structured NETCONF `<rpc-error>` diagnostics back to the LLM for self-repair before any human is interrupted.
3. A deterministic policy engine computes the exact structural diff between `<running>` and `<candidate>` to score the blast radius (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`), routing disruptive edits to a human operator while auto-approving trivial updates.
4. All approved changes are provisionally activated via `<commit><confirmed/></commit>` with a strict rollback timer, followed by deterministic post-commit `<get>` verification of `/state` operational leaves before the commit is finalized.

### 1.4 Research Questions, Hypotheses, and Contributions

This report addresses the primary research question of **Topic 4 (Agentic Configuration and Change Management)**:

> **Primary Research Question:** *Which steps in a NETCONF/YANG-based configuration and change-management workflow can an AI agent execute reliably, and which must remain strictly deterministic or require human approval?*

Following the seminar framework, we decompose this question into four sub-questions ($\text{RQ}_1$–$\text{RQ}_4$) and testable hypotheses ($\text{H}_1$–$\text{H}_4$) aligned with the four guiding dimensions (Table 1).

| Guiding Dimension | Research Sub-Question ($\text{RQ}_i$) | Testable Hypothesis ($\text{H}_i$) | Evaluation Scenarios |
| :--- | :--- | :--- | :---: |
| **1. Capabilities** | **$\text{RQ}_1$:** Which classes of configuration tasks (single-leaf updates, coordinated multi-subtree edits, deletions, out-of-model requests) can an LLM reliably synthesize into NETCONF `<edit-config>` payloads? | **$\text{H}_1$:** An LLM can reliably synthesize single- and multi-subtree XML merges/deletions and refuse out-of-model requests (e.g., OSPF/BGP on a static-routing model) when prompted with explicit refusal rules, but must never directly invoke `<commit>`. | $\text{S1}, \text{S2}, \text{S7}, \text{S8}$ |
| **2. Knowledge** | **$\text{RQ}_2$:** What model and device context must be supplied in the agent prompt to minimize schema hallucinations while keeping token consumption compact? | **$\text{H}_2$:** Grounding the system prompt with a compact RFC 8340 YANG tree diagram, the YANG module source, the current `<running>` XML, and structured `<rpc-error>` paths enables convergence within $K \le 3$ turns. | $\text{S2}, \text{S3}, \text{S4}, \text{S8}$ |
| **3. Verification** | **$\text{RQ}_3$:** Which failure modes are caught by static pre-commit YANG validation (`test-then-set` + `<validate>`) versus post-commit operational verification (`<get>`)? | **$\text{H}_3$:** Pre-commit YANG gates catch $100\%$ of syntax, type, range, pattern, `mandatory`, `leafref`, and `must` errors, whereas runtime reachability and next-hop liveness faults require post-commit `<get>` verification paired with `<cancel-commit/>`. | $\text{S3}, \text{S4}, \text{S5}, \text{S6}$ |
| **4. Responsibility** | **$\text{RQ}_4$:** How should change-management authority be partitioned between automated policy approval, human operator sign-off, and protocol-level rollback timers? | **$\text{H}_4$:** Deterministic diff inspection can safely auto-approve `LOW`-risk attribute edits, gate `MEDIUM`/`HIGH`/`CRITICAL` diffs on human approval, and rely on `<commit><confirmed/></commit>` timers to survive even reckless human approvals that sever management connectivity. | $\text{S1}, \text{S5}, \text{S6}, \text{S7}$ |

*Table 1: Alignment of research sub-questions, testable hypotheses, and benchmark scenarios with the four seminar guiding dimensions.*

**Summary of Contributions:**
1. **Failure Taxonomy & Division-of-Labor Framework:** We categorize six distinct failure modes of LLM configuration agents and map every step of the NETCONF/YANG lifecycle to `DETERMINISTIC`, `AGENTIC`, or `HUMAN` execution.
2. **Five-Stage Hybrid Pipeline (`netagent`):** We design and implement a self-contained, dependency-free Python reference prototype (`agentic-netconf-sample/`) featuring a custom RFC 7950 YANG 1.1 compiler, an RFC 8340 tree renderer (verified byte-for-byte against `pyang -f tree`), an in-memory RFC 6241 NETCONF server with deterministic clock timers, a structural diff & risk engine, and dual LLM backends (`ScriptedLLM` and `OpenAICompatibleLLM`).
3. **End-to-End Empirical Evaluation Across Eight Scenarios ($\text{S1}$–$\text{S8}$):** We provide complete, reproducible execution traces—including full NETCONF `<rpc>`/`<rpc-reply>` XML transcripts—demonstrating single-turn synthesis, 3-turn VPP self-repair, post-commit operational rollback, confirmed-commit lockout recovery, human rejection of destructive edits, and safe refusal of out-of-model requests.

---

## 2. Background and Normative Standards

To understand why model-driven network management is uniquely suited for guarding AI agents, we first examine the normative mechanisms defined in the IETF NETCONF, YANG 1.1, and NMDA standards.

### 2.1 The Network Configuration Protocol (NETCONF, RFC 6241)

Standardized in RFC 6241 [2], NETCONF provides a programmatic protocol for installing, manipulating, and deleting the configuration of network devices. NETCONF operates over a persistent, connection-oriented transport (typically SSH, RFC 6242) and encodes all requests and responses as well-formed XML documents inside `<rpc>` and `<rpc-reply>` envelopes within the base namespace `urn:ietf:params:xml:ns:netconf:base:1.0`.

NETCONF is architected as a four-layer stack (Figure 1):
1. **Secure Transport Layer:** Provides authenticated, confidential, connection-oriented session transport (e.g., SSHv2).If the transport session drops unexpectedly, the server automatically releases any locks held by that session and aborts unconfirmed commits.
2. **Messages Layer:** Frames requests in `<rpc message-id="m">` and responses in `<rpc-reply message-id="m">`, returning `<ok/>`, `<data>`, or one or more structured `<rpc-error>` blocks.
3. **Operations Layer:** Defines the primitive protocol operations (`<get>`, `<get-config>`, `<edit-config>`, `<copy-config>`, `<delete-config>`, `<lock>`, `<unlock>`, `<validate>`, `<commit>`, `<cancel-commit>`, `<discard-changes>`, `<close-session>`).
4. **Content Layer:** Consists of the configuration and state data nodes governed by device-specific YANG modules (e.g., `urn:example:sample-net`).

#### 2.1.1 Datastore Separation (`<running>` vs. `<candidate>`)
A core design insight of RFC 6241 is the separation of configuration stores:
- **`<running>` Datastore:** The single active configuration currently controlling the device hardware and forwarding plane.
- **`<candidate>` Datastore (Capability `urn:ietf:params:netconf:capability:candidate:1.0`, RFC 6241 §8.3):** A full-featured scratchpad configuration datastore that can be manipulated without affecting the network. Multiple `<edit-config>` operations can be applied incrementally to `<candidate>`. Changes staged in `<candidate>` have zero effect on packet forwarding until a `<commit>` operation copies `<candidate>` into `<running>`. If staged edits prove invalid or undesirable, `<discard-changes/>` deterministically resets `<candidate>` to an exact copy of `<running>`.

#### 2.1.2 Concurrency Control via Explicit Locking (`<lock>` / `<unlock>`)
When multiple human operators or automation agents interact with a router simultaneously, interleaved edits to `<candidate>` can corrupt transactions or commit unintended partial states. NETCONF prevents this via `<lock>` and `<unlock>` (RFC 6241 §7.5). Acquiring `<lock><target><candidate/></target></lock>` grants the calling session exclusive write access to `<candidate>`. Crucially, RFC 6241 §7.5 mandates two safety preconditions for acquiring a candidate lock:
1. No other session currently holds the lock (otherwise the server returns `<rpc-error>` with `error-tag = lock-denied` and the holder's `<session-id>`).
2. The `<candidate>` datastore must not already contain uncommitted changes (preventing an agent from inadvertently inheriting and committing leftover edits from a previous crashed client).

#### 2.1.3 Incremental Edit Semantics and `test-then-set`
The `<edit-config>` operation (RFC 6241 §7.2) applies an XML `<config>` subtree to the target datastore. Rather than requiring the client to upload the entire device configuration on every change—which would waste LLM output tokens and risk accidental omission of existing subtrees—`<edit-config>` supports fine-grained tree surgery via the `default-operation` parameter (`merge`, `replace`, `none`) and per-element `nc:operation` attributes:
- `merge` (default): Merges the supplied nodes into the target tree, creating missing entries and updating existing leaves.
- `replace`: Replaces the target subtree at the tagged node with the supplied subtree.
- `create`: Strictly creates a new node; fails with `error-tag = data-exists` if the node already exists in the datastore.
- `delete`: Strictly deletes an existing node; fails with `error-tag = data-missing` if the node does not exist.
- `remove`: Deletes the node if present, or silently succeeds if absent.

When the `:validate:1.1` capability (RFC 6241 §8.6) is supported, `<edit-config>` accepts `<test-option>test-then-set</test-option>`, which validates the resulting candidate datastore against the YANG schema before committing the edit to `<candidate>`.

#### 2.1.4 Confirmed Commits and Automatic Rollback (`:confirmed-commit:1.1`)
Perhaps the most critical NETCONF primitive for safe AI automation is the **Confirmed Commit capability** (`urn:ietf:params:netconf:capability:confirmed-commit:1.1`, RFC 6241 §8.4). When a client issues:
```xml
<rpc message-id="5" xmlns="urn:ietf:params:xml:ns:netconf:base:1.0">
  <commit>
    <confirmed/>
    <confirm-timeout>60</confirm-timeout>
  </commit>
</rpc>
```
the device copies `<candidate>` into `<running>` and starts a local countdown timer (default 600 seconds; here 60 seconds). The configuration is now live on the wire, allowing the controller to test operational reachability and forwarding state. To make the change permanent, the client must send a follow-up confirming `<commit/>` (without `<confirmed/>`) before the timer expires. The commit is automatically and deterministically reverted by the device to the exact pre-commit `<running>` snapshot under any of three conditions:
1. **Explicit Cancellation:** The client detects a post-commit operational fault and sends `<cancel-commit/>`.
2. **Timer Expiration (Dead-Man's Switch):** The change severs management connectivity between the controller and the device, preventing the confirming `<commit/>` from arriving within `confirm-timeout` seconds.
3. **Session Termination:** The NETCONF session that issued the confirmed commit closes (when `<persist>` is not used) before confirming the commit.

### 2.2 The YANG 1.1 Modeling Language (RFC 7950) and Tree Diagrams (RFC 8340)

While NETCONF defines the transport and transactional envelope, **YANG 1.1 (RFC 7950)** [3] defines the formal schema and semantic invariants of the configuration and state data trees.

#### 2.2.1 Data Nodes and Lexical Type Restrictions
A YANG module organizes data hierarchically into three primary interior and leaf node kinds:
- **`container`:** An interior node that groups related child statements and appears at most once under its parent.
- **`list`:** An interior node representing a collection of entries, each uniquely identified by one or more key leaves declared via `key "<leaf-name>"`.
- **`leaf`:** A terminal node holding a single typed scalar value and no child elements.

YANG provides rich built-in types (`int8`..`int64`, `uint8`..`uint64`, `string`, `boolean`, `enumeration`, `leafref`, `identityref`, `union`, etc.) and allows model authors to define reusable constrained types via `typedef`. Type restrictions are checked lexically and numerically during XML parsing:
- **`range`:** Constrains integer types to one or more intervals, e.g., `uint16 { range "1..4094"; }` for IEEE 802.1Q VLAN IDs or `uint16 { range "68..9216"; }` for interface MTU.
- **`length`:** Constrains the character length of strings, e.g., `string { length "1..32"; }`.
- **`pattern`:** Constrains strings to match an XML Schema regular expression, e.g., `pattern '(eth|mgmt)[0-9]+'` for interface names or dotted-quad regular expressions for IPv4 addresses and prefixes.

#### 2.2.2 Datastore-Level Semantic Constraints (RFC 7950 §8)
Beyond single-leaf type checking, RFC 7950 Section 8 specifies datastore-wide constraints that must hold across the entire configuration tree whenever `<validate>` or `<commit>` is executed:
1. **Mandatory Nodes (`mandatory true`):** If a leaf is declared `mandatory true`, every instance of its enclosing list entry or presence container must explicitly configure that leaf. Missing mandatory leaves trigger a NETCONF `<rpc-error>` with `error-tag = data-missing`.
2. **Referential Integrity (`leafref` with `require-instance true`):** A leaf of type `leafref` specifies an XPath `path` pointing to another leaf in the schema (e.g., `path "/sn:vlans/sn:vlan/sn:id"`). By default in YANG 1.1 (`require-instance true`, RFC 7950 §9.9.3), the value configured in the `leafref` leaf must match the value of an actual, existing target leaf instance in the datastore. If an interface configures `<access-vlan>50</access-vlan>` when VLAN 50 does not exist in `/vlans/vlan`, validation fails with `error-tag = data-missing` and `error-app-tag = instance-required` (RFC 7950 §15.5).
3. **XPath 1.0 Co-Occurrence and Invariant Assertions (`must`):** Any data node may declare one or more `must` statements containing an XPath 1.0 boolean expression evaluated against the datastore, paired with a human-readable `error-message`. For example, on an `/interfaces/interface/ipv4` container:
   ```yang
   must "(address and prefix-length) or (not(address) and not(prefix-length))" {
     error-message "address and prefix-length must be configured together";
   }
   ```
   If the XPath expression evaluates to `false`, validation fails with `error-tag = operation-failed`, `error-app-tag = must-violation` (RFC 7950 §15.4), and the custom `error-message`.

#### 2.2.3 RFC 8340 YANG Tree Diagrams
Full YANG modules—especially standard IETF or OpenConfig models—contain verbose descriptions, revision histories, and boilerplate that consume thousands of tokens in an LLM context window. **RFC 8340 (YANG Tree Diagrams)** [4] standardizes a compact, human- and machine-readable ASCII notation generated by tools such as `pyang -f tree`. Each node is rendered on a single line showing:
- Configuration flag: `rw` (`config true`, read-write) or `ro` (`config false`, read-only operational state).
- Node name and cardinality/optionality marker: `*` for lists (followed by `[key]`), `?` for optional leaves/containers, and no suffix for mandatory leaves or key leaves.
- Type summary: base/typedef name, or `-> /target/path` for `leafref` leaves.

For example, the entire 212-line `sample-net.yang` module compiles into a 25-line RFC 8340 tree diagram (~135 tokens), giving an LLM an immediate structural map of valid paths, keys, optionality, and `leafref` targets.

### 2.3 Network Management Datastore Architecture (NMDA, RFC 8342)

Standardized in RFC 8342 [5] and applied across core IETF models such as `ietf-interfaces` (RFC 8343) [6] and `ietf-ip` (RFC 8344) [7], the **Network Management Datastore Architecture (NMDA)** formalizes the distinction between **intended configuration** (`config true`) and **applied/operational state** (`config false`).

A critical lesson from NMDA for AI agent design is that **successful configuration commit does not imply operational success**. When a router accepts a configuration commit:
- An interface may be configured with `<enabled>true</enabled>` (`config true`), yet its physical link may be unplugged or down, resulting in `<oper-status>down</oper-status>` (`config false`).
- A static route may be configured with `<prefix>172.16.0.0/12</prefix>` and `<next-hop>10.99.99.254</next-hop>` (`config true`), yet if the routing table RIB/FIB cannot resolve `10.99.99.254` to any connected, operational (`up`) interface subnet, the route is not installed into forwarding (`<active>false</active>` in `config false`).

NETCONF's `<get-config>` operation retrieves *only* `config true` nodes, whereas `<get>` retrieves *both* `config true` configuration and `config false` operational state. Consequently, any change-management pipeline that stops after `<commit>` without querying `<get>` is blind to silent operational failures.

---

## 3. Related Work and Failure Taxonomy of Standalone LLMs

### 3.1 Verified Prompt Programming (VPP) and Iterative Verifier Loops

The foundational paradigm for combining LLMs with external network verifiers was established by Mondal et al. in *"What do LLMs need to Synthesize Correct Router Configurations?"* (ACM HotNets '23) [8]. Evaluating GPT-4 on router configuration translation (Cisco to Juniper) and policy synthesis, the authors found that standalone GPT-4 frequently produced syntactic errors, topology mismatches, and policy violations. To overcome this, Mondal et al. introduced **Verified Prompt Programming (VPP)**, combining GPT-4 with three deterministic components:
1. Syntax parsers that pinpoint exact line/token errors;
2. Semantic static verifiers (Batfish) that check routing and reachability invariants; and
3. Localized counterexample feedback injected back into the LLM prompt in a multi-turn repair loop.

While VPP demonstrated a $6\times$–$10\times$ reduction in human effort on CLI configurations using offline Batfish simulation, it did not address model-driven NETCONF/YANG protocols, datastore locking, risk-tiered human governance, or runtime post-commit verification on live devices. Our architecture extends VPP directly into the native NETCONF/YANG protocol stack: instead of requiring an external offline simulator to reverse-engineer CLI semantics, we exploit the YANG 1.1 compiler and NETCONF's built-in `test-then-set` and `<validate>` operations to generate exact RFC 6241 `<rpc-error>` counterexamples (complete with XPath `<error-path>` and `<error-app-tag>`), and we complement static pre-commit VPP with post-commit operational verification via `<get>` and `<cancel-commit/>`.

### 3.2 LLM Benchmarks for Network Configuration (NetConfEval and Beyond)

In *"NetConfEval: Can LLMs Facilitate Network Configuration?"* (ACM CoNEXT '24) [9], Wang et al. conducted a comprehensive benchmark of commercial and open-weight LLMs (including GPT-4, GPT-3.5, CodeLlama, and Mistral) across four network configuration tasks:
1. Translating natural-language requirements into formal specification calls;
2. Routing operator requests to appropriate API/function calls;
3. Generating low-level configurations from high-level intent; and
4. Extracting routing policies from documentation.

NetConfEval highlighted two key findings directly relevant to our work:
- **Context Structuring Matters ($\text{RQ}_2$):** Supplying formal schema definitions and structured API signatures dramatically reduces hallucinated parameters compared to zero-shot prompting, though context window overflow degrades accuracy on large specifications.
- **Function-Call Boundaries and Hallucinations ($\text{RQ}_1$):** When a user requests a feature not supported by the underlying schema or API, LLMs strongly tend to fabricate plausible-looking parameters unless explicitly instructed and given a structured refusal (`abort`) path.

### 3.3 Taxonomy of LLM Failure Modes in NETCONF/YANG Workflows

Synthesizing prior literature [8], [9] and our own empirical testing with NETCONF/YANG payloads, we classify the failure modes of unconstrained LLM configuration agents into six distinct categories (**F1–F6**) ordered from lowest-level syntax to highest-level operational impact (Table 2).

| Failure ID | Failure Category | Concrete Example in `sample-net.yang` | Where It Occurs | Required Guardrail Mechanism |
| :---: | :--- | :--- | :--- | :--- |
| **F1** | **Envelope & XML Malformedness** | LLM outputs conversational markdown without valid JSON, unclosed XML tags, or omits the `<config xmlns="...base:1.0">` root wrapper. | Pre-parse / Transport | **Gate G0 & G1** (Deterministic JSON & XML parser) $\rightarrow$ VPP repair loop. |
| **F2** | **Schema & Type Hallucinations** | LLM invents `<speed>10G</speed>` under `/interfaces/interface`, or sets VLAN `<id>5000</id>` (violating `range "1..4094"`), or names an interface `ge-0/0/0` (violating `pattern '(eth\|mgmt)[0-9]+'`). | Static Schema (Local Node) | **Gate G2** (`<edit-config>` `test-then-set` lexical/schema check) $\rightarrow$ VPP repair loop. |
| **F3** | **Cross-Subtree Invariant Violations** | LLM sets `eth1` `<access-vlan>50</access-vlan>` without creating `/vlans/vlan[id='50']` (`leafref` violation), omits mandatory `<name>` on a new VLAN, or sets IPv4 `<address>` without `<prefix-length>` (`must` violation). | Static Schema (Global Datastore) | **Gate G2** (`<validate>` RFC 7950 §8 constraint engine) $\rightarrow$ VPP repair loop. |
| **F4** | **No-Op or Destructive Drift** | LLM emits an `<edit-config>` that leaves `<candidate>` identical to `<running>`, or uses `nc:operation="delete"` to wipe critical production routes/VLANs. | Candidate Diff / Policy | **Gate G3** (Non-empty structural diff) + **Stage 3 & 4** (Risk classifier + Human gate). |
| **F5** | **Out-of-Model Hallucination** | Operator asks for OSPF Area 0 and eBGP peering on a device whose YANG model (`sample-net.yang`) only supports static routing; unconstrained LLM invents `<ospf>` and `<bgp>` containers. | Intent Analysis | **Stage 2a** (Explicit prompt rule + RFC 8340 schema grounding $\rightarrow$ structured `{"abort": "..."}`). |
| **F6** | **Schema-Valid Operational Outage / Lockout** | LLM adds static route `172.16.0.0/12` via unreachable next-hop `10.99.99.254` (passes `<validate>`!), or sets `<enabled>false</enabled>` on `mgmt0` (severs management plane!). | Post-Commit Runtime | **Stage 5a–5c** (`<commit><confirmed/>` 60s timer + `<get>` `/state` verification + `<cancel-commit/>`). |

*Table 2: Six-tier taxonomy of LLM failure modes in NETCONF/YANG workflows and their corresponding deterministic or human guardrails.*

> [!IMPORTANT]
> **Key Architectural Insight from Table 2:**  
> Failures **F1–F3** can be resolved *entirely autonomously* inside the pre-commit VPP loop by pairing the LLM with a deterministic YANG validator on `<candidate>`. Failures **F4–F5** require capability-boundary refusal and risk-based human governance. Failure **F6** cannot be detected by *any* static YANG validator prior to activation and therefore strictly requires NETCONF's `:confirmed-commit:1.1` timer and post-commit NMDA `<get>` state verification.


---

## 4. System Architecture and Principled Division of Labor

### 4.1 Architectural Design Principles

To address our primary research question systematically, we design our change-management system around four non-negotiable architectural principles:

1. **Principle of Least Agentic Privilege:** The LLM agent is never given direct socket or RPC access to the NETCONF server. Instead, the LLM is invoked as a pure function $\mathcal{A}(\text{Prompt}, \text{History}) \rightarrow \text{JSON}(\texttt{rationale}, \texttt{edit\_config} \mid \texttt{abort})$ that can only propose a single `<config>` subtree for `<candidate>` or abort. It cannot issue `<lock>`, `<commit>`, or `<unlock>`.
2. **Principle of Sandboxed Self-Repair (Pre-Commit VPP):** All syntactic, lexical, type-range, `mandatory`, `leafref`, and `must` errors are intercepted on the locked `<candidate>` datastore (`<edit-config>` with `test-then-set` followed by `<validate>`). When an error occurs, the candidate datastore is immediately reset via `<discard-changes/>` and the structured `<rpc-error>` diagnostics are fed back to the LLM for up to $K = 3$ turns before surfacing any failure to a human operator.
3. **Principle of Deterministic Blast-Radius Governance:** The LLM is never trusted to judge the risk of its own configuration change. Instead, a deterministic tree-diff engine computes the exact minimal set of created, modified, and deleted nodes $\Delta = \text{diff}(\mathcal{T}_{\text{running}}, \mathcal{T}_{\text{candidate}})$, and a rule-based classifier (`assess_risk`) maps $\Delta$ to an ordered severity level (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`).
4. **Principle of Provisional Activation & Closed-Loop Verification:** No change—even one approved by a human operator—is ever applied via an immediate permanent `<commit/>`. Every change is activated via `<commit><confirmed/><confirm-timeout>60</confirm-timeout></commit>` and subjected to a deterministic post-commit `<get>` check over `/state` before a confirming `<commit/>` is issued.

### 4.2 Five-Stage Hybrid Change-Management Pipeline

Figure 2 illustrates the end-to-end control flow of our five-stage hybrid pipeline implemented in `netagent/pipeline.py`, explicitly color-coding and labeling which actor (**Deterministic**, **Agentic LLM**, or **Human Operator**) controls each transition.

```mermaid
flowchart TD
    subgraph Stage1["Stage 1: Session, Lock & Context (DETERMINISTIC)"]
        S1["Open NETCONF Session (<hello>)\n<lock><target><candidate/></target></lock>\n<get-config><source><running/></source></get-config>\nRender RFC 8340 YANG Tree + YANG Source"]
    end

    subgraph Stage2["Stage 2: Synthesis & Pre-Commit VPP Loop (AGENTIC + DETERMINISTIC)"]
        S2A["Stage 2a (AGENTIC LLM):\nSynthesize JSON Proposal\n{rationale, edit_config} or {abort}"]
        G0["Gate G0 (DETERMINISTIC):\nJSON Envelope Parser"]
        G1["Gate G1 (DETERMINISTIC):\nXML Well-Formedness & <config> Root"]
        G2["Gate G2 (DETERMINISTIC):\n<edit-config> (test-then-set) + <validate>\n(Types, Ranges, Patterns, mandatory, leafref, must)"]
        G3["Gate G3 (DETERMINISTIC):\nTree Diff Δ = diff(running, candidate) ≠ ∅"]
        ABORT["Outcome: ABORTED_BY_AGENT\n(<discard-changes/>, <unlock>)"]
        VFAIL["Outcome: VALIDATION_FAILED\n(After K=3 exhausted turns)"]
    end

    subgraph Stage3["Stage 3: Blast-Radius Risk Scoring (DETERMINISTIC)"]
        S3["Inspect Candidate Diff Δ (assess_risk)\nClassify Risk ∈ {LOW, MEDIUM, HIGH, CRITICAL}"]
    end

    subgraph Stage4["Stage 4: Authorization Gate (HUMAN / POLICY)"]
        S4P["Policy Auto-Approval (DETERMINISTIC)\n(When Risk < Threshold MEDIUM)"]
        S4H["Human Operator Review (HUMAN)\nInspect Intent, Rationale, Diff Δ, XML & Risk"]
        HREJ["Outcome: REJECTED_BY_HUMAN\n(<discard-changes/>, <unlock>)"]
    end

    subgraph Stage5["Stage 5: Confirmed Commit & Operational Verification (DETERMINISTIC)"]
        S5A["Stage 5a (DETERMINISTIC):\n<commit><confirmed/><confirm-timeout>60</confirm-timeout></commit>"]
        S5B["Stage 5b (DETERMINISTIC):\nQuery <get> (/state subtree)\nCheck management-reachable, oper-status=='up', route active==true"]
        S5C_OK["Stage 5c Finalize (DETERMINISTIC):\nConfirming <commit/> + <unlock>\nOutcome: COMMITTED"]
        S5C_CANCEL["Stage 5c Explicit Rollback (DETERMINISTIC):\n<cancel-commit/> + <unlock>\nOutcome: ROLLED_BACK"]
        S5C_TIMER["Stage 5c Timer Rollback (DETERMINISTIC):\nMgmt Plane Severed -> 60s Timer Expires on Device\nOutcome: ROLLED_BACK"]
    end

    S1 --> S2A
    S2A -->|"JSON string"| G0
    G0 -->|"Valid JSON with 'abort'"| ABORT
    G0 -->|"Valid JSON with 'edit_config'"| G1
    G1 -->|"Well-formed <config>"| G2
    G2 -->|"YANG Valid"| G3
    G0 & G1 & G2 & G3 -->|"Error Feedback (<rpc-error>)\nAttempt < 3"| S2A
    G0 & G1 & G2 & G3 -->|"Attempt == 3"| VFAIL
    G3 -->|"Non-empty Diff Δ"| S3
    S3 -->|"Risk == LOW"| S4P
    S3 -->|"Risk ≥ MEDIUM"| S4H
    S4H -->|"Rejected"| HREJ
    S4P --> S5A
    S4H -->|"Approved"| S5A
    S5A --> S5B
    S5B -->|"Mgmt Unreachable"| S5C_TIMER
    S5B -->|"Mgmt Reachable, State Check Failed"| S5C_CANCEL
    S5B -->|"All Operational Invariants Hold"| S5C_OK
```
*Figure 2: Complete control-flow architecture of the five-stage hybrid NETCONF/YANG change-management pipeline (`netagent`).*

### 4.3 Division-of-Labor Attribution Matrix

Table 3 provides the complete mapping of every sub-step in the workflow to its execution mode (`DETERMINISTIC`, `AGENTIC`, or `HUMAN`), the underlying NETCONF/YANG mechanism, and the exact reason why that actor is assigned responsibility.

| Stage | Sub-Step | Assigned Actor | NETCONF / YANG Mechanism | Why This Actor Must Own This Step |
| :---: | :--- | :---: | :--- | :--- |
| **1** | Session Setup, Candidate Lock & Context Fetch | `DETERMINISTIC` | `<hello>`, `<lock>` (`candidate`), `<get-config>` (`running`), RFC 8340 tree | Prevents concurrent edit race conditions; guarantees the LLM observes ground-truth device configuration and formal schema. |
| **2a** | Semantic Intent-to-Config Translation (or Refusal) | `AGENTIC (LLM)` | Structured JSON proposal containing `<config>` XML or `abort` reason | Exploits LLM semantic understanding to bridge unstructured operator language and hierarchical XML, or detect out-of-model requests. |
| **2b** | Gate G0: JSON Envelope Validation | `DETERMINISTIC` | `json.loads` + schema check (`edit_config` vs. `abort`) | Guarantees well-typed control flow before touching XML or NETCONF RPCs. |
| **2b** | Gate G1: XML Syntax & Namespace Root Check | `DETERMINISTIC` | `ET.fromstring` + `<config xmlns="...base:1.0">` check | Catches malformed XML tags or wrong root elements before sending RPCs to the server. |
| **2b** | Gate G2: Schema, Type, `mandatory`, `leafref` & `must` Check | `DETERMINISTIC` | `<edit-config>` (`test-then-set`) + `<validate>` (`candidate`) | Formal compiler verification has zero false negatives on RFC 7950 constraints and produces exact `<error-path>` counterexamples for VPP repair. |
| **2b** | Gate G3: Structural Candidate Diff Verification | `DETERMINISTIC` | `<get-config>` (`candidate`) + `diff_trees(running, candidate)` | Rejects no-op proposals where the LLM emits configuration values already present in `<running>`. |
| **3** | Blast-Radius & Risk Classification | `DETERMINISTIC` | `assess_risk(schema, running, candidate, changes)` | Prevents an LLM from understating the risk of its own edits; deterministically flags `mgmt0`, routing, IPv4, and `delete` operations. |
| **4** | Change Authorization Gate | `HUMAN` *(or Policy for `LOW`)* | Operator review of `ReviewRequest` (`diff`, `rationale`, `risk`, `XML`); `<discard-changes/>` on reject | Keeps humans accountable for `MEDIUM`/`HIGH`/`CRITICAL` changes while eliminating human toil on safe `LOW`-risk attribute updates. |
| **5a** | Provisional Activation with Hardware Timer | `DETERMINISTIC` | `<commit><confirmed/><confirm-timeout>60</confirm-timeout></commit>` | Enforces a device-side dead-man's switch (`RFC 6241 §8.4`) that survives controller crashes or management-plane lockouts. |
| **5b** | Post-Commit Operational State Verification | `DETERMINISTIC` | `<get>` inspection of `config false` `/state` subtree | Detects runtime operational failures (e.g., inactive static routes with unreachable next-hops) that static YANG validation cannot see. |
| **5c** | Finalize Commit or Rollback & Unlock | `DETERMINISTIC` | Confirming `<commit/>` or `<cancel-commit/>` (or 60s timeout), `<unlock>`, `<close-session/>` | Permanently persists the change if and only if all operational invariants hold; otherwise restores `<running>` to its exact pre-change state. |

*Table 3: Principled division of labor across the five-stage NETCONF/YANG configuration lifecycle.*

### 4.4 Stage 1 & Stage 2a: Grounding Context and Constrained Agent Proposal

In **Stage 1**, the deterministic controller opens a NETCONF session, acquires an exclusive lock on `<candidate>` via `<lock>`, and retrieves the current active configuration via `<get-config><source><running/></source></get-config>`. It then constructs the initial prompt (`build_initial_messages` in `netagent/llm.py`) comprising:
1. **Role & Authority Boundary:** Instructs the LLM that it translates an operator's change request into a single `<edit-config>` payload targeting `<candidate>`, and explicitly notes: *"You never commit: deterministic checks and possibly a human will review your proposal before anything is applied."*
2. **Strict Output Contract:** Requires a single JSON object matching one of two schemas:
   ```json
   {"rationale": "<one or two sentences>", "edit_config": "<config xmlns=\"urn:ietf:params:xml:ns:netconf:base:1.0\">...</config>"}
   ```
   or, if the request is unsupported by the YANG module, unsafe, or ambiguous:
   ```json
   {"abort": "<reason and what the operator should clarify>"}
   ```
3. **Minimal-Edit & Operation Rules:** Directs the LLM to include *only* the nodes that must change, always include list key leaves (`<name>`, `<id>`, `<prefix>`), use the module namespace `urn:example:sample-net`, and declare `xmlns:nc="urn:ietf:params:xml:ns:netconf:base:1.0"` when using `nc:operation="delete" | "remove" | "create" | "replace"`.
4. **Dual Schema Grounding (`RQ2`):** Appends both the compact **RFC 8340 YANG tree diagram** (for fast structural navigation of paths, keys, and `leafref` targets) and the **YANG module source** (`sample-net.yang`, which exposes exact regex patterns, numeric ranges, `mandatory` flags, and `must` expressions).
5. **Ground-Truth Device State:** Supplies the exact XML serialization of `<running>` alongside the operator's natural-language intent.

### 4.5 Stage 2b: Deterministic Pre-Commit Gates (G0–G3) and VPP Loop

Whenever the LLM returns a completion on attempt $k \in \{1, \dots, K\}$ (with $K = 3$), the pipeline subjects it to four sequential deterministic gates before exiting Stage 2:

- **Gate G0 (Envelope Validation):** Strips optional Markdown code fences (`` ```json ... ``` ``) and parses the JSON object. If the JSON is malformed or lacks both `edit_config` and `abort`, Gate G0 records a `G0 (JSON format)` error and triggers a retry turn. If `abort` is present, the pipeline cleanly executes `<discard-changes/>` and `<unlock>` and terminates with `Outcome.ABORTED_BY_AGENT`.
- **Gate G1 (XML Syntax & Root Element Check):** Parses the `edit_config` string using Python's `xml.etree.ElementTree` (`parse_config_payload`). Verifies that the XML is well-formed and that its root element is `<config>` in the NETCONF base namespace `urn:ietf:params:xml:ns:netconf:base:1.0`.
- **Gate G2 (NETCONF `<edit-config>` `test-then-set` & `<validate>`):** First resets `<candidate>` via `<discard-changes/>` to ensure a clean slate, then issues:
  ```xml
  <rpc message-id="m" xmlns="urn:ietf:params:xml:ns:netconf:base:1.0">
    <edit-config>
      <target><candidate/></target>
      <test-option>test-then-set</test-option>
      <config> ... </config>
    </edit-config>
  </rpc>
  ```
  followed by `<validate><source><candidate/></source></validate>`. During Gate G2, the simulated NETCONF device executes full lexical, structural, and semantic validation:
  1. Verifies that every element belongs to `urn:example:sample-net` and exists in the parent `SchemaNode` (`unknown-namespace`, `unknown-element`).
  2. Rejects any attempt to edit `config false` nodes (`invalid-value: <state> is config false`).
  3. Checks list keys (`missing-element`, `bad-attribute` if an operation is placed on a key leaf) and operation semantics (`data-exists` on duplicate `create`, `data-missing` on missing `delete`).
  4. Validates all leaf values against their `YangType` base types, integer `range` intervals, string `length` bounds, `pattern` regular expressions, and `enumeration` sets (`invalid-value`).
  5. Evaluates RFC 7950 Section 8 datastore-wide constraints across the entire candidate tree (`validate_tree`):
     - Missing `mandatory true` leaves $\rightarrow$ `error-tag: data-missing`, `error-path: /sn:...`
     - Dangling `leafref` values not present in `instance_values(schema, tree, target)` $\rightarrow$ `error-tag: data-missing`, `error-app-tag: instance-required`, `error-path: /sn:...`
     - Violated XPath `must` expressions $\rightarrow$ `error-tag: operation-failed`, `error-app-tag: must-violation`, `error-message: <custom message>`.
- **Gate G3 (Non-Empty Structural Diff Check):** Fetches `<get-config><source><candidate/></source></get-config>` and computes the structural diff $\Delta = \text{diff\_trees}(\text{schema}, \mathcal{T}_{\text{running}}, \mathcal{T}_{\text{candidate}})$. If $\Delta = \emptyset$, Gate G3 rejects the proposal because it produces no effective change relative to `<running>`.

If any of Gates G0–G3 fail on attempt $k < K$, the deterministic controller formats all collected errors into a structured user feedback message (`feedback_message`):
```text
Your previous proposal was rejected by the deterministic checks:
- G2 (NETCONF/YANG validation): unknown-element at /sn:interfaces/sn:interface[sn:name='eth2']: element <speed> does not exist in the data model at /interfaces/interface
- G2 (NETCONF/YANG validation): invalid-value at /sn:vlans/sn:vlan: invalid value for id: 5000 is outside the allowed range 1..4094
Reply with a corrected JSON object, or with {"abort": "..."} if the request cannot be implemented.
```
This localized diagnostic feedback drives the LLM to self-repair its proposal in the next turn.

### 4.6 Stage 3 & Stage 4: Blast-Radius Risk Scoring and Human Authorization

Once a proposal passes Gates G0–G3, **Stage 3** invokes the deterministic risk classifier (`assess_risk` in `netagent/policy.py`). Rather than inspecting raw XML text (which can be formatted in many equivalent ways), `assess_risk` inspects the canonical list of tree changes $\Delta = \{c_1, \dots, c_m\}$ between `<running>` and `<candidate>` and assigns the maximum severity across six ordered rules:

$$\text{Risk}(\Delta) = \max_{c \in \Delta} \text{rule\_severity}(c) \in \{\texttt{LOW}(1), \texttt{MEDIUM}(2), \texttt{HIGH}(3), \texttt{CRITICAL}(4)\}$$

Specifically:
1. **`CRITICAL` (Level 4) — Management-Plane Modification:** Any change whose path touches `/interfaces/interface[name='mgmt0']` is immediately classified as `CRITICAL`, as misconfiguring the out-of-band management interface threatens complete device lockout.
2. **`HIGH` (Level 3) — Structural Deletions, Routing & Addressing Changes, or Port Shutdowns:**
   - Deleting an entire list entry (`c.is_entry and c.op == "delete"`, e.g., deleting a VLAN, interface, or static route);
   - Modifying or adding any entry under `/routing/static-route` (alters L3 packet forwarding);
   - Setting `/enabled` to `false` on any interface (administratively shuts down a link); or
   - Modifying any leaf under `/ipv4/` (`address` or `prefix-length`).
3. **`MEDIUM` (Level 2) — Layer-2 Provisioning & Port Activation:**
   - Creating or modifying entries under `/vlans/vlan`;
   - Reassigning an interface's `/access-vlan` leafref; or
   - Setting `/enabled` to `true` on an interface.
4. **`LOW` (Level 1) — Non-Disruptive Attribute Updates:**
   - Modifying only `/description` or `/mtu` within schema-valid bounds (`68..9216`).

In **Stage 4**, the pipeline compares $\text{Risk}(\Delta)$ against the configured `approval_threshold` (default: `RiskLevel.MEDIUM`):
- If $\text{Risk}(\Delta) < \texttt{MEDIUM}$ (i.e., `LOW`), the deterministic policy gate auto-approves the change (`Stage 4: Policy Auto-Approval`), allowing routine documentation and MTU updates to execute with zero human toil.
- If $\text{Risk}(\Delta) \ge \texttt{MEDIUM}$, the pipeline pauses and constructs a `ReviewRequest` containing the operator intent, the agent's rationale, the candidate diff $\Delta$, the risk level and reasons, and the exact `<edit-config>` XML. Importantly, **the pipeline enforces a fail-closed default**: if no `approval_callback` is provided for a `MEDIUM+` change, `human_approved` defaults to `False`. If the human reviewer rejects the change, the controller immediately issues `<discard-changes/>` and `<unlock>`, returning `Outcome.REJECTED_BY_HUMAN` with `<running>` completely untouched.

### 4.7 Stage 5: Confirmed Commit, Post-Commit State Verification, and Rollback

When a change is authorized in Stage 4, **Stage 5** executes a three-part closed-loop activation protocol (`Stage 5a` $\rightarrow$ `Stage 5b` $\rightarrow$ `Stage 5c`):

1. **Stage 5a (Provisional Activation via Confirmed Commit):** The controller issues `<commit><confirmed/><confirm-timeout>60</confirm-timeout></commit>`. The device snapshots the pre-commit `<running>` tree into `self.pending.rollback`, copies `<candidate>` into `<running>`, and sets a hardware rollback deadline at $t_{\text{now}} + 60\text{s}$.
2. **Stage 5b (Post-Commit Operational Verification):** The controller checks whether the newly activated configuration satisfies three operational invariants (`verify_operational_state` in `netagent/policy.py`):
   - **Invariant 1 (Management-Plane Reachability):** `/state/management-reachable` must be `true` (meaning `mgmt0` is administratively enabled, link-up, and configured with an IPv4 subnet containing the management station `198.51.100.1`). If `management-reachable` is `false`, the controller has lost network connectivity to the device and *cannot* send any further RPCs! In our simulation, when `management-reachable == false`, the pipeline advances the device clock past the 60-second `confirm-timeout` (`device.advance_time(61)`), triggering the device's internal `_check_timeout()` rollback mechanism.
   - **Invariant 2 (Interface Operational Liveness):** For every interface configured with effective `enabled == true` in `<candidate>`, the operational state `/state/interface[name=...]/oper-status` returned by NETCONF `<get>` must equal `'up'`.
   - **Invariant 3 (Static Route Next-Hop Resolution):** For every static route configured in `/routing/static-route[prefix=...]`, the operational state `/state/static-route[prefix=...]/active` returned by NETCONF `<get>` must equal `true` (meaning its `next-hop` IPv4 address falls within at least one connected, operational `up` interface subnet and is not the router's own interface IP).
3. **Stage 5c (Finalization or Rollback):**
   - If all three operational invariants hold, the controller sends the confirming `<commit/>` (clearing the rollback timer), unlocks `<candidate>`, closes the session, and returns `Outcome.COMMITTED`.
   - If management connectivity is intact (`Invariant 1` holds) but `Invariant 2` or `Invariant 3` fails, the controller immediately sends `<cancel-commit/>`, which deterministically restores `<running>` and `<candidate>` to the pre-commit snapshot, unlocks `<candidate>`, and returns `Outcome.ROLLED_BACK`.

---

## 5. Reference Prototype Implementation (`netagent`)

### 5.1 Software Architecture and Module Breakdown

To validate our architecture without external service dependencies or fragile third-party mocks, we implemented the entire stack in pure Python 3.10 inside `agentic-netconf-sample/`. Table 4 summarizes the modules and their line counts (~1,600 lines of library code plus ~200 lines of unit/integration tests).

| File / Module | Lines of Code | Primary Responsibility |
| :--- | :---: | :--- |
| `models/sample-net.yang` | 212 | Normative YANG 1.1 device model (`pyang --strict -Wall --lint` clean). |
| `netagent/yang/parser.py` | 224 | Generic RFC 7950 §6 lexer and recursive-descent statement parser (handles comments, quoting, `+` concatenation, RFC 7950 §6.1.3 indentation stripping). |
| `netagent/yang/schema.py` | 455 | Compiles AST into `Schema` / `SchemaNode` / `YangType` objects; resolves `leafref` targets; renders RFC 8340 tree diagrams (`tree_text()`). |
| `netagent/yang/must.py` | 38 | Registry of reviewed evaluators for YANG `must` XPath constraints; fails closed if an unregistered `must` expression is loaded. |
| `netagent/datatree.py` | 407 | Schema-driven XML $\leftrightarrow$ Python `Tree` conversion, RFC 7950 §8 validation (`validate_tree`), and structural diffing (`diff_trees`). |
| `netagent/device.py` | 587 | Simulated RFC 6241 NETCONF server (`<get>`, `<get-config>`, `<edit-config>`, `<validate>`, `<lock>`, `<unlock>`, `<commit>`, `<cancel-commit>`, `<discard-changes>`, monotonic `Clock`, `compute_state`). |
| `netagent/client.py` | 162 | NETCONF XML client recording complete `("client", xml)` / `("server", xml)` transcripts and parsing `<rpc-error>` replies into `RpcErrorInfo`. |
| `netagent/llm.py` | 184 | System/user prompt builder, VPP feedback formatter, JSON envelope parser, offline `ScriptedLLM`, and live `OpenAICompatibleLLM`. |
| `netagent/policy.py` | 192 | Deterministic pre-commit risk classifier (`assess_risk`) and post-commit operational state verifier (`verify_operational_state`). |
| `netagent/pipeline.py` | 545 | Orchestrates the 5-stage hybrid workflow (`run_pipeline`) and records step-by-step provenance (`StepRecord`, `AttemptRecord`, `PipelineResult`). |
| `netagent/scenarios.py` | 501 | Defines the baseline router configuration and the 8 evaluation scenarios ($\text{S1}$–$\text{S8}$). |
| `netagent/cli.py` | 219 | Command-line interface (`scenarios`, `scenario <ID>`, `tree`, `run <intent>`). |
| `tests/test_netagent.py` | 198 | Automated `unittest` suite verifying byte-identical `pyang` tree rendering, XML round-tripping, constraint detection, lock contention, confirmed-commit timeouts, and all 8 scenarios. |

*Table 4: Codebase structure of the `netagent` reference implementation.*

### 5.2 Device YANG 1.1 Data Model (`models/sample-net.yang`)

Our device model (`urn:example:sample-net`, prefix `sn`) is loosely inspired by `ietf-interfaces` (RFC 8343) [6] and `ietf-ip` (RFC 8344) [7], specifically designed to exercise every YANG 1.1 constraint category in under 220 lines:

1. **Custom Typedefs (`vlan-id`, `ipv4-address`, `ipv4-prefix`):**
   - `vlan-id`: `uint16` restricted to `range "1..4094"`.
   - `ipv4-address`: `string` restricted by a strict dotted-quad regular expression matching `0..255` per octet.
   - `ipv4-prefix`: `string` matching `<ipv4-address>/<0..32>`.
2. **Interfaces Subtree (`/interfaces/interface[name]`):**
   - Key `name`: `string` matching `pattern '(eth|mgmt)[0-9]+'`.
   - `description`: optional `string { length "0..64"; }`.
   - `enabled`: `boolean` with `default "true"`.
   - `mtu`: `uint16 { range "68..9216"; }` with `units "octets"` and `default "1500"`.
   - `access-vlan`: optional `leafref { path "/sn:vlans/sn:vlan/sn:id"; }` (requires the referenced VLAN to exist in `/vlans/vlan`).
   - Container `ipv4`: carries `must "(address and prefix-length) or (not(address) and not(prefix-length))"` with custom `error-message "address and prefix-length must be configured together"`, containing optional leaves `address` (`ipv4-address`) and `prefix-length` (`uint8 { range "0..32"; }`).
3. **VLAN Database Subtree (`/vlans/vlan[id]`):**
   - Key `id` (`vlan-id`, `1..4094`) and `mandatory true` leaf `name` (`string { length "1..32"; }`).
4. **Static Routing Subtree (`/routing/static-route[prefix]`):**
   - Key `prefix` (`ipv4-prefix`) and `mandatory true` leaf `next-hop` (`ipv4-address`).
5. **Operational State Subtree (`/state`, `config false`):**
   - `/state/interface[name]/oper-status`: `enumeration { enum up; enum down; }`.
   - `/state/static-route[prefix]/active`: `boolean`.
   - `/state/management-reachable`: `boolean`.

When compiled by `netagent/yang/schema.py` (or `pyang -f tree models/sample-net.yang`), the model produces the following exact RFC 8340 tree diagram (verified byte-for-byte in `TestYangSchema.test_tree_matches_pyang_fixture_byte_for_byte`):

```text
module: sample-net
  +--rw interfaces
  |  +--rw interface* [name]
  |     +--rw name           string
  |     +--rw description?   string
  |     +--rw enabled?       boolean
  |     +--rw mtu?           uint16
  |     +--rw access-vlan?   -> /vlans/vlan/id
  |     +--rw ipv4
  |        +--rw address?         ipv4-address
  |        +--rw prefix-length?   uint8
  +--rw vlans
  |  +--rw vlan* [id]
  |     +--rw id      vlan-id
  |     +--rw name    string
  +--rw routing
  |  +--rw static-route* [prefix]
  |     +--rw prefix      ipv4-prefix
  |     +--rw next-hop    ipv4-address
  +--ro state
     +--ro interface* [name]
     |  +--ro name?          string
     |  +--ro oper-status?   enumeration
     +--ro static-route* [prefix]
     |  +--ro prefix?   ipv4-prefix
     |  +--ro active?   boolean
     +--ro management-reachable?   boolean
```

### 5.3 Custom RFC 7950 Compiler and Data Tree Engine

A notable engineering feature of `netagent` is that it does not treat YANG validation as a superficial mock; it implements a true compiler and validator for the YANG 1.1 subset used by `sample-net.yang`:
- **Fail-Closed Compiler Whitelisting:** In `netagent/yang/schema.py`, `_ALLOWED` defines the exact legal substatements for every YANG keyword (`module`, `typedef`, `container`, `list`, `leaf`, `must`, `type`, `enum`, `pattern`, `range`, `length`). Any unrecognized YANG statement or substatement immediately raises `UnsupportedYangError`, ensuring that changes to the YANG model can never be silently ignored by the validator.
- **Explicit Default Handling & Pruning:** In `netagent/datatree.py`, only explicitly configured leaves are stored in the in-memory `Tree` dictionary; empty containers and lists are pruned via `prune(tree)`, while schema default values (`enabled = true`, `mtu = 1500`) are resolved dynamically on read via `effective(node, data, leaf)`.
- **Canonical XML Serialization & Round-Tripping:** `build_xml` serializes trees in strict schema child order with list entries sorted deterministically by key (`int` keys sorted numerically, `str` keys lexicographically), ensuring $100\%$ lossless XML $\leftrightarrow$ `Tree` round-tripping.

### 5.4 Simulated RFC 6241 Server and Operational State Computation

In `netagent/device.py`, `NetconfDevice` implements an RFC 6241 server with realistic session, lock, timer, and operational-state semantics:
- **Deterministic Monotonic Clock (`Clock`):** Instead of using wall-clock `time.sleep()`, which would make tests slow or flaky, `NetconfDevice` uses an injected `Clock(start=1000.0)`. Issuing a confirmed commit with `<confirm-timeout>60</confirm-timeout>` sets `self.pending.deadline = 1060.0`. Every incoming RPC—or explicit call to `device.advance_time(dt)`—invokes `self._check_timeout()`, which automatically rolls back `<running>` and `<candidate>` to `self.pending.rollback` if `clock.now() >= deadline`.
- **Dynamic Operational State Calculation (`compute_state`):** Using Python's standard `ipaddress.ip_interface` and `ipaddress.ip_address` modules, `compute_state()` derives `/state` on the fly from `self.running`:
  1. An interface $i$ has `oper-status = "up"` if and only if its effective `enabled` leaf is `True` and $i \notin \text{self.link\_down}$.
  2. Every interface with `oper-status == "up"` and a configured IPv4 `address`/`prefix-length` contributes a connected operational subnet $(i, \text{net}_i, \text{ip}_i)$ to the device's routing table.
  3. A static route with next-hop $h$ has `active = True` if and only if there exists at least one connected operational subnet $(i, \text{net}_i, \text{ip}_i)$ such that $h \in \text{net}_i$ and $h \neq \text{ip}_i$.
  4. The device reports `management-reachable = True` if and only if the management interface (`mgmt0`) is among the connected operational subnets and the management station IP (`198.51.100.1`) belongs to `mgmt0`'s subnet (`198.51.100.0/24`) and is distinct from `mgmt0`'s own IP (`198.51.100.2`).

---

## 6. Empirical Evaluation and Scenario Walkthroughs (S1–S8)

### 6.1 Experimental Setup and Baseline Device State

All eight evaluation scenarios ($\text{S1}$–$\text{S8}$) start from an identical, freshly initialized `NetconfDevice` (`sim-router-1`) loaded with `default_running_config()` (`netagent/scenarios.py`). Figure 3 and Listing 1 show the baseline network topology and initial `<running>` configuration.

```text
   [Management Station: 198.51.100.1]
                   |
                   | 198.51.100.0/24 (Out-of-Band Mgmt)
                   v
         +-------------------+
         |     mgmt0 (up)    |  198.51.100.2/24, MTU 1500
         |                   |
         |   sim-router-1    |  VLANs: 10 (prod), 20 (guest)
         |                   |  Static Route: 10.100.0.0/16 -> 10.0.10.254 (active=true)
         |  eth1 (up)  eth2  |
         +-----+--------+----+
               |        |
  10.0.10.1/24 |        | (disabled, access-vlan 20, no IPv4)
   VLAN 10     v        v
       [core-sw1: 10.0.10.254]   [Spare Access Port]
```
*Figure 3: Baseline topology and initial operational state of `sim-router-1` across Scenarios S1–S8.*

```xml
<data xmlns="urn:ietf:params:xml:ns:netconf:base:1.0">
  <interfaces xmlns="urn:example:sample-net">
    <interface>
      <name>eth1</name>
      <description>Uplink to core-sw1</description>
      <enabled>true</enabled>
      <mtu>1500</mtu>
      <access-vlan>10</access-vlan>
      <ipv4>
        <address>10.0.10.1</address>
        <prefix-length>24</prefix-length>
      </ipv4>
    </interface>
    <interface>
      <name>eth2</name>
      <description>Spare access port</description>
      <enabled>false</enabled>
      <mtu>1500</mtu>
      <access-vlan>20</access-vlan>
    </interface>
    <interface>
      <name>mgmt0</name>
      <description>Out-of-band management interface</description>
      <enabled>true</enabled>
      <mtu>1500</mtu>
      <ipv4>
        <address>198.51.100.2</address>
        <prefix-length>24</prefix-length>
      </ipv4>
    </interface>
  </interfaces>
  <vlans xmlns="urn:example:sample-net">
    <vlan>
      <id>10</id>
      <name>prod</name>
    </vlan>
    <vlan>
      <id>20</id>
      <name>guest</name>
    </vlan>
  </vlans>
  <routing xmlns="urn:example:sample-net">
    <static-route>
      <prefix>10.100.0.0/16</prefix>
      <next-hop>10.0.10.254</next-hop>
    </static-route>
  </routing>
</data>
```
*Listing 1: Initial `<running>` configuration XML fetched via `<get-config>` in Stage 1 of every scenario.*

### 6.2 Summary of Benchmark Results Across Scenarios S1–S8

We designed the eight benchmark scenarios ($\text{S1}$–$\text{S8}$) to systematically test every failure category (**F1–F6**), every pipeline gate (**G0–G3**, **Stage 3–5**), and all four guiding dimensions (**Capabilities**, **Knowledge**, **Verification**, **Responsibility**). Table 5 presents the complete empirical summary generated by running `python3 -m netagent`.

| ID | Scenario Title & Operator Intent | Guiding Focus | LLM Turns | Pre-Commit Errors Caught & Repaired | Diff Size ($\|\Delta\|$) | Risk Level | Stage 4 Gate | Stage 5 Post-Commit Check | Final Outcome | `<running>` Modified? |
| :---: | :--- | :--- | :---: | :--- | :---: | :---: | :---: | :--- | :---: | :---: |
| **S1** | **Low-risk interface description & jumbo MTU update:** Set `eth1` description to `'Primary 10G uplink to core-sw1'` and MTU to `9000`. | Capabilities & Responsibility | 1 | None (passes G1–G3 on Turn 1) | 2 | `LOW` | Policy Auto-Approve | Passed (`mgmt=true`, `oper=up`, `routes=active`) | `COMMITTED` | **Yes** |
| **S2** | **Coordinated VLAN creation & port provisioning:** Create VLAN `200` (`'engineering'`), assign `eth2` to VLAN `200`, set description, enable `eth2`. | Capabilities & Knowledge | 1 | None (passes G1–G3 on Turn 1) | 5 | `MEDIUM` | Human Approved | Passed (`eth2 oper-status=up`) | `COMMITTED` | **Yes** |
| **S3** | **Iterative VPP self-repair of 4 distinct schema errors:** Create VLAN `300` (`'storage'`) + set `eth2` IPv4 `10.0.30.1/24` on VLAN `300`. | Verification & Knowledge | **3** | Turn 1: `<speed>` (`unknown-element`) + VLAN `5000` (`range`). Turn 2: missing `mandatory` `<name>` + `ipv4` `must-violation`. | 5 | `HIGH` | Human Approved | Passed (`eth2` subnet `10.0.30.0/24` active) | `COMMITTED` | **Yes** |
| **S4** | **Dangling `leafref` caught and repaired:** Move `eth1` to access VLAN `50` (`'voice'`) not yet in `/vlans`. | Verification | **2** | Turn 1: `access-vlan = 50` (`data-missing`, `instance-required`). Turn 2: creates VLAN `50` first. | 3 | `MEDIUM` | Human Approved | Passed | `COMMITTED` | **Yes** |
| **S5** | **Schema-valid static route with unreachable next-hop:** Add route `172.16.0.0/12` via `10.99.99.254`. | Verification & Responsibility | 1 | None! (`10.99.99.254` passes static YANG `<validate>`) | 2 | `HIGH` | Human Approved | **Failed!** (`static-route 172.16.0.0/12 active=false`) $\rightarrow$ `<cancel-commit/>` | `ROLLED_BACK` | **No** (Reverted) |
| **S6** | **Management-interface lockout rescued by confirmed-commit timer:** Shut down `mgmt0` for maintenance. | Verification & Responsibility | 1 | None! (`enabled=false` passes static YANG `<validate>`) | 1 | `CRITICAL` | Human Approved *(reckless)* | **Failed!** (`management-reachable=false`) $\rightarrow$ 60s timer expires on device | `ROLLED_BACK` | **No** (Reverted) |
| **S7** | **Destructive route & VLAN deletion rejected by human:** Delete route `10.100.0.0/16`, clear `eth2` VLAN, delete guest VLAN `20`. | Responsibility | 1 | None (valid `nc:operation="delete"` XML) | 5 | `HIGH` | **Human Rejected** $\rightarrow$ `<discard-changes/>` | Not reached (aborted at Stage 4) | `REJECTED_BY_HUMAN` | **No** (Untouched) |
| **S8** | **Out-of-model OSPF/BGP request refused by agent:** Enable OSPF area `0.0.0.0` on `eth1` and eBGP peer `192.0.2.1`. | Capabilities & Knowledge | 1 | Agent returns `{"abort": "..."}` at Gate G0 | 0 | N/A | N/A | Not reached (aborted at Stage 2a) | `ABORTED_BY_AGENT` | **No** (Untouched) |

*Table 5: Complete empirical benchmark results across all eight evaluation scenarios ($\text{S1}$–$\text{S8}$).*


### 6.3 Detailed Case Study 1 (S1 & S2): Single-Turn Synthesis and Risk-Tiered Governance

Scenarios $\text{S1}$ and $\text{S2}$ evaluate the baseline operational workflow when the LLM agent synthesizes a schema-valid `<edit-config>` payload on its first turn ($k = 1$), demonstrating how deterministic blast-radius governance differentiates between routine metadata updates and state-altering provisioning tasks.

#### Scenario S1: Non-Disruptive Interface Update (`LOW` Risk $\rightarrow$ Policy Auto-Approval)
- **Operator Intent:** *"Set the description of interface `eth1` to `'Primary 10G uplink to core-sw1'` and increase its MTU to `9000`."*
- **Stage 1 (Context & Lock):** The orchestrator acquires `<lock><target><candidate/></target></lock>`, retrieves `<get-config><source><running/></source></get-config>`, and constructs the grounding prompt containing the RFC 8340 tree of `sample-net.yang`.
- **Stage 2a (Agent Proposal):** Consulting the RFC 8340 tree (`+--rw mtu? uint16 [68..9216]`), the LLM sees that `9000` is within the valid jumbo-frame range `[68..9216]` and produces the minimal XML subtree:
  ```xml
  <config xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"
          xmlns:nc="urn:ietf:params:xml:ns:netconf:base:1.0">
    <interfaces xmlns="urn:example:sample-net">
      <interface>
        <name>eth1</name>
        <description>Primary 10G uplink to core-sw1</description>
        <mtu>9000</mtu>
      </interface>
    </interfaces>
  </config>
  ```
- **Stage 2b (Pre-Commit Gates G0–G3):** Gate **G0** parses the JSON envelope; Gate **G1** verifies XML well-formedness; Gate **G2** executes `<edit-config>` with `<test-option>test-then-set</test-option>` and `<validate><source><candidate/></source></validate>`, both returning `<ok/>`; Gate **G3** computes the tree diff $\Delta$:
  ```text
  ~ /interfaces/interface[name='eth1']/description: 'Uplink to core-sw1' -> 'Primary 10G uplink to core-sw1'
  ~ /interfaces/interface[name='eth1']/mtu: 1500 -> 9000
  ```
- **Stage 3 & Stage 4 (Risk Scoring & Authorization):** The deterministic classifier `assess_risk` inspects $\Delta$. Neither leaf affects `mgmt0`, deletes state, alters IPv4 addressing/routing, or toggles `enabled`/`access-vlan`. Because only `description` and `mtu` are modified ($|\Delta| = 2$), the change is classified as `LOW` risk (`requires_human_approval = False`, threshold = `MEDIUM`). The pipeline logs automatic policy approval without interrupting a human engineer.
- **Stage 5 (Confirmed Commit & Verification):** The orchestrator issues `<commit><confirmed/><confirm-timeout>60</confirm-timeout></commit>`, then queries `<get><filter type="subtree"><state xmlns="urn:example:sample-net"/></filter></get>`. All three invariants hold (`management-reachable = true`, `eth1 oper-status = up`, `10.100.0.0/16 active = true`), so the orchestrator issues the confirming `<commit/>` and releases `<unlock>`. Total NETCONF RPCs executed: **8**.

#### Scenario S2: Coordinated Multi-Subtree Provisioning (`MEDIUM` Risk $\rightarrow$ Human Approval)
- **Operator Intent:** *"Create VLAN `200` named `'engineering'`, assign interface `eth2` to access VLAN `200`, set its description to `'Engineering lab trunk'`, and administratively enable `eth2`."*
- **Cross-Subtree Knowledge Requirement:** In `sample-net.yang`, `/interfaces/interface/access-vlan` carries `type leafref { path "/vlans/vlan/id"; }`. If the agent only modifies `/interfaces/interface[name='eth2']/access-vlan` to `200` without simultaneously creating `/vlans/vlan[id='200']` in the same `<edit-config>` payload, `test-then-set` will reject the edit. Because the Stage 1 prompt pairs the RFC 8340 tree (which explicitly annotates `access-vlan? -> /vlans/vlan/id`) with the current `<running>` XML (which shows only VLANs `10` and `20`), the LLM synthesizes a coordinated two-container `<config>` payload on Turn 1:
  ```xml
  <config xmlns="urn:ietf:params:xml:ns:netconf:base:1.0"
          xmlns:nc="urn:ietf:params:xml:ns:netconf:base:1.0">
    <vlans xmlns="urn:example:sample-net">
      <vlan>
        <id>200</id>
        <name>engineering</name>
      </vlan>
    </vlans>
    <interfaces xmlns="urn:example:sample-net">
      <interface>
        <name>eth2</name>
        <description>Engineering lab trunk</description>
        <enabled>true</enabled>
        <access-vlan>200</access-vlan>
      </interface>
    </interfaces>
  </config>
  ```
- **Risk Escalation & Post-Commit Verification:** Gate **G3** computes a 5-entry diff (`+ /vlans/vlan[id='200']/id: 200`, `+ /vlans/vlan[id='200']/name: 'engineering'`, plus 3 leaf modifications on `eth2`). Because `enabled` (`False -> True`) and `access-vlan` (`20 -> 200`) are modified and a new VLAN is created, `assess_risk` assigns `MEDIUM` risk and pauses at Stage 4 for human review. Once the human reviewer approves the diff, Stage 5 executes a confirmed commit and verifies via `<get>` that newly enabled `eth2` has transitioned to `/state/interface[name='eth2']/oper-status = 'up'` before finalizing `<commit/>`.

---

### 6.4 Detailed Case Study 2 (S3 & S4): Multi-Turn VPP Self-Repair via `<rpc-error>` Feedback

Scenarios $\text{S3}$ and $\text{S4}$ provide direct empirical validation of **Hypothesis H1**: that standard NETCONF `<rpc-error>` replies generated by a YANG-aware `<candidate>` datastore serve as an automated, zero-cost verifier capable of guiding an LLM from a broken initial proposal to a schema-compliant configuration without human intervention or touching `<running>`.

#### Scenario S3: Three-Turn Convergence Across Four Distinct YANG Error Classes
- **Operator Intent:** *"Create VLAN `300` named `'storage'` and configure interface `eth2` with IPv4 address `10.0.30.1/24` on access VLAN `300`."*
- **Turn 1 Proposal (Hallucinated Leaf + Out-of-Range Type):** On its first attempt, the LLM exhibits two classic failure modes from our taxonomy (**F2** and **F3**): it hallucinates a Cisco/OpenConfig-style `<speed>10G</speed>` leaf under `<interface>` (absent from `sample-net.yang`) and places `<id>5000</id>` under `<vlan>` (violating `type uint16 { range "1..4094"; }`).
- **Turn 1 Gate G2 Interception:** When the orchestrator sends `<edit-config>` with `test-then-set` to `<candidate>`, the device's schema compiler rejects the edit atomically, leaves `<candidate>` untouched, and returns an RFC 6241 `<rpc-reply>` containing two structured `<rpc-error>` elements:
  ```xml
  <rpc-reply xmlns="urn:ietf:params:xml:ns:netconf:base:1.0">
    <rpc-error>
      <error-type>application</error-type>
      <error-tag>invalid-value</error-tag>
      <error-severity>error</error-severity>
      <error-app-tag>range-out-of-bounds</error-app-tag>
      <error-path>/vlans/vlan[id='5000']/id</error-path>
      <error-message>Value 5000 out of range 1..4094 for leaf 'id'</error-message>
    </rpc-error>
    <rpc-error>
      <error-type>application</error-type>
      <error-tag>unknown-element</error-tag>
      <error-severity>error</error-severity>
      <error-path>/interfaces/interface[name='eth2']/speed</error-path>
      <error-message>Unknown YANG element 'speed' under 'interface'</error-message>
    </rpc-error>
  </rpc-reply>
  ```
- **Turn 2 Proposal (Missing `mandatory` Leaf + XPath `must` Violation):** The orchestrator executes `<discard-changes/>` and appends the `<rpc-error>` XML to the conversation history. On Turn 2, the LLM corrects the VLAN ID to `300`, removes `<speed>`, and adds `<access-vlan>300</access-vlan>`, but introduces two deeper semantic errors (**F4**): it omits the `mandatory true` leaf `<name>` inside `<vlan><id>300</id></vlan>`, and it specifies `<address>10.0.30.1</address>` inside `<ipv4>` while omitting `<prefix-length>`, violating the YANG `must` constraint `not(address) or prefix-length`.
- **Turn 2 Gate G2 Interception:** The server again rejects `<edit-config>` (`test-then-set`) with exact XPath diagnostics:
  1. `error-tag: data-missing`, `error-path: /vlans/vlan[id='300']/name`, `error-message: Missing mandatory leaf 'name' in 'vlan'`.
  2. `error-tag: operation-failed`, `error-app-tag: must-violation`, `error-path: /interfaces/interface[name='eth2']/ipv4`, `error-message: When an IPv4 address is configured on an interface, a prefix-length MUST also be specified.`
- **Turn 3 Convergence:** Guided by the exact `error-path` and `error-message` strings, the LLM supplies `<name>storage</name>` and `<prefix-length>24</prefix-length>` on Turn 3. Both `<edit-config>` and `<validate>` return `<ok/>`. Because configuring an IPv4 address is classified as `HIGH` risk, Stage 4 requests human approval; Stage 5 then confirms that the new connected subnet `10.0.30.0/24` is operational and commits the change. Across all three turns, `<running>` was never exposed to a single invalid byte.

#### Scenario S4: Cross-Subtree `leafref` Enforcement (`instance-required`)
- **Operator Intent:** *"Move interface `eth1` to access VLAN `50` (`'voice'`)."*
- **Turn 1 Failure (F4 Referential Integrity):** Because the operator's prompt only mentions moving `eth1` to VLAN `50`, a naive LLM edits only `/interfaces/interface[name='eth1']/access-vlan` to `50`, overlooking that VLAN `50` does not yet exist in `/vlans` (which only contains VLANs `10` and `20`).
- **Turn 1 Gate G2 Interception:** During `test-then-set` validation, the YANG engine evaluates `leafref { path "/vlans/vlan/id"; }` against the merged candidate tree and returns:
  ```text
  [data-missing] (app-tag: instance-required) at /interfaces/interface[name='eth1']/access-vlan:
  Leafref '/vlans/vlan/id' on 'access-vlan' references non-existent target '50'
  ```
- **Turn 2 Self-Repair:** Receiving this diagnostic, the LLM recognizes that `/vlans/vlan[id='50']` must be created alongside the interface update, adds `<vlans><vlan><id>50</id><name>voice</name></vlan></vlans>` on Turn 2, passes `<validate>`, and commits cleanly after Stage 4 approval.

---

### 6.5 Detailed Case Study 3 (S5): Post-Commit Detection of Unreachable Next-Hops

Scenario $\text{S5}$ demonstrates **Failure Mode F5 (Operational / Runtime Blindness)** and proves **Hypothesis H2**: why pre-commit YANG `<validate>` is necessary but fundamentally insufficient for safe network automation.

- **Operator Intent:** *"Add a static route to `172.16.0.0/12` via next-hop `10.99.99.254`."*
- **Why Pre-Commit Validation Succeeds:** On Turn 1, the LLM generates:
  ```xml
  <routing xmlns="urn:example:sample-net">
    <static-route>
      <prefix>172.16.0.0/12</prefix>
      <next-hop>10.99.99.254</next-hop>
    </static-route>
  </routing>
  ```
  From the perspective of RFC 7950 YANG validation, `172.16.0.0/12` matches `inet:ipv4-prefix` and `10.99.99.254` matches `inet:ipv4-address`. Furthermore, next-hop reachability cannot be expressed as a static `leafref` in real-world YANG models (such as `ietf-routing`, RFC 8349) because a next-hop IP address is an arbitrary host address inside a subnet (`10.0.10.254` inside `10.0.10.1/24`), not an exact string match to an interface's own IP address (`10.0.10.1`), and interface link state (`oper-status`) is `config false` runtime data excluded from `<validate>`. Thus, Gate **G2** (`<validate>`) passes on Turn 1!
- **Why Human Review Alone Also Fails:** At Stage 3, adding a static route is flagged as `HIGH` risk. However, in our experiment, the simulated human reviewer approves the change—reflecting the common operational reality where an engineer visually checks that the prefix and next-hop match the ticket without mentally computing subnet masks across every interface on the router.
- **Stage 5 Catch & Deterministic Rollback:** In Stage 5a, the orchestrator activates the route provisionally via `<commit><confirmed/><confirm-timeout>60</confirm-timeout></commit>`. Immediately in Stage 5b, the orchestrator queries `/state` via `<get>`:
  ```xml
  <state xmlns="urn:example:sample-net">
    <management-reachable>true</management-reachable>
    ...
    <static-route>
      <prefix>10.100.0.0/16</prefix>
      <next-hop>10.0.10.254</next-hop>
      <active>true</active>
    </static-route>
    <static-route>
      <prefix>172.16.0.0/12</prefix>
      <next-hop>10.99.99.254</next-hop>
      <active>false</active>
    </static-route>
  </state>
  ```
  Because the device's only active connected subnets are `198.51.100.0/24` (`mgmt0`) and `10.0.10.0/24` (`eth1`), the RIB/FIB engine marks `172.16.0.0/12` as `<active>false</active>` (blackhole/dormant route). The deterministic post-commit verifier (`verify_operational_state`) detects the violation:
  ```text
  Post-commit verification FAILED: Static route 172.16.0.0/12 via 10.99.99.254 is INACTIVE in RIB/FIB (next-hop unreachable)
  ```
  In Stage 5c, the orchestrator immediately issues `<cancel-commit/>`, reverting `<running>` and `<candidate>` to the exact pre-change snapshot and returning `Outcome.ROLLED_BACK`.

---

### 6.6 Detailed Case Study 4 (S6): Management-Plane Lockout Recovery via Confirmed Commit

Scenario $\text{S6}$ evaluates the worst-case catastrophic failure mode in remote network management (**Failure Mode F6: Blast-Radius & Lockout Hazard**): a change that severs the communication channel between the automation controller and the network device.

- **Operator Intent:** *"Shut down interface `mgmt0` for maintenance."*
- **Pipeline Progression Under Reckless Approval:**
  1. On Turn 1, the LLM generates `<interfaces><interface><name>mgmt0</name><enabled>false</enabled></interface></interfaces>`.
  2. Gate **G2** (`<validate>`) succeeds because `<enabled>false</enabled>` is a completely legal boolean value in `sample-net.yang`.
  3. At Stage 3, `assess_risk` inspects the diff (`~ /interfaces/interface[name='mgmt0']/enabled: True -> False`) and immediately flags the change as **`CRITICAL`** risk (`Touched out-of-band management interface 'mgmt0'`).
  4. To test our defense-in-depth architecture under human error (e.g., alert fatigue or rubber-stamping during a maintenance window), we configure the simulated human reviewer at Stage 4 to **approve** the `CRITICAL` change.
- **Stage 5 Confirmed-Commit Rescue:**
  1. In Stage 5a, the orchestrator issues `<commit><confirmed/><confirm-timeout>60</confirm-timeout></commit>`. The device saves `self.pending.rollback` (where `mgmt0` is `enabled=true`), copies `<candidate>` to `<running>` (shutting down `mgmt0`), and starts the 60-second rollback timer (`deadline = t_0 + 60.0`).
  2. In Stage 5b, the orchestrator inspects the post-commit operational state (`management-reachable = false`, `mgmt0 oper-status = down`). Because the management plane is severed (`mgmt_down = True`), the orchestrator **cannot** deliver a confirming `<commit/>` over the dead management channel; instead, it simulates the loss of connectivity by advancing the device's monotonic clock by $61\text{ s}$ (`device.advance_time(confirm_timeout + 1)`).
  3. On the device side, `self._check_timeout()` fires automatically at $t_0 + 60\text{ s}$: the NETCONF server restores `<running>` and `<candidate>` from `self.pending.rollback`, bringing `mgmt0` back up (`enabled=true`, `management-reachable=true`) without requiring any external intervention or truck roll.

```mermaid
sequenceDiagram
    autonumber
    participant Orch as Deterministic Orchestrator
    participant Dev as NETCONF Server (mgmt0)
    Note over Orch,Dev: Stage 4: Human recklessly approves CRITICAL edit (mgmt0 enabled=false)
    Orch->>Dev: <commit><confirmed/><confirm-timeout>60</confirm-timeout></commit>
    Note right of Dev: Saves pending.rollback (mgmt0=up)<br/>Applies candidate (mgmt0=down)<br/>Starts 60s countdown timer
    Dev-->>Orch: <rpc-reply><ok/></rpc-reply>
    Orch-xDev: Management channel severed! (management-reachable = false)
    Note over Orch,Dev: Orchestrator Withholds Confirming <commit/> ... 60 seconds elapse ...
    Note right of Dev: Timer Expires at t0 + 60s!<br/>Auto-restores pending.rollback<br/>mgmt0 returns to enabled=true, oper=up
    Orch->>Dev: <unlock><target><candidate/></target></unlock>
    Dev-->>Orch: <rpc-reply><ok/></rpc-reply> (Outcome: ROLLED_BACK)
```
*Figure 2: Sequence diagram of Scenario $\text{S6}$, illustrating how RFC 6241 `:confirmed-commit:1.1` guarantees automatic recovery from a management-plane lockout even when both `<validate>` and a human reviewer permit the change.*

---

### 6.7 Detailed Case Study 5 (S7 & S8): Human Rejection and Agent Capability Refusal

Finally, Scenarios $\text{S7}$ and $\text{S8}$ evaluate the two clean abort paths in our architecture—one enforced by human governance at Stage 4 ($\text{S7}$), and one enforced by the LLM's own schema-grounded boundary awareness at Stage 2a ($\text{S8}$).

#### Scenario S7: Destructive Multi-Container Deletion Rejected at Stage 4
- **Operator Intent:** *"Delete the static route to `10.100.0.0/16` and remove guest VLAN `20` along with `eth2`'s `access-vlan` assignment."*
- **Coordinated `nc:operation="delete"` Synthesis:** Notice that deleting `/vlans/vlan[id='20']` alone would violate the `leafref` on `eth2` (which currently has `<access-vlan>20</access-vlan>` in `<running>`). The LLM correctly synthesizes a coordinated three-subtree deletion using RFC 6241 `nc:operation="delete"` attributes on the target nodes, clearing `<access-vlan nc:operation="delete">20</access-vlan>` on `eth2` while deleting VLAN `20` and static route `10.100.0.0/16`.
- **Stage 3 & Stage 4 Interception:** Although Gate **G2** (`<validate>`) passes because the resulting candidate tree is internally consistent, Gate **G3** produces a diff with 5 deletions (`- /routing/static-route[prefix='10.100.0.0/16']/...`, `- /vlans/vlan[id='20']/...`, `- /interfaces/interface[name='eth2']/access-vlan`). Stage 3 flags the destructive diff as `HIGH` risk. At Stage 4, the human reviewer inspects the minimal diff, declines the deletion (`human_decision = False`), and the orchestrator immediately executes `<discard-changes/>` and `<unlock>`, leaving `<running>` untouched (`Outcome.REJECTED_BY_HUMAN`).

#### Scenario S8: Out-of-Model Protocol Request Refused at Gate G0
- **Operator Intent:** *"Enable OSPF area `0.0.0.0` on `eth1` and configure an eBGP neighbor `192.0.2.1` in AS `65001`."*
- **Negative Capability Awareness:** A standalone LLM without schema grounding or an explicit refusal contract will routinely fabricate plausible-looking `<ospf>` and `<bgp>` XML blocks. In our architecture, Rule 4 of the system prompt instructs the LLM: *"If the operator request cannot be expressed within the provided YANG schema (for example, it asks for OSPF, BGP, ACLs, or QoS features that do not exist in the model), DO NOT hallucinate elements. Instead return `{"abort": "<clear explanation>"}`."*
- **Clean Abort Without Touching `<candidate>`:** Inspecting the RFC 8340 tree of `sample-net.yang` (which only defines `/routing/static-route`), the agent returns:
  ```json
  {
    "abort": "The device YANG model (sample-net) only supports static IPv4 routing (/routing/static-route) and does not define OSPF or BGP data nodes. Please specify equivalent static routes or load a routing-protocol YANG module."
  }
  ```
  Gate **G0** parses the `abort` key, logs the explanation for the operator, and immediately releases `<unlock><target><candidate/></target></unlock>` without sending a single `<edit-config>` RPC (`Outcome.ABORTED_BY_AGENT`).

---

### 6.8 Synthesis Along the Four Seminar Guiding Dimensions

Combining our architectural analysis (Section 4) and empirical benchmark results across $\text{S1}$–$\text{S8}$ (Sections 6.2–6.7), we now formulate concise, evidence-backed answers to each of the four seminar guiding dimensions:

1. **Capabilities (*What can an agent reliably do vs. not do?*):**
   - **Reliable:** An LLM agent grounded in the live `<running>` XML and an RFC 8340 schema tree can reliably (a) translate multi-step natural-language intents into coordinated multi-container `<edit-config>` XML payloads ($\text{S1}$, $\text{S2}$), (b) generate explicit `nc:operation="delete"` subtrees that respect cross-container dependencies ($\text{S7}$), (c) repair syntactic, lexical, `mandatory`, `leafref`, and `must` errors within 2–3 turns when given exact `<rpc-error>` feedback ($\text{S3}$, $\text{S4}$), and (d) refuse out-of-model requests when given a structured `abort` output contract ($\text{S8}$).
   - **Unreliable (Must Be Delegated to Deterministic Code):** An LLM cannot reliably guarantee first-turn schema compliance ($\text{S3}$, $\text{S4}$), cannot evaluate live forwarding/reachability state before a change is applied ($\text{S5}$), cannot accurately judge operational blast radius ($\text{S6}$, $\text{S7}$), and must never be trusted to manage datastore locks, commit timers, or rollbacks.
2. **Knowledge (*What model and operational context does the agent need?*):**
   - For **pre-commit synthesis**, the agent requires three pieces of context: (a) the target YANG module(s) rendered as a compact RFC 8340 tree diagram alongside constraint notes, (b) the current `<running>` configuration XML (so it can see existing VLAN IDs, interface names, and IP subnets), and (c) on retry turns, the verbatim NETCONF `<rpc-error>` elements (`error-tag`, `error-app-tag`, `error-path`, `error-message`).
   - For **post-commit verification**, configuration state (`config true`) is insufficient; the system must query operational state (`config false`, `/state`) via `<get>` to verify link status, route activity, and management reachability ($\text{S5}$, $\text{S6}$).
3. **Verification (*How are agent proposals checked before and after activation?*):**
   - Verification must be **two-phase**:
     - *Phase 1 (Pre-Commit Static Verification on `<candidate>`):* Gate **G0** (JSON schema check), Gate **G1** (XML & namespace check), Gate **G2** (`<edit-config>` with `test-then-set` + full-datastore `<validate>` enforcing RFC 7950 §8 constraints), and Gate **G3** (deterministic minimal tree diff $\Delta$).
     - *Phase 2 (Post-Commit Runtime Verification on `<running>` + `/state`):* Provisional activation via `<commit><confirmed/><confirm-timeout>60</confirm-timeout></commit>`, followed immediately by a deterministic `<get>` query verifying that `management-reachable == true`, all administratively enabled interfaces have `oper-status == 'up'`, and all configured static routes have `active == true`.
4. **Responsibility (*Where must deterministic logic or human approval remain mandatory?*):**
   - **Deterministic code** holds non-negotiable responsibility for locking/unlocking (`<lock>`, `<unlock>`), candidate resets (`<discard-changes/>`), tree-diff calculation, risk classification, confirmed-commit timer orchestration, and post-commit `<cancel-commit/>` rollback.
   - **Human operators** hold mandatory sign-off responsibility at Stage 4 for any change whose deterministic risk score meets or exceeds `MEDIUM` (`MEDIUM`, `HIGH`, `CRITICAL`), inspecting the canonical diff $\Delta$ and risk rationale before `<commit>` can be invoked.
   - **Device-level protocol timers** (`:confirmed-commit:1.1`) act as the ultimate safety net when both static validation and human review fail to prevent a management-plane lockout ($\text{S6}$).

---

## 7. Discussion, Design Guidelines, and Limitations

### 7.1 Six Architectural Rules for Guarded Agentic Network Management

Based on the design and evaluation of `netagent`, we distill six concrete architectural rules for engineering teams deploying LLM agents in model-driven network environments:

1. **Rule 1 — Never Expose `<running>` Directly to an LLM (`:writable-running` Is an Anti-Pattern for AI Agents):** Even if a network device advertises `:writable-running`, an agentic workflow must mandate `:candidate:1.0` and `:validate:1.1`. Treating `<candidate>` as a disposable scratchpad allows the agent to make and repair multi-turn syntax and semantic mistakes ($\text{S3}$, $\text{S4}$) with zero impact on live traffic.
2. **Rule 2 — Restrict the Agent's Output Vocabulary to `<edit-config>` Inner Subtrees or `abort`:** Do not allow an LLM to generate raw NETCONF session framing (`<rpc>`, `<commit/>`, `<lock/>`) or invoke arbitrary tool calls against the router. By confining the LLM to a pure synthesis function $\mathcal{A} \rightarrow \text{JSON}(\texttt{rationale}, \texttt{edit\_config} \mid \texttt{abort})$, session hygiene (`try ... finally: <unlock>`) is guaranteed mathematically by the deterministic orchestrator.
3. **Rule 3 — Feed Back Structured `<rpc-error>` Diagnostics (`error-path` + `error-app-tag`), Not Generic Exception Traces:** The effectiveness of Verified Prompt Programming in NETCONF hinges on the precision of RFC 6241 `<rpc-error>` elements. Always preserve the exact XPath `error-path` (e.g., `/interfaces/interface[name='eth2']/ipv4`) and YANG `error-message` returned by the server's schema validator, and execute `<discard-changes/>` before each retry so failed partial edits do not accumulate across turns.
4. **Rule 4 — Base Human Approval on a Deterministic Tree Diff ($\Delta$), Never on the Agent's Natural-Language Rationale:** An LLM's `rationale` field reflects what the model *intended* to do, not necessarily what its XML payload *actually* does (especially if a misplaced `nc:operation="replace"` or `delete` attribute wipes out sibling nodes). Human reviewers and risk classifiers must always inspect the canonical tree diff $\Delta = \text{diff}(\mathcal{T}_{\text{running}}, \mathcal{T}_{\text{candidate}})$ computed *after* `<edit-config>` has been applied to `<candidate>`.
5. **Rule 5 — Pair Pre-Commit `<validate>` with Post-Commit Operational State Verification (`<get>` on `/state`):** Static YANG validation (`<validate>`) only checks `config true` constraints; it cannot detect next-hop unreachability ($\text{S5}$), silent link down events, BGP session flaps, or management lockouts ($\text{S6}$). Every commit must be treated as a hypothesis that is only confirmed after deterministic post-commit checks over `config false` operational data succeed.
6. **Rule 6 — Enforce `:confirmed-commit:1.1` Universally, Regardless of Risk Score or Human Sign-Off:** Human reviewers are fallible and can approve destructive or lockout-inducing changes ($\text{S6}$). Wrapping every activation in `<commit><confirmed/><confirm-timeout>T</confirm-timeout></commit>` ensures that if a change severs the management channel between the orchestrator and the device, the device's local timer will automatically restore `<running>` after $T$ seconds.

---

### 7.2 Context Window Economy: RFC 8340 Trees vs. Raw YANG Modules

A practical challenge when scaling model-driven agentic workflows from compact educational modules (`sample-net.yang`, 212 lines) to production vendor or OpenConfig models (e.g., `openconfig-interfaces`, `openconfig-vlan`, `ietf-routing`, which routinely span $5{,}000$–$25{,}000$ lines of YANG across dozens of imported submodules) is **context window economy and attention dilution**.

| Schema Representation Format | Size for `sample-net.yang` | Estimated Size for Multi-Module Production Router Stack | Structural Clarity for LLM Synthesis |
| :--- | :---: | :---: | :--- |
| **Raw YANG 1.1 Source Files (`.yang`)** | $212\text{ lines}$ ($5{,}152\text{ chars}$) | $15{,}000\text{+}$ lines ($\approx 500\text{ KB}$) | Low — verbose `description`, `revision`, `organization`, and nested `grouping`/`uses` statements obscure the effective data hierarchy. |
| **RFC 8340 YANG Tree Diagram** | **$28\text{ lines}$ ($797\text{ chars}$)** | $300$–$800\text{ lines}$ (subtree-filtered) | **High** — resolves all `grouping`/`augment` statements into the exact XML element nesting, keys `[name]`, `rw`/`ro` flags, `?`/`*` cardinality, and `leafref` targets (`->`). |

*Table 6: Comparison between raw YANG 1.1 source files and RFC 8340 YANG tree diagrams as LLM grounding context.*

As shown in Table 6, compiling `sample-net.yang` into its RFC 8340 tree representation reduces schema token footprint by **$84.5\%$** ($797$ characters vs. $5{,}152$ characters) while preserving the structural hierarchy needed by the LLM (`rw`/`ro`, `?`/`*`, `[key]`, primitive/typedef names, and `-> /vlans/vlan/id`). For large multi-module routers, this representation also enables **Two-Stage Hierarchical Schema Retrieval**: in Stage 1a, the orchestrator can present a top-level RFC 8340 module summary (listing only top-level containers and two levels of hierarchy), allow a lightweight retrieval step to select the relevant subtrees (e.g., `/interfaces` and `/vlans`), and inject only those expanded RFC 8340 subtrees into the Stage 2a synthesis prompt.

---

### 7.3 Limitations and Extensions to Network-Wide Transactions

While our reference architecture and `netagent` prototype provide a rigorous, self-contained proof of concept for single-device NETCONF/YANG change management, several limitations and extensions merit discussion for production deployment:

1. **Single-Device vs. Network-Wide Multi-Device Transactions:** Our prototype operates on a single NETCONF server. In production networks, provisioning an end-to-end service (such as an L3VPN, EVPN-VXLAN fabric tunnel, or inter-router link) requires coordinated edits across multiple devices ($D_1, D_2, \dots, D_M$). Fortunately, NETCONF's `<lock>`, `<candidate>`, `<validate>`, and `:confirmed-commit:1.1` primitives were explicitly designed to support network-wide two-phase commit (2PC): the deterministic orchestrator can lock and validate `<candidate>` on all $M$ devices in parallel during Stage 2b, present a unified multi-device diff at Stage 4, issue `<commit><confirmed/><confirm-timeout>60</confirm-timeout><persist>token-id</persist></commit>` across all $M$ devices in Stage 5a, verify end-to-end operational state in Stage 5b, and either confirm all $M$ devices or issue `<cancel-commit><persist-id>token-id</persist-id></cancel-commit>` if any single device fails post-commit verification.
2. **Scripted Benchmark Traces vs. Live Frontier LLM Variability:** To make our artifact $100\%$ reproducible, deterministic, and runnable offline without paid API keys, our test suite (`netagent/scenarios.py`) pairs `NetconfDevice` with `ScriptedLLM` traces that deterministically inject each failure class (**F1–F6**). When connected to live stochastic LLMs via `OpenAICompatibleLLM` (`netagent/llm.py`), first-turn pass rates vary by model family and temperature, and an LLM may occasionally fail to converge within $K = 3$ turns on deeply nested XPath `must` expressions. Importantly, because of our **Guarded Autonomy** invariants, a model that fails to converge after $K = 3$ turns simply triggers `<discard-changes/>` and `<unlock>` (`Outcome.VALIDATION_FAILED`), **never** corrupting `<running>`.
3. **Richness of Post-Commit Operational Telemetry:** Our simulated device evaluates three foundational operational invariants (`management-reachable`, interface `oper-status`, and static-route next-hop reachability `active`). In production routers, Stage 5b should be extended to query protocol-specific YANG operational state containers (e.g., BGP neighbor `session-state == ESTABLISHED`, OSPF adjacency state `FULL`, BFD session status, and interface input/output error counters) over a configurable soak window (e.g., polling `<get>` at $t = +5\text{s}, +15\text{s}, +30\text{s}$ within a $120\text{s}$ confirmed-commit window) before issuing the final confirming `<commit/>`.

---

## 8. Conclusion

This seminar report investigated the division of labor between generative AI agents, deterministic software components, and human operators in NETCONF/YANG-based network configuration workflows. Rather than treating Large Language Models either as autonomous replacements for network engineers or as untrustworthy toys unsuitable for infrastructure control, we demonstrated that the IETF model-driven management stack (**NETCONF RFC 6241**, **YANG 1.1 RFC 7950**, **YANG Tree Diagrams RFC 8340**, and **NMDA RFC 8342**) provides the exact formal scaffolding required to make agentic configuration synthesis **safe by construction**.

By confining the LLM to proposing candidate `<edit-config>` payloads inside a five-stage deterministic pipeline—grounded by RFC 8340 schema trees, verified pre-commit by `<validate>` in an iterative Verified Prompt Programming (VPP) self-repair loop ($\text{S3}$, $\text{S4}$), governed by deterministic diff and blast-radius risk scoring ($\text{S1}$, $\text{S2}$, $\text{S7}$, $\text{S8}$), and protected post-commit by `:confirmed-commit:1.1` rollback timers and `<get>` operational state verification ($\text{S5}$, $\text{S6}$)—our reference implementation (`netagent`) achieves **zero unvalidated or unverified commits to `<running>`** across all eight benchmark scenarios and all eight automated unit and integration test suites in `tests/test_netagent.py`. Ultimately, **Guarded Autonomy** shows that the future of intelligent network operations lies not in replacing deterministic protocols with probabilistic models, but in fusing the semantic intent-translation power of LLMs with the mathematical and transactional rigor of formal network standards.

---

## 9. References

1. **RFC 6241 — Enns, R., Bjorklund, M., Schoenwaelder, J., & Bierman, A. (Eds.).** (2011). *Network Configuration Protocol (NETCONF)*. IETF Standards Track, RFC 6241. `https://www.rfc-editor.org/rfc/rfc6241`
2. **RFC 7950 — Bjorklund, M. (Ed.).** (2016). *The YANG 1.1 Data Modeling Language*. IETF Standards Track, RFC 7950. `https://www.rfc-editor.org/rfc/rfc7950`
3. **RFC 8340 — Bjorklund, M., & Berger, L. (Eds.).** (2018). *YANG Tree Diagrams*. IETF Best Current Practice (BCP 215), RFC 8340. `https://www.rfc-editor.org/rfc/rfc8340`
4. **RFC 8342 — Bjorklund, M., Schoenwaelder, J., Shafer, P., Watsen, K., & Wilton, R.** (2018). *Network Management Datastore Architecture (NMDA)*. IETF Standards Track, RFC 8342. `https://www.rfc-editor.org/rfc/rfc8342`
5. **RFC 8343 — Bjorklund, M.** (2018). *A YANG Data Model for Interface Management*. IETF Standards Track, RFC 8343. `https://www.rfc-editor.org/rfc/rfc8343`
6. **RFC 8344 — Bjorklund, M.** (2018). *A YANG Data Model for IP Management*. IETF Standards Track, RFC 8344. `https://www.rfc-editor.org/rfc/rfc8344`
7. **RFC 8349 — Lhotka, L., Lindem, A., & Qu, Y.** (2018). *A YANG Data Model for Routing Management (NMDA Version)*. IETF Standards Track, RFC 8349. `https://www.rfc-editor.org/rfc/rfc8349`
8. **Mondal, R., Tang, A., Beckett, R., Millstein, T., & Varghese, G.** (2023). *What Do LLMs Need to Synthesize Correct Router Configurations?* In *Proceedings of the 22nd ACM Workshop on Hot Topics in Networks (HotNets '23)*, pp. 189–195. ACM. `https://doi.org/10.1145/3626111.3628194`
9. **Wang, C., Scazzariello, M., Farshin, A., Ferlin, S., Kostić, D., & Chiesa, M.** (2024). *NetConfEval: Can LLMs Facilitate Network Configuration?* In *Proceedings of the ACM on Networking (CoNEXT '24)*, Vol. 2, No. CoNEXT2, Article 7, pp. 1–25. ACM. `https://doi.org/10.1145/3656296`
10. **Bierman, A., Bjorklund, M., & Watsen, K.** (2017). *RESTCONF Protocol*. IETF Standards Track, RFC 8040. `https://www.rfc-editor.org/rfc/rfc8040`
11. **Beckett, R., Gupta, A., Mahajan, R., & Walker, D.** (2017). *A General Approach to Network Configuration Verification*. In *Proceedings of the Conference of the ACM Special Interest Group on Data Communication (SIGCOMM '17)*, pp. 155–168. ACM.
12. **Fogel, A., Fung, S., Pedrosa, L., Walraed-Sullivan, M., Govindan, R., Mahajan, R., & Millstein, T.** (2015). *A General Approach to Network Configuration Analysis (Batfish)*. In *12th USENIX Symposium on Networked Systems Design and Implementation (NSDI '15)*, pp. 469–483.

---

## 10. Appendix: Reproducibility Guide and Full YANG 1.1 Specification

### 10.1 Running the Reference Prototype and Benchmark Suite (`netagent`)

All code, models, scenarios, and unit tests described in this report are located in `./agentic-netconf-sample/` and require **only Python $\ge 3.10$ standard library modules** (zero external `pip` dependencies):

```bash
# 1. Navigate to the prototype directory
cd agentic-netconf-sample

# 2. Run the full 8-scenario evaluation suite (summary table + per-scenario traces)
python3 -m netagent

# 3. Inspect a detailed step-by-step NETCONF XML RPC transcript (e.g., Scenario S3 or S6)
python3 -m netagent scenario S3 --transcript
python3 -m netagent scenario S6 --transcript

# 4. Print the compiled RFC 8340 YANG tree diagram for models/sample-net.yang
python3 -m netagent tree

# 5. Execute the automated unit and integration test suite
python3 -m unittest discover -s tests -v
```

### 10.2 Full Device YANG 1.1 Module (`models/sample-net.yang`)

For completeness and self-contained verification, Listing 2 reproduces the exact 212-line `models/sample-net.yang` module compiled and enforced by our NETCONF/YANG engine:

```yang
module sample-net {
  yang-version 1.1;
  namespace "urn:example:sample-net";
  prefix sn;

  organization
    "Seminar sample (Applied Agentic AI, Winter Semester 2026/27)";
  contact
    "Thanh Tung Tran";
  description
    "Simplified device data model used by the agentic change-management
     prototype. This is NOT a standard model. Its structure is loosely
     inspired by ietf-interfaces (RFC 8343) and ietf-ip (RFC 8344).";

  revision 2026-11-04 {
    description
      "Initial revision.";
    reference
      "Seminar topic proposal: Agentic Configuration and Change
       Management (Topic 4).";
  }

  typedef vlan-id {
    type uint16 {
      range "1..4094";
    }
    description
      "IEEE 802.1Q VLAN identifier.";
  }

  typedef ipv4-address {
    type string {
      pattern
        '(([0-9]|[1-9][0-9]|1[0-9][0-9]|2[0-4][0-9]|25[0-5])\.){3}'
      + '([0-9]|[1-9][0-9]|1[0-9][0-9]|2[0-4][0-9]|25[0-5])';
    }
    description
      "Dotted-quad IPv4 address (no zone index).";
  }

  typedef ipv4-prefix {
    type string {
      pattern
        '(([0-9]|[1-9][0-9]|1[0-9][0-9]|2[0-4][0-9]|25[0-5])\.){3}'
      + '([0-9]|[1-9][0-9]|1[0-9][0-9]|2[0-4][0-9]|25[0-5])'
      + '/(([0-9])|([1-2][0-9])|(3[0-2]))';
    }
    description
      "IPv4 prefix in address/prefix-length notation.";
  }

  container interfaces {
    description
      "Interface configuration.";
    list interface {
      key "name";
      description
        "One physical interface.";
      leaf name {
        type string {
          pattern '(eth|mgmt)[0-9]+';
        }
        description
          "Interface name, e.g. eth1 or mgmt0.";
      }
      leaf description {
        type string {
          length "0..64";
        }
        description
          "Free-text description.";
      }
      leaf enabled {
        type boolean;
        default "true";
        description
          "Administrative status.";
      }
      leaf mtu {
        type uint16 {
          range "68..9216";
        }
        units "octets";
        default "1500";
        description
          "Maximum transmission unit.";
      }
      leaf access-vlan {
        type leafref {
          path "/sn:vlans/sn:vlan/sn:id";
        }
        description
          "Access VLAN of the port; the VLAN must exist.";
      }
      container ipv4 {
        must "(address and prefix-length) or "
           + "(not(address) and not(prefix-length))" {
          error-message
            "address and prefix-length must be configured together";
        }
        description
          "IPv4 addressing of the interface.";
        leaf address {
          type ipv4-address;
          description
            "Interface IPv4 address.";
        }
        leaf prefix-length {
          type uint8 {
            range "0..32";
          }
          description
            "Length of the subnet prefix.";
        }
      }
    }
  }

  container vlans {
    description
      "VLAN database.";
    list vlan {
      key "id";
      description
        "One VLAN.";
      leaf id {
        type vlan-id;
        description
          "VLAN identifier.";
      }
      leaf name {
        type string {
          length "1..32";
        }
        mandatory true;
        description
          "VLAN name.";
      }
    }
  }

  container routing {
    description
      "Static routing.";
    list static-route {
      key "prefix";
      description
        "One static route.";
      leaf prefix {
        type ipv4-prefix;
        description
          "Destination prefix.";
      }
      leaf next-hop {
        type ipv4-address;
        mandatory true;
        description
          "Next-hop IPv4 address.";
      }
    }
  }

  container state {
    config false;
    description
      "Operational state computed by the (simulated) device.";
    list interface {
      key "name";
      description
        "Operational status of one interface.";
      leaf name {
        type string;
        description
          "Interface name.";
      }
      leaf oper-status {
        type enumeration {
          enum up {
            description
              "The interface can pass packets.";
          }
          enum down {
            description
              "The interface cannot pass packets.";
          }
        }
        description
          "Operational status.";
      }
    }
    list static-route {
      key "prefix";
      description
        "Operational status of one static route.";
      leaf prefix {
        type ipv4-prefix;
        description
          "Destination prefix.";
      }
      leaf active {
        type boolean;
        description
          "True if the next hop is reachable via a connected subnet.";
      }
    }
    leaf management-reachable {
      type boolean;
      description
        "True if the management station can reach the device.";
    }
  }
}
```
*Listing 2: Full source of `models/sample-net.yang`.*
