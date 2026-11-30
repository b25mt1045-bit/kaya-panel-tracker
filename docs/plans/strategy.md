# Strategy: where we win or lose points (2026-11-30)

Judging: accuracy 40% · customer value 30% · trust 20% · build quality 10%.
Round 1 judges "try each agent on realistic examples for its challenge", so expect **their documents, not ours**.

## Honest audit

| Area | Where we stand | Risk |
|---|---|---|
| Accuracy on our data | Rules: 393/393 on dev (offline). Live Gemini read the Alpha PO perfectly, 14/14 citations verified. | Holdout not run live yet. |
| Accuracy on *their* data | Our generator is still tidy: one panel per submittal row, quantity 1, one receipt per panel, clean text PDFs. | **High.** Real jobs have multi-panel transmittals ("P-01 thru P-04"), split shipments (a switchboard arrives in sections on two trucks), photographed receipts, change orders. Our image path has never run. |
| Customer value | Per-panel status + "needs a person" routed by role. | Medium. It reports, but doesn't yet rank *what to do first* or show money and days at stake. |
| Trust | Verifier on every quote, confidence, abstain-not-guess, no invented vendors. | Low. This is our strength; keep it visible in the demo. |
| Build quality | uv, 4 MCP servers, tests, eval harness. | Free-tier Gemini is slow (minutes per call). A judge running it cold will wait. |

## Findings from research
- **Release for manufacture is the data center choke point.** Sources describe a PO placed in January but not released until April, losing about 12 weeks before fabrication starts. Switchgear can then sit 12-22 months in factory queues after approval. Teams track PO date, submittal approval, release, factory slot, factory test, ship date and site-need date separately. ([Data Center Frontier](https://www.datacenterfrontier.com/sponsored/article/55403452/the-equipment-arrived-early-that-doesnt-mean-the-project-is-ahead), [Archdesk](https://archdesk.com/blog/guide-to-long-lead-data-center-equipment))
- **Three-way match breaks on split shipments and job-site receiving.** It fails when one order arrives on two trucks with two packing slips, invoiced per truck. ([EC&M, vendor-sponsored](https://www.ecmweb.com/sponsored/article/55408414/where-three-way-matching-breaks-on-electrical-jobs-and-what-to-change))
- **Kaya's own pitch** is predictive supply-chain intelligence: lead-time accuracy and schedule risk for mission-critical builds. ([ENR](https://www.enr.com/articles/61022-kaya-brings-ai-to-construction-supply-chains-procurement), [PR Newswire](https://prnewswire.com/news-releases/kaya-ai-launches-with-5-3m-pre-seed-to-transform-data-center-and-mission-critical-project-supply-chains-with-ai-302356728.html))

## Recommendations, ranked by points per hour

1. **Make the data as messy as real jobs, then fix what breaks** (accuracy 40%). Add to the generator:
   - multi-panel transmittals with ranges
   - split shipments (sections and partial quantities) plus partial receipts
   - one photographed or scanned receipt, so the image path runs
   - a PO change order that revises a price or date
   - an XLSX submittal log

   Each becomes a labelled check. This is the single biggest risk to the score.
2. **"Release-by" deadlines in Agent 1** (customer value plus Kaya's theme).
   - From the supplier's quoted lead time ("16 weeks after release"), compute the latest release date that still meets the need date.
   - Rank held panels by days of slack left: "P-05 needs Owner approval within 9 days or it lands late."
   - This turns a status report into a to-do list, on exactly the pain the research names.
3. **An action list with money and days at stake** (customer value).
   - One `action_list` tool and section in the pipeline output: who does what today, ordered by urgency.
   - Includes "$X held on invoice INV-1001 until the site verifies P-04".
4. **One combined `panel-tracker` MCP server** exposing all four agents plus `action_list`, for a one-entry Claude Desktop demo and an easy Amber hook-up in Round 2. The four standalone servers stay.
5. **Run the holdout early** (tonight), since it takes hours on the free tier. Report its numbers, and never tune on it.
6. **Demo and deck**: lead with the P-04 story, show a citation being clicked through, show "not sure → asks a person", show holdout numbers, and state cost per run ($0 on the free tier, plus tokens).

Not doing: private deployment (no time to do it well), bid leveling or other new specialists (depth beats breadth with 6 days left).
