# Panel Tracker: specialist agents for data center equipment orders

Kaya AI Grand Challenge, Track 03 (Vertical Agents). Work in progress; see `docs/plans/build-plan.md`.

Four MCP servers follow each electrical panel from design approval to invoice review:

1. **Approval and Release**: which panels can be released for manufacture, and the missing approval for each held panel.
2. **Supplier Commitment and Technical Compliance**: what the supplier committed to, and where the proposal deviates from the approved requirements.
3. **Site Receiving**: which shipped panels have a signed site receipt.
4. **PO and Invoice Reconciliation**: invoice lines checked against the PO, the billing clause and the receipts.

Setup, models, cost and latency, and evaluation results will be documented here.
