# Guarded Autonomy in Model-Driven Networks (Seminar Topic 4)

Repository for the seminar **"Applied Agentic AI: Network Management as a Case Study"** (Winter Semester 2026/27, University of Würzburg, Chair of Communication Networks, Topic 4).

## Repository Layout

```text
.
├── agentic-netconf-sample/     # Pure-Python NETCONF/YANG prototype, YANG model, 39 tests & 5,188-run logs
├── report/
│   ├── Final_Report_Topic4.tex # Final LaTeX manuscript (15-page Main Report + Appendices A–D)
│   ├── Final_Report_Topic4.pdf # Compiled final report PDF
│   ├── Final_Report_Topic4.md  # Markdown companion
│   └── milestones/             # Archived seminar checkpoints (Progress Report, Proposal, Outline)
├── presentation/
│   ├── Presentation_Topic4.tex # Official 4:3 Informatik III (i3) Beamer deck (20 main + 4 backup slides)
│   ├── Presentation_Topic4.pdf # Compiled presentation PDF
│   └── assets/                 # Official i3 PowerPoint template and extracted banner/logo assets
├── figures/                    # Six generated vector PDF charts shared by report and presentation
├── scripts/
│   └── generate_figures.py     # Deterministic matplotlib script regenerating figures/*.pdf from JSONL logs
└── docs/
    ├── Benchmark_Audit.md      # Technical audit notes
    └── templates/              # Original seminar topic templates (Vorlage_Thema)
```

## Quick Commands

### 1. Run Prototype & Automated Tests
See [`agentic-netconf-sample/README.md`](agentic-netconf-sample/README.md) for the full CLI reference, glossary, and test-case walkthroughs.

```bash
cd agentic-netconf-sample
python3 -m unittest discover -s tests -v   # 39 automated offline tests
python3 -m netagent                        # 34 scripted fault-injection scenarios (S1–S34)
```

### 2. Regenerate All Six Vector Figures
Requires `matplotlib` and `numpy`:

```bash
python3 scripts/generate_figures.py
```

### 3. Build the Final Report (`report/Final_Report_Topic4.pdf`)
Works from either `report/` or the repository root:

```bash
cd report
pdflatex -interaction=nonstopmode Final_Report_Topic4.tex
pdflatex -interaction=nonstopmode Final_Report_Topic4.tex
```

### 4. Build the Presentation (`presentation/Presentation_Topic4.pdf`)
Works from either `presentation/` or the repository root:

```bash
cd presentation
pdflatex -interaction=nonstopmode Presentation_Topic4.tex
pdflatex -interaction=nonstopmode Presentation_Topic4.tex
```
