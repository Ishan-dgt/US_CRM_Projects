"""SLA rules. Targets are ILLUSTRATIVE company policy (not a US industry standard), measured in
calendar hours (24x7). The clock does not pause while a ticket is Pending."""
from datetime import timedelta

from .util import OPEN_STATUSES, audit, now, parse, ts

AT_RISK_FRACTION = 0.75  # warn once 75% of the resolution window has elapsed
AUTO_ESCALATE_PRIORITIES = ("High", "Critical")


def due_dates(con, priority, created_at):
    p = con.execute("SELECT * FROM sla_policies WHERE priority=?", (priority,)).fetchone()
    start = parse(created_at)
    return (ts(start + timedelta(hours=p["first_response_hours"])),
            ts(start + timedelta(hours=p["resolution_hours"])))


def outcome(due, done_at, at):
    """'Met', 'Breached' or 'Running' for one SLA clock."""
    if done_at:
        return "Met" if done_at <= due else "Breached"
    return "Breached" if at > due else "Running"


def state_of(row, at=None):
    """Summarise a ticket row joined with its SLA record and latest resolution."""
    at = at or ts(now())
    fr = outcome(row["first_response_due"], row["first_response_at"], at)
    res = outcome(row["resolution_due"], row["resolved_at"], at)
    label = res
    if res == "Running":
        start, due = parse(row["created_at"]), parse(row["resolution_due"])
        used = (parse(at) - start) / (due - start)
        label = "At Risk" if used >= AT_RISK_FRACTION else "On Track"
    return {"first_response": fr, "resolution": res, "label": label}


def run_escalations():
    """Auto-escalate unresolved High/Critical tickets that breached resolution (or Critical first
    response). Idempotent: a ticket is auto-escalated only once. Caller commits."""
    from . import db
    at = ts(now())
    marks = ",".join("?" * len(AUTO_ESCALATE_PRIORITIES))
    statuses = ",".join("?" * len(OPEN_STATUSES))
    rows = db.query(
        f"SELECT t.ticket_id, t.priority, s.resolution_due, s.first_response_due, s.first_response_at "
        f"FROM support_tickets t JOIN sla_records s USING(ticket_id) "
        f"WHERE t.priority IN ({marks}) AND t.status IN ({statuses}) AND s.escalated_at IS NULL "
        f"AND (s.resolution_due < ? OR (t.priority='Critical' AND s.first_response_at IS NULL "
        f"AND s.first_response_due < ?))", (*AUTO_ESCALATE_PRIORITIES, *OPEN_STATUSES, at, at))
    for r in rows:
        reason = "Resolution SLA breached" if r["resolution_due"] < at else "Critical first-response SLA breached"
        db.execute("UPDATE support_tickets SET status='Escalated' WHERE ticket_id=?", (r["ticket_id"],))
        db.execute("UPDATE sla_records SET escalated_at=?, escalation_reason=? WHERE ticket_id=?",
                   (at, "AUTO: " + reason, r["ticket_id"]))
        audit("AUTO_ESCALATE", "ticket", r["ticket_id"], reason)
    return len(rows)
