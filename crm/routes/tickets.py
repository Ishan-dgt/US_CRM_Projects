"""Modules 3 and 5: complaints, tickets, SLA tracking and escalation."""
from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from .. import db, services, sla
from ..auth import can_edit_ticket, login_required
from ..util import CATEGORIES, CHANNELS, PRIORITIES, audit

bp = Blueprint("tickets", __name__, url_prefix="/tickets")
PER_PAGE = 20


def get_ticket(tid):
    return db.query(services.TICKET_SQL + " WHERE t.ticket_id=?", (tid,), one=True) or abort(404)


def associates():
    return db.query("SELECT associate_id, full_name FROM associates WHERE active=1 ORDER BY full_name")


@bp.route("/")
@login_required
def index():
    sla.run_escalations()
    db.commit()
    f = {k: request.args.get(k, "").strip() for k in
         ("q", "status", "priority", "category", "assigned", "sla", "kind")}
    where, params = ["1=1"], []
    if f["q"]:
        where.append("(t.ticket_id LIKE ? OR c.full_name LIKE ? OR t.customer_id LIKE ?)")
        params += [f"%{f['q']}%"] * 3
    for key, col in (("priority", "t.priority"), ("category", "t.category"), ("assigned", "t.assigned_to")):
        if f[key]:
            where.append(f"{col}=?")
            params.append(f[key])
    if f["status"] == "Unresolved":
        where.append("t.status NOT IN ('Resolved','Closed')")
    elif f["status"]:
        where.append("t.status=?")
        params.append(f["status"])
    if f["kind"] == "complaint":
        where.append("cp.complaint_id IS NOT NULL")
    elif f["kind"] == "escalated":
        where.append("s.escalated_at IS NOT NULL")
    rows = [(r, sla.state_of(r)) for r in db.query(
        services.TICKET_SQL + " WHERE " + " AND ".join(where) + " ORDER BY t.created_at DESC", params)]
    if f["sla"]:
        rows = [x for x in rows if x[1]["label"] == f["sla"]]
    page = max(request.args.get("page", 1, type=int), 1)
    total = len(rows)
    return render_template("tickets.html", rows=rows[(page - 1) * PER_PAGE: page * PER_PAGE], f=f, total=total,
                           page=page, pages=max((total + PER_PAGE - 1) // PER_PAGE, 1), associates=associates())


@bp.route("/suggest-priority")
@login_required
def suggest_priority():
    return jsonify(priority=services.classify_priority(request.args.get("category", ""),
                                                       request.args.get("text", "")))


@bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    v = request.form if request.method == "POST" else request.args
    if request.method == "POST":
        errors = []
        customer = db.query("SELECT * FROM customers WHERE customer_id=? AND anonymized=0",
                            (v.get("customer_id", "").strip().upper(),), one=True)
        subject, description = v.get("subject", "").strip(), v.get("description", "").strip()
        category = v.get("category")
        if not customer:
            errors.append("Customer ID not found.")
        if category not in CATEGORIES:
            errors.append("Select a category.")
        if not 5 <= len(subject) <= 120:
            errors.append("Subject must be 5-120 characters.")
        if len(description) < 15:
            errors.append("Describe the issue in at least 15 characters.")
        priority = v.get("priority") or services.classify_priority(category, f"{subject} {description}")
        if priority not in PRIORITIES:
            errors.append("Invalid priority.")
        assigned = g.user["associate_id"]
        if g.user["role"] != "Associate" and v.get("assigned_to"):
            assigned = int(v["assigned_to"]) if v["assigned_to"] in {str(a["associate_id"]) for a in associates()} else 0
            if not assigned:
                errors.append("Invalid associate.")
        complaint = None
        if v.get("is_complaint"):
            complaint = {"channel": v.get("received_channel"), "outcome": v.get("desired_outcome", "").strip()}
            if complaint["channel"] not in CHANNELS or not complaint["outcome"]:
                errors.append("A complaint needs the channel received and the outcome the customer wants.")
        if not errors:
            tid = services.create_ticket(customer["customer_id"], category, subject, description, priority,
                                         assigned, g.user["associate_id"], complaint)
            db.commit()
            flash(f"Ticket {tid} created with {priority} priority.", "ok")
            return redirect(url_for("tickets.detail", tid=tid))
        for e in errors:
            flash(e, "error")
    return render_template("ticket_form.html", v=v, associates=associates())


@bp.route("/<tid>")
@login_required
def detail(tid):
    sla.run_escalations()
    db.commit()
    t = get_ticket(tid)
    return render_template(
        "ticket_detail.html", t=t, sla=sla.state_of(t), associates=associates(), editable=can_edit_ticket(t),
        next_statuses=services.TRANSITIONS[t["status"]],
        interactions=db.query("SELECT i.*, a.full_name who FROM customer_interactions i JOIN associates a "
                              "USING(associate_id) WHERE ticket_id=? ORDER BY occurred_at", (tid,)),
        followups=db.query("SELECT * FROM follow_ups WHERE ticket_id=? ORDER BY scheduled_at", (tid,)),
        feedback=db.query("SELECT * FROM customer_feedback WHERE ticket_id=?", (tid,), one=True),
        history=db.query("SELECT l.*, a.full_name who FROM audit_log l LEFT JOIN associates a USING(associate_id) "
                         "WHERE entity='ticket' AND entity_id=? ORDER BY audit_id", (tid,)))


@bp.route("/<tid>/status", methods=["POST"])
@login_required
def status(tid):
    t = get_ticket(tid)
    if not can_edit_ticket(t):
        abort(403)
    try:
        services.change_status(t, request.form.get("status", ""), g.user["associate_id"],
                               request.form.get("notes", ""))
        db.commit()
        flash("Status updated.", "ok")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("tickets.detail", tid=tid))


@bp.route("/<tid>/assign", methods=["POST"])
@login_required(roles=("Admin", "Supervisor"))
def assign(tid):
    t = get_ticket(tid)
    new_id = request.form.get("assigned_to", "")
    priority = request.form.get("priority", "")
    if new_id not in {str(a["associate_id"]) for a in associates()} or priority not in PRIORITIES:
        abort(400)
    db.execute("UPDATE support_tickets SET assigned_to=?, priority=? WHERE ticket_id=?", (new_id, priority, tid))
    if priority != t["priority"]:  # targets are recalculated from the original creation time
        fr, res = sla.due_dates(db.get_db(), priority, t["created_at"])
        db.execute("UPDATE sla_records SET first_response_due=?, resolution_due=? WHERE ticket_id=?",
                   (fr, res, tid))
    audit("REASSIGN", "ticket", tid, {"assigned": [t["assigned_to"], int(new_id)],
                                      "priority": [t["priority"], priority]})
    db.commit()
    flash("Ticket updated.", "ok")
    return redirect(url_for("tickets.detail", tid=tid))


@bp.route("/<tid>/root-cause", methods=["POST"])
@login_required
def root_cause(tid):
    t = get_ticket(tid)
    if not can_edit_ticket(t) or not t["complaint_id"]:
        abort(403)
    text = request.form.get("root_cause", "").strip()[:200]
    db.execute("UPDATE complaints SET root_cause=? WHERE ticket_id=?", (text or None, tid))
    audit("ROOT_CAUSE", "ticket", tid, text)
    db.commit()
    return redirect(url_for("tickets.detail", tid=tid))
