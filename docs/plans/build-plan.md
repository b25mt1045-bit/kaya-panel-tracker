# Build plan: Kaya Grand Challenge Track 3, "Panel Tracker" specialist suite

## Context
We're entering Track 03 (Vertical Agents), Students division, team of 2-4. Round 1 closes **Sun 2026-12-06**, 6 days from now.
Source of what we build: `~/Kaya_Procurement_Project_Brief.docx`. Four specialists follow each data center electrical panel from design approval to invoice review:
1. Approval and Release
2. Supplier Commitment and Technical Compliance
3. Site Receiving
4. PO and Invoice Reconciliation

Demo case from the brief: 12 panels ordered, P-01..P-04 released. The supplier ships and invoices P-01..P-04, but the site signs for P-01..P-03 only. The PO lets the supplier bill a panel once the site receives it, so P-04 is flagged. AP sees the clause and the receipt, and the site receiver is asked to verify P-04.

Judging: accuracy on unseen inputs 40%, customer value 30%, trust (citations, confidence, no fabrication) 20%, build quality 10%.
Hard rules:
- Each agent is an MCP server that works standalone.
- Structured JSON in and out.
- A source on every answer.
- A confidence score, with human handoff when unsure.
- Nothing invented and no built-in answers.
- A README, plus models named with cost and latency per run.
- Shared data formats across the suite.
- Submission needs a working repo, a demo video (5 min max), an 8-10 slide deck, and team names and affiliations.

Decisions made with the user: **Python + FastMCP**, **Claude API** (Sonnet 5.5 for extraction and reasoning, Haiku 5.5 for cheap steps), **MCP-only demo** driven from Claude Desktop acting as "Amber", Students division.

## Core design principle
**The LLM reads documents; code makes decisions.**
- The LLM extracts typed fields from messy PDFs, and every field carries a citation: file, page, and a verbatim quote.
- Plain Python rules then do the matching, compliance checks and billing logic.

Why:
- **Accuracy:** the rules are deterministic and testable.
- **Trust:** every conclusion traces back to cited fields.
- **No built-in answers:** the rules are generic, so any project's documents work.
- **Anti-fabrication guard:** a citation verifier checks that every quoted string really appears on the cited page of the cited file. Any field that fails is dropped and becomes `needs_human`. It's never passed through.

## Repo layout (new standalone git repo in `~/Desktop/kayaaa_bhot_zor_se`)
This folder currently sits inside the home-folder git repo, so we `git init` here first to get a separate project repo.
```
kayaaa_bhot_zor_se/
  README.md                  setup, run, models, cost/latency table, data provenance
  pyproject.toml             uv-managed; one-command install: `uv sync`
  .env.example               ANTHROPIC_API_KEY=
  docs/plans/build-plan.md   copy of this plan (per user's plans-in-repo habit)
  docs/schema.md             shared schema reference
  panel_tracker/
    schema.py                Pydantic models shared by all agents (the "shared data format")
    citations.py             Citation model + verifier (quote must exist on cited page)
    docs.py                  PDF/text/CSV loading: pdfplumber text per page, tables; image/scans -> Claude vision
    llm.py                   Claude client wrapper: structured extraction via tool-use JSON schema,
                             token + latency + cost accounting per call, retries, model config
    ids.py                   panel ID normalisation (P-04, P04, "Panel 4", "PNL-004", tag+serial)
    confidence.py            confidence scoring + human-handoff thresholds
    runlog.py                per-run JSON log: tool calls, models, tokens, cost, ms
    agents/
      approval/      extract.py  rules.py  server.py
      commitment/    extract.py  rules.py  server.py
      receiving/     extract.py  rules.py  server.py
      invoice/       extract.py  rules.py  server.py
    pipeline.py      chain runner (CLI) calling the four in order - used for eval + demo backup
  data/
    generator/       script that generates synthetic projects (documents + ground-truth labels)
    projects/alpha/  hand-crafted demo project (the brief's 12-panel story)
    projects/eval_*/ generated projects (dev + held-out)
  eval/
    run_eval.py      runs suite on every project, scores vs labels, writes eval/report.md
  tests/             pytest: rules, ID normaliser, citation verifier, schema round-trip
  claude_desktop_config.example.json   wires all 4 MCP servers into Claude Desktop
```

## Shared schema (`panel_tracker/schema.py`)
Every agent's output feeds the next agent's input. These are the shared types:
- `Citation {doc_id, file, page, locator (row/line/cell), quote}`
- `Field[T] {value, citation, extraction_confidence}`
- `PanelRef {panel_id (normalised), raw_ids[], po_line}`
- `Finding {panel_id, check, status, reason, citations[], confidence, needs_human, human_role (buyer|engineer|site_receiver|accounts_payable), suggested_action}`
- `AgentResult {agent, version, project_id, inputs_digest, findings[], panels: {panel_id: PanelState}, unresolved[], run_stats {model_calls, tokens_in/out, cost_usd, latency_ms}}`
- `PanelState` accumulates across agents: `approval`, `release`, `commitment`, `compliance`, `shipment`, `receipt`, `billing`. Each sub-object holds its status plus citations, so agent N+1 can take agent N's `AgentResult` as `upstream` input.

Fixed status enums, for example:
- Release: `RELEASABLE | ON_HOLD | NOT_SUBMITTED | UNCERTAIN`
- Billing: `OK | BILLED_BEFORE_ALLOWED | DUPLICATE | PRICE_MISMATCH | QTY_MISMATCH | MISSING_EVIDENCE | UNCERTAIN`

## The four specialists (each its own FastMCP server, runnable alone)
Common tool contract for each server:
- `analyze(project_dir | documents[], upstream: AgentResult | None) -> AgentResult`
- a narrow `panel_status(panel_id)`
- `explain(finding_id)`, which returns the cited evidence

Every server works without upstream input by extracting what it needs itself. With upstream input, it reuses and cross-checks the earlier extraction.

### 1. Approval and Release
- **Inputs:** PO and equipment schedule (the panel list), submittal register (CSV/XLSX), approval transmittals/stamps (PDF), and the contract release clause.
- **Extracts:**
  - which submittal covers which panels
  - review action per revision: A Approved, B Approved as Noted, C Revise and Resubmit, D Rejected, plus No Exception Taken and similar wording
  - reviewer and date
  - open comments
  - the required approvals, from the release clause (e.g. "shop drawings approved by the Engineer of Record and the Owner")
- **Rules:**
  - Releasable only if every required approval exists, on the latest revision, with action A or B.
  - B carries the notes forward to agent 2.
  - A superseded revision never counts.
  - For each held panel, the agent names exactly which approval is missing or failing, with a citation.
- **Uncertain when:** stamps conflict, a scan is illegible, a panel isn't mapped to any submittal, or the dates are out of order.

### 2. Supplier Commitment and Technical Compliance
- **Inputs:** supplier order acknowledgement / commitment letter, approved product data/shop drawings, the spec section (26 24 13 Switchboards / 26 24 16 Panelboards, written by us), and agent 1's approved-as-noted notes.
- **Extracts:**
  - The commitment: panels the supplier agreed to build, promised ship dates, and conditions/exclusions.
  - Per-panel technical attributes, on the requirement side and the proposal side:
    - system voltage (480Y/277V 3Ph 4W)
    - main bus ampacity
    - main device type and rating
    - AIC/SCCR kA
    - NEMA enclosure type
    - bus material
    - mounting
    - feeder breaker count/frame
    - UL listing (67/891)
    - seismic rating
- **Rules:**
  - Typed comparators: numeric `>=`/`==` with units normalised, enum equality, and "or equal" sent to human review.
  - Each attribute gets `COMPLIES | DEVIATES | MISSING`, citing both documents.
  - Commitment checks:
    - promised ship date vs required-on-site date
    - committed vs released panels (catches manufacturing a panel that wasn't released)
    - conditions that put the date at risk

### 3. Site Receiving
- **Inputs:** ASN, packing list and bill of lading from the supplier, plus signed site delivery receipts (PDF scans or phone photos, read with Claude vision).
- **Extracts:** panel IDs, serial numbers, quantities, whether a signature is present, signer role, date, and exception notes ("1 crate damaged", "P-04 not on truck").
- **Rules:**
  - Match on normalised ID, then serial number, then PO line.
  - Each panel gets `RECEIVED | SHIPPED_NOT_RECEIVED | RECEIVED_WITH_EXCEPTION | RECEIVED_NOT_SHIPPED | UNCERTAIN`.
  - An unsigned receipt never counts as received.
  - A fuzzy match is never auto-accepted; it goes to the site receiver with the exact check to make (serial number, nameplate photo).

### 4. PO and Invoice Reconciliation
- **Inputs:** invoices, the PO (lines, prices, quantities, billing and payment terms), and upstream results from agents 1 and 3, or raw receipts.
- **Extracts:** invoice lines (reference, quantity, unit price, amount, tax/freight) and the billing clause, turned into a structured condition (`on_receipt | on_shipment | on_release | milestone_pct`). Extracting the clause is an LLM step with a citation; evaluating it is code.
- **Rules:**
  - Three-way match: PO, receipt, invoice.
  - Flags:
    - billed before allowed
    - duplicates, including across invoices and near-duplicates by amount and date
    - price or quantity mismatch
    - missing evidence
    - over-billing vs the PO total
- **Output per line:** `APPROVE | HOLD | REJECT`, plus a route to AP or the site receiver, with the clause and receipt it relied on. P-04 gives HOLD → site receiver, citing the "bill on receipt" clause and the absent signed receipt.

## Confidence and human handoff (`confidence.py`)
- Confidence combines extraction confidence (model plus verifier pass/fail), match quality (exact, serial, or fuzzy) and rule certainty.
- Thresholds: ≥ 0.85 is a final answer. 0.6-0.85 returns the answer with `needs_human=true`. Below 0.6 returns `UNCERTAIN`, routed to a named role with the specific question to ask.
- Thresholds are calibrated on dev projects. Accuracy per confidence bucket goes in the eval report.

## LLM use (`llm.py`)
- Structured extraction through Claude tool-use with a JSON schema. Every field must include `page` and `quote`, and the verifier checks them.
- Models:
  - `claude-sonnet-5-5` for extraction and vision on scanned receipts
  - `claude-haiku-5-5` for document-type classification
  - IDs set in a single config file
- Prompt caching for the PO and spec, which several agents reread.
- Every call logs tokens, latency and cost (from per-token prices in config). The README cost/latency table comes from real eval runs, not guesses.
- At build time, check current model IDs, pricing, and tool-use and caching syntax with the claude-api skill.

## Data (synthetic, documented)
- **`data/projects/alpha`:** hand-made demo matching the brief.
  - 12 panels, P-01..P-12, on "PO 4500-ALPHA-ELEC".
  - Spec, submittal log and transmittals, supplier acknowledgement, ASN, signed receipts for P-01..P-03, and invoices for P-01..P-04.
  - Planted traps:
    - one Approved-as-Noted note carried to agent 2
    - one deviation (22 kA proposed vs 35 kA specified)
    - P-04 billed without a receipt
  - PDFs via reportlab. Receipts are also rendered as "scanned" images, so the vision path is used.
- **`data/generator`:** seeded generator of varied projects. Ground truth (`labels.json`) comes from the generator, never from the agents. Variations:
  - ID formats, layouts and wording
  - revisions/supersessions, rejections, and missing signatures
  - partial shipments, damage on arrival, duplicate lines, and price drift
  - milestone billing clauses, and a panel shipped that wasn't released
- **Splits:** `eval_dev_*` for tuning; `eval_holdout_*` with a different seed and template set, scored only at the end. This is the honest proof of "works on unseen inputs."
- **Provenance in the README:**
  - Spec values come from cited public references (NEMA enclosure types, UL 67/891 scopes, CSI MasterFormat numbering).
  - All companies are clearly fictional ("Northwind Electrical Mfg."), so nothing could be mistaken for an invented real vendor.
  - No confidential data.

## Evaluation (`eval/run_eval.py`)
- Per agent:
  - status accuracy per panel
  - flag precision and recall
  - citation validity rate
  - abstention rate, and accuracy when not abstaining
  - calibration table
- Suite: end-to-end correctness of each panel's final billing decision.
- Output: `eval/report.md`, used in the README and the deck.
- Targets: 100% valid citations (enforced), at least 90% flag F1 on holdout, and zero confident-wrong billing decisions.

## Demo (MCP only, Claude Desktop as "Amber")
- `claude_desktop_config.example.json` registers all four servers.
- **Video script (≤ 5 min):**
  - Problem (30s).
  - Then the prompt: "Status of all panels on PO 4500-ALPHA-ELEC — anything AP shouldn't pay?"
  - Amber chains Approval → Commitment → Receiving → Invoice.
  - Show the JSON with citations.
  - "Explain P-04": the clause, the missing receipt, and the route to the site receiver.
  - Run on an unseen holdout project, to show there are no built-in answers.
  - Finish on the eval numbers and the cost/latency table.
- Backup: `uv run python -m panel_tracker.pipeline data/projects/alpha`, which runs the same chain in the terminal.

## Timeline (team of 2-4; parallel lanes after day 1)
| Day | Lane A (core) | Lane B (agents) | Lane C (data / eval / deliverables) |
|---|---|---|---|
| Sun 11-30 | git init, pyproject, schema, citations + verifier, llm.py | FastMCP scaffolds for 4 servers | spec text + Project Alpha content |
| Mon 12-01 | docs.py (pages, tables, vision), ids.py, runlog | Agent 1 Approval + tests | render Alpha PDFs/scans + labels |
| Tue 12-02 | confidence.py, pipeline.py | Agent 3 Receiving + Agent 4 Invoice | generator v1, dev projects |
| Wed 12-03 | Claude Desktop wiring, error handling | Agent 2 Commitment/Compliance | eval harness, first scores |
| Thu 12-04 | fix eval failures, tune thresholds | harden extraction prompts | holdout set, README draft |
| Fri 12-05 | **feature freeze**, holdout eval, cost/latency table | bug fixes only | record video, build deck |
| Sat 12-06 | clean-clone install test, final README, Devpost submit | — | buffer |

If time runs short, priority order: Agents 4 and 3 first (they carry the P-04 story), then Agent 1, then Agent 2's compliance depth.

## Deliverables checklist
- [ ] Public GitHub repo with README: setup in ≤ 3 commands, models, cost/latency, data provenance, eval results
- [ ] 4 MCP servers + Claude Desktop config example
- [ ] Demo video ≤ 5 min
- [ ] 8-10 slide deck: problem, user, suite diagram, P-04 story, trust design, holdout eval, cost/latency, roadmap (more agents, private deployment, Round 2)
- [ ] Devpost form: Track 03, Students, team names + affiliations

## Verification
- `uv sync && uv run pytest`: rules, ID normaliser, citation verifier, schema round-trips.
- `uv run python -m panel_tracker.pipeline data/projects/alpha` should show:
  - P-01..P-03: billing OK
  - P-04: HOLD, `BILLED_BEFORE_ALLOWED`, routed to the site receiver with the clause and receipt cited
  - P-05..P-12: not released, each with the missing approval named
  - one `DEVIATES` on the AIC rating
- `uv run python eval/run_eval.py --split holdout`: the report meets the citation, F1 and calibration targets.
- Each server starts with `uv run panel-tracker-<agent>`. Check it with MCP Inspector (`npx @modelcontextprotocol/inspector`): tools are listed and `analyze` returns valid `AgentResult` JSON.
- Claude Desktop end-to-end run of the demo prompt.
- Fresh-clone install in a clean environment, following only the README.
