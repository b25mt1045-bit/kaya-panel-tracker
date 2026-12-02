"""Shared data format for every specialist in the suite.

Each agent returns an ``AgentResult``. Its ``panels`` map holds a ``PanelState``
that the next agent can take as ``upstream`` input, so outputs chain cleanly.
Every conclusion carries ``Citation`` objects that point back to the exact
file, page and verbatim quote it came from.
"""

from __future__ import annotations

from enum import Enum
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, Field as PField

SCHEMA_VERSION = "1.0"

T = TypeVar("T")


class Citation(BaseModel):
    """Where a fact came from. ``quote`` must appear verbatim on ``page`` of ``file``."""

    doc_id: str = PField(description="Stable id of the source document (file stem).")
    file: str = PField(description="Path relative to the project directory.")
    page: int | None = PField(default=None, description="1-based page; None for CSV/XLSX.")
    locator: str | None = PField(default=None, description="Row, line, table cell, or sheet!cell.")
    quote: str = PField(description="Verbatim text from the source supporting the fact.")
    verified: bool = PField(default=False, description="Set by the citation verifier.")


class Extracted(BaseModel, Generic[T]):
    """A value pulled from a document, always paired with its source."""

    value: T | None = None
    citation: Citation | None = None
    extraction_confidence: float = PField(default=0.0, ge=0.0, le=1.0)


HumanRole = Literal["buyer", "engineer", "site_receiver", "accounts_payable"]


class Finding(BaseModel):
    """One checked conclusion about one panel (or one invoice line)."""

    id: str = PField(description="Stable id, e.g. 'invoice:P-04:billing'.")
    agent: str
    panel_id: str | None
    check: str = PField(description="Which check produced this, e.g. 'release', 'aic_rating'.")
    status: str
    reason: str = PField(description="Plain-English explanation a buyer can act on.")
    citations: list[Citation] = PField(default_factory=list)
    confidence: float = PField(ge=0.0, le=1.0)
    needs_human: bool = False
    human_role: HumanRole | None = None
    question_for_human: str | None = None
    suggested_action: str | None = None


# ---- Status enums (fixed vocabulary across the suite) ----


class ReleaseStatus(str, Enum):
    RELEASABLE = "RELEASABLE"
    ON_HOLD = "ON_HOLD"
    NOT_SUBMITTED = "NOT_SUBMITTED"
    UNCERTAIN = "UNCERTAIN"


class ComplianceStatus(str, Enum):
    COMPLIES = "COMPLIES"
    DEVIATES = "DEVIATES"
    MISSING = "MISSING"
    UNCERTAIN = "UNCERTAIN"


class CommitmentStatus(str, Enum):
    ON_TRACK = "ON_TRACK"
    AT_RISK = "AT_RISK"
    NOT_COMMITTED = "NOT_COMMITTED"
    COMMITTED_NOT_RELEASED = "COMMITTED_NOT_RELEASED"
    UNCERTAIN = "UNCERTAIN"


class ReadinessStatus(str, Enum):  # only when the project has a site schedule
    READY = "READY"
    EARLY = "EARLY"  # would arrive before its electrical room is ready
    UNKNOWN = "UNKNOWN"  # room or date missing from, or contradicted in, the schedule
    UNCERTAIN = "UNCERTAIN"


class ReceiptStatus(str, Enum):
    RECEIVED = "RECEIVED"
    RECEIVED_WITH_EXCEPTION = "RECEIVED_WITH_EXCEPTION"
    PARTIALLY_RECEIVED = "PARTIALLY_RECEIVED"  # split shipment: some sections signed for, not all
    SHIPPED_NOT_RECEIVED = "SHIPPED_NOT_RECEIVED"
    RECEIVED_NOT_SHIPPED = "RECEIVED_NOT_SHIPPED"
    NOT_SHIPPED = "NOT_SHIPPED"
    UNCERTAIN = "UNCERTAIN"


class BillingStatus(str, Enum):
    OK = "OK"
    BILLED_BEFORE_ALLOWED = "BILLED_BEFORE_ALLOWED"
    DUPLICATE = "DUPLICATE"
    PRICE_MISMATCH = "PRICE_MISMATCH"
    QTY_MISMATCH = "QTY_MISMATCH"
    MISSING_EVIDENCE = "MISSING_EVIDENCE"
    OVER_PO_TOTAL = "OVER_PO_TOTAL"
    UNCERTAIN = "UNCERTAIN"


class PaymentDecision(str, Enum):
    APPROVE = "APPROVE"
    HOLD = "HOLD"
    REJECT = "REJECT"


# ---- Per-stage state, accumulated per panel across agents ----


class StageState(BaseModel):
    status: str
    detail: dict = PField(default_factory=dict)
    citations: list[Citation] = PField(default_factory=list)
    confidence: float = PField(default=0.0, ge=0.0, le=1.0)


class PanelState(BaseModel):
    panel_id: str
    raw_ids: list[str] = PField(default_factory=list)
    po_line: str | None = None
    description: str | None = None
    release: StageState | None = None
    commitment: StageState | None = None
    compliance: StageState | None = None
    readiness: StageState | None = None
    receipt: StageState | None = None
    billing: StageState | None = None


class RunStats(BaseModel):
    model_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cache_read_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    models: list[str] = PField(default_factory=list)


class AgentResult(BaseModel):
    schema_version: str = SCHEMA_VERSION
    agent: str
    agent_version: str = "0.1.0"
    project_id: str
    inputs_digest: str = PField(description="SHA-256 over the input files, for reproducibility.")
    panels: dict[str, PanelState] = PField(default_factory=dict)
    findings: list[Finding] = PField(default_factory=list)
    unresolved: list[str] = PField(
        default_factory=list,
        description="Things the agent could not determine and would not guess.",
    )
    run_stats: RunStats = PField(default_factory=RunStats)

    def merge_upstream(self, upstream: "AgentResult | None") -> None:
        """Carry forward stage state from an earlier agent without overwriting ours."""
        if upstream is None:
            return
        for pid, up in upstream.panels.items():
            mine = self.panels.get(pid)
            if mine is None:
                self.panels[pid] = up.model_copy(deep=True)
                continue
            for stage in ("release", "commitment", "compliance", "readiness", "receipt", "billing"):
                if getattr(mine, stage) is None and getattr(up, stage) is not None:
                    setattr(mine, stage, getattr(up, stage).model_copy(deep=True))
