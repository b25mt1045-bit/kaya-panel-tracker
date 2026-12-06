# Panel Tracker: specialist agents for data center equipment orders

**Kaya AI Grand Challenge, Track 03: Vertical Agents (Amber sub-agents)**

On a data center job, electrical panels sit on the critical path, and the facts about each one are scattered across four places: the submittal log, the supplier's acknowledgement, the site delivery receipts and the invoices. Panel Tracker is a suite of four specialists that Amber can call. Together they follow every panel from design approval to invoice review, and turn the result into a to-do list: who must do what, by when, and how much money is on hold. Every answer cites the file, page and exact quote it came from.

![The Panel Tracker dashboard inside Claude: USD 26,500 of invoices on hold, 4 releases overdue, and a ranked to-do list that names who must act and by when](docs/img/what_to_do_today.png)
<sub>The interactive dashboard Panel Tracker draws inside Claude Desktop for the demo project *alpha* (synthetic documents). Every number on it is backed by a quote from a document.</sub>

| Specialist | Answers | Output per panel |
|---|---|---|
| **1. Approval & Release** | Can the buyer release it for manufacture? Which approval is missing? By when must it be released to arrive on time? | `RELEASABLE` · `ON_HOLD` · `NOT_SUBMITTED`, the missing approvals, release-by date, days of slack |
| **2. Supplier Commitment & Compliance** | What did the supplier promise and when? Does that meet the need date? Does the proposal meet the spec? | `ON_TRACK` · `AT_RISK` · `COMMITTED_NOT_RELEASED` · `NOT_COMMITTED`; per attribute `COMPLIES` · `DEVIATES` · `MISSING` |
| **3. Site Receiving** | Which shipped panels (and split-shipment sections) were signed for at site? Photos and scans included. | `RECEIVED` · `RECEIVED_WITH_EXCEPTION` · `PARTIALLY_RECEIVED` · `SHIPPED_NOT_RECEIVED` · `NOT_SHIPPED` |
| **4. PO & Invoice Reconciliation** | Is each invoice line allowed by the PO (as amended), its billing clause and the receipts? | `APPROVE` · `HOLD` · `REJECT` with `BILLED_BEFORE_ALLOWED`, `DUPLICATE`, `PRICE_MISMATCH`, `QTY_MISMATCH`, `OVER_PO_TOTAL` |
| **Action list** | What should the team do today? | Ranked actions: overdue releases, then money on hold, then upcoming deadlines |

**Site readiness:** when the project includes a site schedule that maps panels to rooms, specialist 2 also flags any unshipped panel that would arrive before its electrical room is ready (`EARLY` · `READY` · `UNKNOWN`), with the days in storage and a request to hold the shipment; without a schedule it stays silent.

Each specialist works on its own (Amber can call just the one a step needs), and each one's output can be passed to the next as `upstream`.

---

## Quick start

### One click, in Claude Desktop (no terminal)

On a **Mac**:

0. Install [uv](https://docs.astral.sh/uv/) once, which sets up Python for Panel Tracker: in Terminal, run `curl -LsSf https://astral.sh/uv/install.sh | sh`, then fully quit Claude Desktop (Cmd+Q) and reopen it.
1. Download `panel-tracker.mcpb` from the [latest release](https://github.com/b25mt1045-bit/kaya-panel-tracker/releases/latest) (or build it: `uv run python packaging/build_mcpb.py`, which writes `dist/panel-tracker.mcpb`).
2. Double-click it (or **Settings → Extensions → Advanced settings → Install Extension…**). Claude Desktop asks for a free [Gemini API key](https://aistudio.google.com/apikey) and where to keep your projects (default `Documents/Panel Tracker`), then installs the rest itself (1–2 minutes the first time).
3. In a new chat, type **"Show me Panel Tracker"**. Open the demo project *alpha* (it opens instantly, even before your key is active), or click **＋ New project**, drop one purchase order's PDFs, spreadsheets and photos into the folder that opens, and press **Check again**. The installer comes with 15 sample projects (the demo *alpha*, 12 test projects and 2 hand-written real-style ones) and the answers already worked out for them, so they open instantly without using your key; your own projects are kept separately.

On **Windows**, follow [docs/install_windows.md](docs/install_windows.md) (install uv first; includes a from-source fallback and troubleshooting).

### From source

Requires [uv](https://docs.astral.sh/uv/) (`curl -LsSf https://astral.sh/uv/install.sh | sh`) and a free Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).

```bash
git clone https://github.com/b25mt1045-bit/kaya-panel-tracker.git && cd kaya-panel-tracker
```
```bash
uv sync && cp .env.example .env    # then paste your key after GEMINI_API_KEY= in .env
```
```bash
uv run python -m panel_tracker.pipeline data/projects/alpha --as-of 2026-12-30
```

The last command runs all four specialists on the demo project and prints the per-panel table and the action list:

```
Action list: 10 item(s), USD 26,500 on hold, most urgent first:
 1. (buyer) P-09 [overdue]: Obtain Engineer of Record approval and Owner approval for P-09 now; it is already late.
 ...
 5. (site_receiver) P-04 [today]: Did every section of P-04 (serials SN-007004) arrive on site? If so, sign for it. USD 26,500 is on hold until this is resolved.
 6. (buyer) P-10 [by 2026-12-31, 1d]: Chase the supplier for the P-10 shop drawing submittal; it must be released by 2026-12-31.
```

To run on your own documents, put the PDFs, CSV/XLSX logs and photos for one PO in a folder and pass that folder instead. `--as-of` sets "today" for deadline maths (default: today).

## Use it from Amber or Claude Desktop (MCP)

One combined server exposes everything:

```bash
uv run panel-tracker
```

| Tool | What it does |
|---|---|
| `dashboard(project_dir, as_of?)` | Interactive view inside Claude Desktop (MCP Apps): money on hold, ranked actions, every panel's stage chips; click anything for its cited evidence. Falls back to the Markdown action list elsewhere |
| `action_list(project_dir, as_of?)` | Ranked to-do list with owners, due dates, money on hold, and citations |
| `weekly_report(project_dir, as_of?)` | Short status report for the project manager or owner: where the panels stand and what needs action this week, each item with its verified quotes. Plain text, ready to paste; also the **Weekly report** button on the dashboard |
| `run_all(project_dir, as_of?)` | All four specialists in order; full per-panel state |
| `approval_release`, `supplier_commitment`, `site_receiving`, `invoice_reconciliation` | One specialist; each takes optional `upstream` (another specialist's result) and `as_of` |
| `panel_status(project_dir, panel_id)` | One panel, any ID spelling (`P-04`, `P04`, `Panel 4`) |
| `explain(project_dir, finding_id)` | The full evidence behind one finding |

Each specialist is also its own standalone server: `panel-tracker-approval`, `panel-tracker-commitment`, `panel-tracker-receiving` and `panel-tracker-invoice`, each with `analyze`, `panel_status` and `explain`.

Projects can be named instead of given as paths: `project_dir="alpha"` looks in `data/projects` (or `PANEL_TRACKER_PROJECTS_DIR`), `list_projects` shows what's there, and a project's `project.json` can set the date it is viewed as of. In chat: *"Show me the panel-tracker dashboard for alpha."*

For Claude Desktop, copy the `panel-tracker` entry from [`claude_desktop_config.example.json`](claude_desktop_config.example.json) into `~/Library/Application Support/Claude/claude_desktop_config.json`, set the absolute path and your key, and restart Desktop.

Every tool replies with readable Markdown (tables, status dots, quoted evidence) for the chat, plus the same result as structured JSON for other agents. Errors come back as a readable message with `{"error": "..."}`, never a stack trace.

## What an answer looks like

Every finding is structured JSON with sources, a confidence score, and a named person when one must decide (shortened):

```json
{
  "id": "invoice:INV-1001:P-04",
  "status": "BILLED_BEFORE_ALLOWED",
  "reason": "P-04: the PO allows billing only after a signed site receipt, and P-04 is shipped not received.",
  "citations": [
    {"file": "purchase_order.pdf", "page": 2, "quote": "Supplier may invoice each panel only upon signed receipt of that panel at site.", "verified": true},
    {"file": "advance_shipping_notice.pdf", "page": 1, "quote": "P-04 | SN-007004 | 2026-12-05", "verified": true}
  ],
  "confidence": 0.95,
  "needs_human": true,
  "human_role": "site_receiver",
  "question_for_human": "Please verify whether P-04 has been delivered before this charge is approved.",
  "suggested_action": "HOLD this line"
}
```

All four specialists share one schema ([`panel_tracker/schema.py`](panel_tracker/schema.py)): `AgentResult` → `panels` (per-panel state for each stage) and `findings` (each with `citations`, `confidence`, `needs_human`, `human_role`), plus `unresolved` (what the agent declined to guess) and `run_stats` (models, calls, tokens, cost, time).


In the dashboard the same finding opens with its quotes. **View source** shows the cited page of the real PDF, with the quote highlighted, without leaving the chat:

![Why P-04's invoice is on hold: billed before allowed, confidence 0.95, the site receiver is asked to confirm delivery, and page 2 of the purchase order opens with the billing clause highlighted](docs/img/evidence_view_source.png)

### More screens

| | |
|---|---|
| ![Portfolio overview: USD 198,350 on hold across three purchase orders, 5 releases overdue, each PO's most urgent action](docs/img/portfolio.png) | ![What changed after a refresh: a new signed delivery receipt moves P-04 from shipped-not-received to received, billing from hold to approve, and money on hold from USD 26,500 to 0](docs/img/what_changed.png) |
| **Every PO at once.** Money on hold, overdue releases and each project's most urgent action, sorted worst first, with a filter for each role. | **New paperwork, one refresh.** Drop a signed receipt into the folder and press Refresh: the dashboard says exactly what moved and frees the USD 26,500. |
| ![One panel's journey: release, supplier, spec, site receipt and billing, each with its status and the fact behind it](docs/img/panel_timeline.png) | ![A phone photo of a site delivery receipt shown as evidence, with the reading capped at confidence 0.80 and the site receiver asked to confirm the signature](docs/img/photo_receipt_source.png) |
| **One panel, five steps.** Approval, supplier promise, spec check, site receipt and billing, each clickable for its evidence. | **Photos count, carefully.** A phone photo of a receipt is read with vision, shown as the source, and capped at 0.80 confidence so a person confirms it. |
| ![Site readiness for P-05: the panel would arrive on 2027-04-24 but its room E-102 is ready only on 2027-05-14, so the buyer is asked to have the supplier hold it, with both dates quoted](docs/img/site_readiness.png) | ![The one-click weekly report for alpha: where every panel stands and what needs action this week, each item with its verified quotes, and a Copy button](docs/img/weekly_report.png) |
| **Room not ready? Hold the shipment.** P-05 would arrive 20 days before its electrical room is ready, so the buyer is asked to have the supplier hold it. | **Weekly report, one click.** A short status report for the owner, each item backed by its quotes, ready to copy and send. |

## How it earns trust

- **The model reads; code decides.** The language model only extracts facts from documents, and each fact must come with its file, page and a verbatim quote. Release rules, matching, compliance checks, billing conditions and deadlines are plain, tested Python.
- **Every quote is checked.** Before a fact is used, the quote must actually appear on the cited page of the cited file. If it doesn't, the fact is dropped and the question goes to a person. Invented sources can't get through.
- **Calibrated confidence and handoff.** 0.85 or above is a final answer. 0.60 to 0.85 gives the answer but asks a named person to confirm. Below 0.60 the status becomes `UNCERTAIN` and a person decides. Text read from a photo or scan is capped at 0.80.
- **It abstains instead of guessing.** If a document can't be read (or the model is unavailable), the agent says what it couldn't check, in `unresolved`, and makes no claim about it.
- **Nothing is built in.** No vendors, panels or answers are hard-coded; IDs are matched by normalised key (`P-04` = `P04` = `Panel 4` = `PNL-004`), and ranges like "P-01 thru P-04" are expanded in code.

## Models, cost and speed

| | Default | Notes |
|---|---|---|
| Provider | Google Gemini API, free tier | `PANEL_TRACKER_PROVIDER=anthropic` switches to Claude (`uv sync --extra claude`; Sonnet 5.5 / Haiku 5.5) |
| Extraction and vision | `gemini-3.5-flash`, thinking level low | Falls back to `gemini-3.6-flash`, then `gemini-3.1-flash-lite`, when a model's free quota is used up |
| Calls per project | about 8 | Document routing, PO, change orders, submittal log, lead times, spec, acknowledgement, shipping and receipts, invoices, plus one per scanned page |
| Tokens per project | about 9.5k in, 11k out | Mean over the 6 holdout projects |
| Cost per project | **$0 on the free tier** | On Claude Sonnet 5.5, those tokens are about $0.13 (estimate; the Claude path is not live-tested yet) |
| Time per project | 30 to 60 s | Measured on the free tier, including rate-limit waits; repeat runs are instant (answers are cached by document text) |

Free-tier quotas are small: a full evaluation can use up a model's daily quota, after which the fallback models take over.

## Evaluation

```bash
uv run python eval/run_eval.py --split holdout
```

The harness compares every agent answer with each project's ground truth and reports accuracy per check, citation validity, abstentions, **confident wrong answers** (wrong and not sent to a person) and calibration. Holdout projects use different wording, panel-ID style (`PNL-001`), clause phrasing and column names from the dev projects, and are never used for tuning.

| Run | Checks correct | Citations verified | Confident wrong |
|---|---|---|---|
| Holdout, 6 projects, live Gemini (2026-12-01, before site readiness) | 386 / 386 | 545 / 545 | 0 |
| Same holdout, re-run 2026-12-02 with 16 new site-readiness checks | 402 / 402 | 570 / 570 | 0 |
| Alpha (demo project), live Gemini | 88 / 88 | 97 / 97 | 0 |
| Dev, 6 projects, rules only (model stubbed) | 423 / 423 | 555 / 555 | 0 |

Measured 2026-11-30, holdout re-run 2026-12-01 on the current code (free-tier quota left only `gemini-3.1-flash-lite`, the smallest fallback model, and it still scored 386 / 386). The 2026-12-02 run reuses those saved answers; only the two new site schedules (alpha and one holdout project) were read live. The project timelines were later made fully consistent (nothing dated after "today"), which changed dates but not any expected status; the latest report is in [`eval/report_holdout.md`](eval/report_holdout.md).

### Real-document test

Our generator writes tidy, uniform paperwork, and judges will bring their own. So we also hand-wrote two projects in the style of real job paperwork, in [`data/realdoc`](data/realdoc). Neither came from the generator, and each answer key was written before its first run.
- **Kestrel Ridge:** tags like `LP-2A`, NET/MCN/R&R review codes, "LP-2A & 2B" shorthand, ratings in amps, "Cu"/"UL67" shorthand, lead times only in an email, a freight line, a phone photo of a multi-panel ticket.
- **Harlow Gap:** a Procore-style submittal export, an image-only scanned acknowledgement, billing on shipment, 208V and 480V ratings, a site receiving log with initials.

| Project | Blind (first run) | After fixing what it found |
|---|---|---|
| Kestrel Ridge | 31 / 44 | 44 / 44 (citations 91 / 91) |
| Harlow Gap (written after the Kestrel fixes, run unseen) | **18 / 41** | 40 / 41 (citations 81 / 81) |

The blind scores are the honest measure: unfamiliar conventions do break the agents. Every miss came from a general cause, such as a freight line read as a panel, spec shorthand, or a spec giving different ratings by voltage. Each was fixed in code with a test, never by special-casing a project. When the agents were unsure they mostly handed the question to a person rather than guess. Even in the blind Harlow run, 106 of 114 citations verified.

```bash
uv run python -m panel_tracker.pipeline data/realdoc/harlow_gap --as-of 2027-01-12 --json runs/harlow.json
uv run python data/realdoc/grade.py runs/harlow.json expected_harlow.json
```

Tests (no API key needed) cover the ID matching, citation verifier, schema chaining and the whole pipeline against ground truth with a stand-in for the model:

```bash
uv run pytest
```

## Data

All projects are **synthetic**, generated by [`data/generator/generate.py`](data/generator/generate.py), and no client data is used. Companies and people are fictional. Spec wording follows public conventions: the CSI MasterFormat section number for panelboards (26 24 16), NEMA enclosure types and the UL 67 panelboard listing. The ratings are illustrative and are not from any real project.

Each project is one PO for 8 to 14 panelboards with:
- the PO and terms
- a specification section
- a submittal log (CSV or XLSX)
- the supplier's acknowledgement with lead times
- a shipping notice, delivery receipts and invoices

Projects deliberately include real-job mess:
- transmittals covering several panels
- revisions that supersede earlier ones
- split shipments with a missing section
- phone photos and image-only scanned PDFs of receipts
- change orders that revise a price or a need date
- duplicate charges and price drift

`labels.json` in each project holds the ground truth, written by the generator and never read by the agents.

```bash
uv run python data/generator/generate.py    # regenerates data/projects (byte-for-byte reproducible)
```

`data/projects/alpha` is the brief's story: 12 panels ordered, P-01 to P-04 released and shipped, P-01 to P-03 signed for, P-04 invoiced anyway.

## Repository layout

```
panel_tracker/
  agents/approval.py, commitment.py, receiving.py, invoice.py   the four specialists (each also a standalone MCP server)
  agents/common.py      shared loading, document routing, PO + change orders, findings, server factory
  schema.py             shared data format
  citations.py          quote verifier
  ids.py                panel ID matching and range expansion
  confidence.py         thresholds and handoff
  docs.py, llm.py       document loading (PDF/CSV/XLSX/images, scans) and the model client
  actions.py            action list
  pipeline.py           runs the four in order (CLI)
  server.py             combined MCP server
data/generator/         synthetic project generator
data/projects/          alpha (demo), eval_dev_*, eval_holdout_*
data/realdoc/           hand-written real-style test projects, answer keys and grader
eval/run_eval.py        evaluation harness and reports
tests/                  unit and end-to-end tests
docs/                   build plan, strategy, demo script
```

## Limitations

- Accuracy is measured on synthetic projects, plus two hand-written real-style projects (see [Real-document test](#real-document-test)). Unseen conventions lowered blind accuracy to 18/41 on the second one, so expect misses on new paperwork. When the agents can't verify something they abstain rather than guess.
- The delivery deadline maths assumes 7 days of transit from factory to site (`TRANSIT_DAYS`); a carrier estimate would replace it.
- The free Gemini tier is slow under load and has small daily quotas.
- The Claude provider path is implemented but has not been run live.

## Team

- Tanay Bhatt, 2nd-year student, IIT Jodhpur
- Sonakshi Goyal, 2nd-year student, IIT Jodhpur
- Ishaan Parikh, 2nd-year student, IIT Jodhpur
