"""Specialist 4 - PO and Invoice Reconciliation.

Checks every invoice line against the PO (price, quantity, total), the PO's
billing clause and the receiving evidence. Flags duplicates, missing evidence
and items billed before the PO allows. Each line gets APPROVE / HOLD / REJECT.
"""

from __future__ import annotations

import sys

from pydantic import BaseModel

from .. import llm
from ..schema import AgentResult, BillingStatus as BS, PaymentDecision as PD, ReceiptStatus as RS, StageState
from . import receiving
from .common import Cite, Project, extract_po, finding, finish, known_panels, line_cites, load, new_result, resolve, serve

AGENT = "invoice"
SHIPPED = {RS.RECEIVED.value, RS.RECEIVED_WITH_EXCEPTION.value, RS.SHIPPED_NOT_RECEIVED.value, RS.PARTIALLY_RECEIVED.value}
RECEIVED = {RS.RECEIVED.value, RS.RECEIVED_WITH_EXCEPTION.value}


class InvoiceLine(BaseModel):
    invoice_number: str
    panel_tag: str | None
    qty: float | None
    unit_price: float | None
    amount: float | None
    cite: Cite


class InvoiceExtract(BaseModel):
    lines: list[InvoiceLine]
    notes: str | None


def extract(p: Project) -> InvoiceExtract | None:
    docs = p.of("invoice")
    if not docs:
        return InvoiceExtract(lines=[], notes="no invoices")
    return llm.extract(
        InvoiceExtract,
        "List every invoice line across all invoices: invoice number, panel tag as written, quantity, unit price "
        "and amount as numbers. Quote the full line row for each.", docs, p.stats,
    )


def analyze(project_dir: str, upstream: AgentResult | None = None, as_of: str | None = None) -> AgentResult:
    p = load(project_dir)
    po = extract_po(p)
    r = new_result(AGENT, p, po)
    r.merge_upstream(upstream)
    if any(st.receipt is None for st in r.panels.values()):  # no receiving evidence upstream: get it ourselves
        rec = receiving.analyze(project_dir, None, as_of)
        r.merge_upstream(rec)
        r.findings += [f for f in rec.findings if f.status == RS.UNCERTAIN.value]
        for k in ("model_calls", "tokens_in", "tokens_out", "cache_read_tokens", "cost_usd", "latency_ms"):
            setattr(p.stats, k, getattr(p.stats, k) + getattr(rec.run_stats, k))
    lines_po = known_panels(po, p)
    ex = extract(p)
    if ex is None:
        r.unresolved.append("Could not read the invoices.")
        return finish(r, p)

    clause = po.billing_clause if po else None
    clause_cite = p.cite(clause.cite) if clause else None
    if clause is None or not (clause_cite and clause_cite.verified):
        r.unresolved.append("No verifiable billing clause in the PO; cannot tell when invoicing is allowed.")

    seen: dict[str, tuple[InvoiceLine, object]] = {}
    billed_total = 0.0
    for ln in ex.lines:
        line_cite = p.cite(ln.cite)
        pid, _ = resolve(ln.panel_tag, list(r.panels))
        fid = f"{ln.invoice_number}:{ln.panel_tag}"
        if pid is None:
            what = (f"{ln.panel_tag!r}, which is not on the PO" if ln.panel_tag
                    else f"a charge that is not a panel ({ln.cite.quote[:60]!r}); check it against the PO's non-panel lines")
            r.findings.append(finding(AGENT, None, f"line:{fid}", BS.UNCERTAIN.value,
                                      f"Invoice {ln.invoice_number} bills {what}.",
                                      [line_cite], base_conf=0.5, role="accounts_payable",
                                      question="Which PO line is this charge for?"))
            continue
        billed_total += ln.amount or 0
        po_ln = lines_po[pid]
        st = r.panels[pid]
        receipt = st.receipt.status if st.receipt else None
        flags, reasons, cits = [], [], [line_cite] + line_cites(po, p, pid)  # PO line + any change order
        role, question = "accounts_payable", None

        if pid in seen:
            prev, prev_cite = seen[pid]
            flags.append(BS.DUPLICATE)
            reasons.append(f"{pid} was already billed on invoice {prev.invoice_number}")
            cits.append(prev_cite)
        if po_ln.unit_price is not None and ln.unit_price is not None and abs(ln.unit_price - po_ln.unit_price) > 0.5:
            flags.append(BS.PRICE_MISMATCH)
            reasons.append(f"unit price {ln.unit_price:,.2f} differs from the PO price {po_ln.unit_price:,.2f}"
                           + (" (as amended by change order)" if po._change_cites.get(pid) else ""))
        if po_ln.qty is not None and ln.qty is not None and ln.qty > po_ln.qty:
            flags.append(BS.QTY_MISMATCH)
            reasons.append(f"quantity {ln.qty:g} exceeds PO quantity {po_ln.qty:g}")

        cond = clause.condition if clause and clause_cite and clause_cite.verified else None
        allowed = (receipt in RECEIVED if cond == "on_receipt" else
                   receipt in SHIPPED if cond == "on_shipment" else
                   (st.release.status == "RELEASABLE") if cond == "on_release" and st.release else None)
        if allowed is False:
            flags.append(BS.BILLED_BEFORE_ALLOWED)
            cits += [clause_cite] + (st.receipt.citations if st.receipt else [])
            need = {"on_receipt": "a signed site receipt", "on_shipment": "shipment", "on_release": "release"}[cond]
            reasons.append(f"the PO allows billing only after {need}, and {pid} is {(receipt or 'unknown').replace('_', ' ').lower()}")
            if cond == "on_receipt":
                role, question = "site_receiver", f"Please verify whether {pid} has been delivered before this charge is approved."
        elif allowed is None:
            reasons.append("billing condition could not be checked")

        if not flags and allowed:
            status, decision = BS.OK, PD.APPROVE
            reason = f"{pid} billed at the PO price and the PO billing condition is met."
            cits.append(clause_cite)
        elif not flags:
            status, decision = BS.UNCERTAIN, PD.HOLD
            reason = f"{pid}: " + "; ".join(reasons)
        else:
            status = flags[0]
            decision = PD.REJECT if BS.DUPLICATE in flags else PD.HOLD
            reason = f"{pid}: " + "; ".join(reasons) + "."
        if question is None and decision != PD.APPROVE:  # AP gets a plain instruction, not just a code
            question = f"{decision.value.capitalize()} the {pid} charge on invoice {ln.invoice_number}: {'; '.join(reasons)}."
        f = finding(AGENT, pid, f"line:{fid}", status.value, reason, cits,
                    base_conf=0.95 if allowed is not None else 0.55, role=role, question=question,
                    action=f"{decision.value} this line", force_human=decision != PD.APPROVE)
        f.id = f"{AGENT}:{ln.invoice_number}:{pid}"
        r.findings.append(f)
        line = {"invoice": ln.invoice_number, "amount": ln.amount, "decision": decision.value,
                "flags": [x.value for x in flags], "finding_id": f.id}
        prev = st.billing.detail.get("lines", []) if st.billing else []
        worst = {"REJECT": 2, "HOLD": 1, "APPROVE": 0}
        if st.billing is None or worst[decision.value] > worst[st.billing.detail["decision"]]:
            st.billing = StageState(status=f.status, citations=f.citations, confidence=f.confidence,
                                    detail={"decision": decision.value, "flags": line["flags"],
                                            "invoice": ln.invoice_number, "amount": ln.amount})
        st.billing.detail["lines"] = prev + [line]  # every line billed for this panel; the stage shows the worst
        seen.setdefault(pid, (ln, line_cite))

    if po and po.po_total and billed_total > po.po_total:
        r.findings.append(finding(AGENT, None, "po_total", BS.OVER_PO_TOTAL.value,
                                  f"Invoices total {billed_total:,.2f}, above the PO total {po.po_total:,.2f}.",
                                  [p.cite(po.po_total_cite)], role="accounts_payable", force_human=True))
    return finish(r, p)


def main() -> None:
    if len(sys.argv) > 1:
        from .common import cli
        return cli(analyze, sys.argv[1:])
    serve("panel-tracker-invoice",
          "PO and Invoice Reconciliation specialist: checks invoice lines against the PO, its billing clause and "
          "site receipts; returns APPROVE/HOLD/REJECT per line with citations. Pass the Site Receiving result as "
          "`upstream` to reuse it. Uses Gemini Flash (extraction) and Flash-Lite (routing) by default.", analyze)


if __name__ == "__main__":
    main()
