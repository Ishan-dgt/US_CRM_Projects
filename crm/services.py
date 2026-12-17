"""Business operations shared by the web routes, the seed script and tests."""
from . import db, sla
from .util import audit, now, ts

# Priority-based classification: category default, raised by keywords.
CATEGORY_PRIORITY = {"Billing Dispute": "Medium", "Refund Request": "Medium", "Delayed Order": "Medium",
                     "Account Access": "High", "Cancellation": "Medium", "Service Quality": "Medium",
                     "Service Update": "Low", "Technical Issue": "Medium"}
CRITICAL_WORDS = ("fraud", "unauthorized", "hacked", "identity theft", "outage", "data breach", "safety")
HIGH_WORDS = ("locked out", "charged twice", "double charge", "supervisor", "urgent", "attorney", "third time")

# Allowed status transitions.
TRANSITIONS = {
    "Open": ["In Progress", "Pending", "Escalated", "Resolved"],
    "In Progress": ["Pending", "Escalated", "Resolved"],
    "Pending": ["In Progress", "Escalated", "Resolved"],
    "Escalated": ["In Progress", "Pending", "Resolved"],
    "Resolved": ["Closed", "In Progress"],
    "Closed": [],
}


def classify_priority(category, text):
    text = text.lower()
    if any(w in text for w in CRITICAL_WORDS):
        return "Critical"
    if any(w in text for w in HIGH_WORDS):
        return "High"
    return CATEGORY_PRIORITY.get(category, "Medium")


def next_customer_id():
    n = db.query("SELECT COALESCE(MAX(CAST(substr(customer_id,5) AS INTEGER)),0)+1 AS n FROM customers", one=True)["n"]
    return f"CUS-{n:05d}"


def next_ticket_id(year):
    """TKT-<year>-<6 digit sequence>. Call inside a write transaction."""
    n = db.query("SELECT COALESCE(MAX(CAST(substr(ticket_id,10) AS INTEGER)),0)+1 AS n "
                 "FROM support_tickets WHERE ticket_id LIKE ?", (f"TKT-{year}-%",), one=True)["n"]
    return f"TKT-{year}-{n:06d}"


def create_ticket(customer_id, category, subject, description, priority, assigned_to, created_by,
                  complaint=None):
    created = ts(now())
    con = db.get_db()
    if not con.in_transaction:
        con.execute("BEGIN IMMEDIATE")  # lock so two users can never get the same number
    tid = next_ticket_id(created[:4])
    db.execute("INSERT INTO support_tickets VALUES(?,?,?,?,?,?,?,?,?,'Open',NULL)",
               (tid, customer_id, category, subject, description, priority, assigned_to, created_by, created))
    fr_due, res_due = sla.due_dates(con, priority, created)
    db.execute("INSERT INTO sla_records(ticket_id,first_response_due,resolution_due) VALUES(?,?,?)",
               (tid, fr_due, res_due))
    if complaint:
        db.execute("INSERT INTO complaints(ticket_id,received_channel,desired_outcome) VALUES(?,?,?)",
                   (tid, complaint["channel"], complaint["outcome"]))
    audit("CREATE", "ticket", tid, {"priority": priority, "category": category, "complaint": bool(complaint)})
    return tid


def record_first_response(ticket_id):
    db.execute("UPDATE sla_records SET first_response_at=? WHERE ticket_id=? AND first_response_at IS NULL",
               (ts(now()), ticket_id))


def change_status(ticket, new_status, actor_id, notes=""):
    """Validate and apply a status change. Raises ValueError. Caller commits."""
    tid, old = ticket["ticket_id"], ticket["status"]
    if new_status not in TRANSITIONS[old]:
        raise ValueError(f"A ticket cannot move from {old} to {new_status}.")
    notes = notes.strip()
    if new_status == "Resolved" and len(notes) < 10:
        raise ValueError("Resolution notes (at least 10 characters) are required.")
    if new_status == "Escalated" and len(notes) < 5:
        raise ValueError("Give an escalation reason.")
    at = ts(now())
    db.execute("UPDATE support_tickets SET status=? WHERE ticket_id=?", (new_status, tid))
    if new_status == "Resolved":
        db.execute("INSERT INTO resolutions(ticket_id,resolved_by,resolved_at,resolution_notes) VALUES(?,?,?,?)",
                   (tid, actor_id, at, notes))
        record_first_response(tid)
    elif new_status == "Escalated":
        db.execute("UPDATE sla_records SET escalated_at=COALESCE(escalated_at,?), escalation_reason=? "
                   "WHERE ticket_id=?", (at, notes, tid))
    elif old == "Resolved" and new_status == "In Progress":
        db.execute("UPDATE resolutions SET reopened=1 WHERE ticket_id=?", (tid,))
    audit("STATUS", "ticket", tid, {"from": old, "to": new_status, "notes": notes})


TICKET_SQL = """
SELECT t.*, c.full_name AS customer_name, c.state, a.full_name AS associate_name,
       s.first_response_due, s.resolution_due, s.first_response_at, s.escalated_at, s.escalation_reason,
       r.resolved_at, r.resolution_notes, cp.complaint_id, cp.received_channel, cp.desired_outcome, cp.root_cause
FROM support_tickets t
JOIN customers c ON c.customer_id=t.customer_id
JOIN associates a ON a.associate_id=t.assigned_to
JOIN sla_records s ON s.ticket_id=t.ticket_id
LEFT JOIN resolutions r ON r.resolution_id=(SELECT MAX(resolution_id) FROM resolutions
                                            WHERE ticket_id=t.ticket_id AND reopened=0)
LEFT JOIN complaints cp ON cp.ticket_id=t.ticket_id
"""
