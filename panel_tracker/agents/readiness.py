"""Site readiness: will a panel reach site before its electrical room can take it?

Part of specialist 2 (Supplier Commitment). Runs only when the project has a site schedule, and only for
panels that haven't shipped, because only those can still be held at the factory. The model reads which
room each panel goes in and when each room is ready; the dates are compared here.
A room or date that can't be found, or that the schedule contradicts, is UNKNOWN, never a guess.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from pydantic import BaseModel

from .. import llm
from ..ids import expand_tags
from ..schema import AgentResult, Citation, Finding, ReadinessStatus as RD, StageState
from . import receiving
from .common import TRANSIT_DAYS, Cite, POExtract, Project, finding, line_cites, looks_like_schedule, resolve

AGENT = "commitment"


class RoomDate(BaseModel):
    room: str
    ready_date: str | None  # YYYY-MM-DD; None = not stated or to be confirmed
    cite: Cite


class PanelRoom(BaseModel):
    panel_tag: str
    room: str
    cite: Cite


class ScheduleExtract(BaseModel):
    rooms: list[RoomDate]
    panel_rooms: list[PanelRoom]
    notes: str | None


def extract(p: Project) -> ScheduleExtract | None:
    return llm.extract(
        ScheduleExtract,
        "From the site schedule list (1) rooms: every room or area and the date it is ready to take electrical "
        "equipment (YYYY-MM-DD). When a row gives several dates, use the current forecast or revised date, never a "
        "superseded baseline; null if the date is missing or to be confirmed. (2) panel_rooms: every panel tag the "
        "schedule places in a room, one entry per tag or per range exactly as written, with the room spelled as in "
        "rooms. Never place a panel in a room unless the schedule does. Quote the whole row for each entry.",
        p.of("site_schedule"), p.stats)


def _room(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _day(text: str | None) -> date | None:
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        return None


def _arrival(pid: str, r: AgentResult, po: POExtract, p: Project, row) -> tuple[date | None, str, list[Citation]]:
    """(date on site, how we know, evidence): the supplier's promise, else the PO's date, moved out if the release is late."""
    ship = _day(row.promised_ship_date) if row else None
    if ship:
        on_site = ship + timedelta(days=TRANSIT_DAYS)
        return on_site, f"The supplier promised to ship {pid} on {ship}, so it arrives about {on_site}", [p.cite(row.cite)]
    need = _day(next(x for x in po.lines if x.panel_tag == pid).required_on_site)
    cites = line_cites(po, p, pid)
    if need is None:
        return None, f"{pid} has no promised ship date and no required-on-site date", cites
    rel = r.panels[pid].release
    late = max(0, -(rel.detail.get("slack_days") or 0)) if rel else 0
    if late:
        on_site = need + timedelta(days=late)
        return on_site, (f"The supplier has not promised a date for {pid}; the PO wants it on site {need}, but its release "
                         f"is {late} day(s) late, so it can't arrive before {on_site}"), cites + rel.citations
    return need, f"The supplier has not promised a date for {pid}; the PO wants it on site {need}", cites


def check(p: Project, po: POExtract, r: AgentResult, rows: dict, today: date) -> dict[str, tuple[Finding, StageState]]:
    """Readiness finding and state for every panel that hasn't shipped; empty when there is no site schedule."""
    if not p.of("site_schedule") or not r.panels:
        # the model was down when this file was sorted: say so, or a missing check would look like an all-clear
        r.unresolved += [f"Could not tell what {d.file} is; room readiness not checked."
                         for d in p.docs if d.file not in p.types and looks_like_schedule(d)]
        return {}
    ex = extract(p)
    if ex is None:
        r.unresolved.append("Could not read the site schedule; room readiness not checked.")
        return {}
    known = list(r.panels)
    ready: dict[str, list[tuple[date | None, Citation]]] = {}
    for x in ex.rooms:
        if (c := p.cite(x.cite)).verified:
            ready.setdefault(_room(x.room), []).append((_day(x.ready_date), c))
    where: dict[str, list[tuple[str, Citation]]] = {}
    for x in ex.panel_rooms:
        if (c := p.cite(x.cite)).verified:
            for tag in expand_tags(x.panel_tag):
                pid, _ = resolve(tag, known)
                if pid:
                    where.setdefault(pid, []).append((x.room, c))
    if not where:  # a schedule that isn't about these panels: one line, not a question per panel
        r.unresolved.append("The site schedule places none of this PO's panels in a room; room readiness not checked.")
        return {}
    moved = receiving.extract(p)
    if moved is None:
        r.unresolved.append("Could not read the shipping/receiving documents; room readiness not checked.")
        return {}
    gone = {resolve(receiving._tag(x.panel_tag), known)[0] for x in [*moved.shipped, *moved.receipts]}

    out = {}
    for pid in known:
        if pid in gone:
            continue
        on_site, how, arr_cites = _arrival(pid, r, po, p, rows.get(pid))
        placed = where.get(pid, [])
        names = {_room(n): n for n, _ in placed}
        dated = [x for n in names for x in ready.get(n, [])]
        days = {d for d, _ in dated if d}
        cits = [c for _, c in dated] + [c for _, c in placed] + arr_cites
        cits = list({(c.file, c.page, c.quote): c for c in cits}.values())  # one row often gives both room and date
        room = " / ".join(names.values())
        detail = {"room": room or None, "room_ready": None, "arrives": on_site.isoformat() if on_site else None,
                  "arrival_basis": "supplier_promise" if rows.get(pid) and _day(rows[pid].promised_ship_date) else "po_date"}
        kw = {"role": "buyer", "base_conf": 0.95 if detail["arrival_basis"] == "supplier_promise" else 0.9}
        if len(names) != 1 or len(days) != 1 or on_site is None:
            why = (f"the site schedule does not place {pid} in a room" if not names else
                   f"the site schedule places {pid} in more than one room ({room})" if len(names) > 1 else
                   f"the site schedule gives no ready date for {room}" if not days else
                   f"the site schedule gives more than one ready date for {room}" if len(days) > 1 else how)
            status, reason = RD.UNKNOWN.value, f"Can't tell whether the room for {pid} will be ready: {why}."
            kw |= {"question": f"Confirm when the room for {pid} is ready: {why}.", "force_human": True}
        else:
            (day,) = days
            early = max(0, (day - on_site).days)
            detail |= {"room_ready": day.isoformat(), "days_early": early}
            if early:
                # the request only helps before the panel leaves the factory
                send_by = on_site - timedelta(days=TRANSIT_DAYS)
                left = max(0, (send_by - today).days)
                detail |= {"hold_until": day.isoformat(), "ask_by": send_by.isoformat() if left else "now", "ask_days_left": left}
                status = RD.EARLY.value
                reason = f"{how}, but its room {room} is not ready until {day}: {early} day(s) in storage."
                kw |= {"question": f"Ask the supplier to hold {pid} until {day}: room not ready.", "force_human": True,
                       "action": f"Hold shipment until {day}"}
            else:
                status = RD.READY.value
                reason = f"{how}; its room {room} is ready {day}."
                kw |= {"question": f"Confirm that {room} is ready for {pid} on {day}."}  # asked only if the evidence is weak
        f = finding(AGENT, pid, "readiness", status, reason, cits, **kw)
        out[pid] = f, StageState(status=f.status, citations=f.citations, confidence=f.confidence, detail=detail)
    return out
