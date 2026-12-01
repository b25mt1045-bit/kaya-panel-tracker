# Demo video script (target 4:45, hard limit 5:00)

The story in one line: **a buyer opens Amber in the morning and gets a to-do list they can trust, every line backed by a quote from a real document, on a project the agents have never seen.**

Judges score accuracy 40 · customer value 30 · trust 20 · build 10. Every scene below earns one of those; the tag in brackets says which.

---

## Before recording (do this the day before; the free tier is slow)

1. **Warm the cache** so every call on camera answers instantly (answers are cached by document text and model):
   ```bash
   uv run python -m panel_tracker.pipeline data/projects/alpha --as-of 2026-12-30
   uv run python -m panel_tracker.pipeline data/projects/eval_holdout_2 --as-of 2026-12-28
   ```
   Run each until the last line says `models: none (all cached)`. If you hit quota, wait until the daily reset (around 13:30 IST) and run again.
   Then warm the "new evidence" scene too, so Refresh answers instantly on camera:
   ```bash
   cp data/demo/delivery_receipt_P-04.pdf data/projects/alpha/
   uv run python -m panel_tracker.pipeline data/projects/alpha --as-of 2026-12-30
   rm data/projects/alpha/delivery_receipt_P-04.pdf
   ```
2. **Claude Desktop** (plays Amber): copy only the `panel-tracker` entry from `claude_desktop_config.example.json` into `~/Library/Application Support/Claude/claude_desktop_config.json`, set the absolute path and your `GEMINI_API_KEY`, restart Claude Desktop, and check the tools icon lists `action_list`, `explain`, and so on. If Desktop isn't available, record the terminal backup at the end of this file instead; everything shown is the same output.
3. Open two Finder windows side by side, ready to drag: `data/demo/` (holds `delivery_receipt_P-04.pdf`) and `data/projects/alpha/`. Also `data/projects/eval_holdout_2/` for Scene 5. Make sure `delivery_receipt_P-04.pdf` is **not** in `alpha` before you start.
4. Screen: 1080p, large font (Desktop at 125%, terminal ≥ 16 pt), notifications off, close everything else.
5. Rehearse once with a timer. Talk over the screen; don't wait silently for tool calls.

---

## Scene 1: The problem (0:00 to 0:30) [customer value]

**Screen:** title slide, then a one-line diagram: *Approval → Supplier commitment → Site receiving → Invoice*.

**Say:**
> "On a data center job, the electrical panels are on the critical path. The factory can't start until the drawings are approved and the panel is released, and accounts payable can't tell whether a panel being billed ever reached site. Those facts live in four different places: the submittal log, the supplier's acknowledgement, the delivery receipts and the invoices. Missing one costs weeks, or pays for equipment that isn't there."

## Scene 2: What we built (0:30 to 0:50) [build]

**Screen:** architecture slide: Amber at the top; four specialists below (Approval & Release, Supplier Commitment & Compliance, Site Receiving, Invoice Reconciliation), each an MCP server; arrows showing each one's output feeding the next.

**Say:**
> "We built four specialists that Amber can call. Each is its own MCP server, returns structured JSON, and cites the file, page and exact quote behind every answer. One combined server also exposes them together, plus an action list."

## Scene 3: "What do I do today?" (0:50 to 1:50) [customer value]

**Screen:** Claude Desktop. Type:
> `Show me the panel-tracker dashboard for alpha. What should the team do today?`

The interactive dashboard appears in the chat: money on hold, ranked actions, and every panel's status. (If it doesn't render, ask for the action_list instead: same content, as a formatted table.)

**Point at, top to bottom:**
1. **P-09, overdue:** still missing Engineer of Record and Owner approval, and its release-by date passed 56 days ago. P-06, P-08 and P-07 follow, also late.
2. **P-04, today, site receiver:** "Did every section of P-04 arrive on site? If so, sign for it. USD 26,500 is on hold until this is resolved."
3. **P-10, by 2026-12-31:** no shop drawing yet, and one day left before it can't arrive on time.
4. **P-05, by 2027-01-09:** Owner approval needed within 10 days.

**Say:**
> "This isn't a status report, it's a to-do list. The release-by date comes from the supplier's quoted lead time and the date the panel is needed on site: if P-10 isn't released by tomorrow, it lands late, and P-09 already will. Overdue items first, then money on hold, then upcoming deadlines. Each line names who has to act."

## Scene 4: "Why?" Every answer has a source (1:50 to 2:45) [trust]

**Screen:** type:
> `Explain why P-04's invoice is on hold. Show the evidence.`

Or simply click the P-04 card in the dashboard: both findings open with their quotes. Point at the four citations:
- `purchase_order.pdf p2`: *"Supplier may invoice each panel only upon signed receipt of that panel at site."*
- `advance_shipping_notice.pdf p1`: *"P-04 | SN-007004 | 2026-12-05"* (the supplier says it shipped on 5 December)
- `invoice_INV-1001.pdf p1`: the P-04 line, USD 26,500
- no signed delivery receipt for P-04

**Then click "View source"** under the `purchase_order.pdf` quote: page 2 of the real PDF opens inside the dashboard with that sentence highlighted. (This is the trust moment: the quote really is there, without leaving the chat.) If there is time, also open a receipt photo or a spreadsheet row the same way.

**Say:**
> "Every quote is checked against the source document before the agent may use it. If the model makes up a quote, or puts it on the wrong page, the fact is dropped and a person is asked instead. Here the clause says billing needs a signed receipt, the supplier shipped P-04, nobody on site signed for it, so the 26,500 dollars waits and the site receiver is asked to check."

**Optional (10 s, if time allows):** "Also, P-04's acknowledgement proposes 22 kA against a spec of at least 35 kA. The engineer is asked to accept or reject, with both documents quoted."

## Scene 4b: New paperwork arrives (about 25 s) [customer value]

**Screen:** the alpha dashboard from Scene 3. Drag `delivery_receipt_P-04.pdf` from `data/demo/` into `data/projects/alpha/`, then press **↻ Refresh** on the dashboard.

**Point at:** the green "What changed" box: *New document: delivery_receipt_P-04.pdf*, P-04 site receipt *shipped not received → received*, billing *hold → approve*, invoices on hold *$26,500 → $0*. The evidence below opens on the new signed receipt; click "View source" to show it.

**Say:**
> "The site receiver signs for P-04 and the scan lands in the project folder. One refresh: the agents re-read only what changed, the receipt is verified, and the 26,500 dollars is cleared for payment. Nobody had to re-key anything."

**After recording:** `rm data/projects/alpha/delivery_receipt_P-04.pdf` (it is git-ignored, but it changes alpha's results). This scene adds about 25 s; trim Scene 5 to keep the video under the limit.

## Scene 5: A project it has never seen (2:45 to 3:55) [accuracy]

**Screen:** Finder on `eval_holdout_2`: show different file types (an Excel log, a phone photo of a receipt, a change order). Then type:
> `Now show me the dashboard for eval_holdout_2.`

**Point at:**
1. **Different wording:** tags are `PNL-001`, the log is an Excel file that says "No Exceptions Taken" and "Make Corrections Noted", one transmittal covers "PNL-007, PNL-008", and PNL-002's first revision was rejected and superseded. It still works, because nothing about our test projects is built in.
2. **Split shipment:** PNL-009 shipped in two sections; only one was signed for, so **USD 29,400 is held** until the site confirms the second.
3. **Duplicate charge:** "Reject the PNL-002 charge on invoice INV-1002: PNL-002 was already billed on invoice INV-1001."
4. **Change order:** PNL-004 was invoiced at a higher price than the PO, but a change order raised it. The agent applies the change and **approves** the line, where a naive check would wrongly flag it.
5. **Photo receipt:** PNL-002's receipt is a phone photo, read with vision. It's accepted, but at lower confidence the site receiver is asked to confirm the signature. **Click "View source"** under its quote: the photo itself opens in the dashboard, marked as checked against a transcript of the image.
6. 

**Say:**
> "When it's sure, it answers. When the evidence is weaker, like a phone photo, it still answers but asks a person to confirm. It never invents a vendor, a panel or a date."

## Scene 6: The numbers (3:55 to 4:30) [accuracy + build]

> **Fill in [N] and [M] from the latest `eval/report_holdout.md`.** The last full run (386/386 checks, 549/549 citations) was before the dates were made consistent, so re-run `uv run python eval/run_eval.py --split holdout` and quote that.

**Screen:** `eval/report_holdout.md` (or a slide with the same table).

**Say:**
> "We test on six held-out projects written in different wording from the ones we developed on: [N out of N] checks correct, all [M] citations verified, and zero confident wrong answers. A run is about 8 model calls and around a minute per project, at zero dollars on Gemini's free tier. It also runs on Claude by changing one setting."

**Be honest on screen (one line on the slide):** *Test projects are synthetic, built from public spec references; judges' documents will differ, and the agent abstains when it can't verify.*

## Scene 7: Close (4:30 to 4:45)

**Say:**
> "Four specialists, one action list, every answer cited. A procurement manager can open it tomorrow and know exactly what to chase first. Thank you."

---

## Backup: terminal-only recording (same output, no Claude Desktop needed)

```bash
uv run python -m panel_tracker.pipeline data/projects/alpha --as-of 2026-12-30
```
```bash
uv run python -m panel_tracker.agents.invoice data/projects/alpha 2026-12-30 | less
```
```bash
uv run python -m panel_tracker.pipeline data/projects/eval_holdout_2 --as-of 2026-12-28
```
```bash
cat eval/report_holdout.md
```
For Scene 4 in the terminal, search the invoice JSON for `INV-1001:P-04` to show the citations.

## Don'ts
- Don't run uncached projects on camera (free-tier calls can take minutes).
- Don't say "real client data". It's synthetic, and saying so is a trust point, not a weakness.
- Don't claim accuracy on real-world documents beyond what we measured.
