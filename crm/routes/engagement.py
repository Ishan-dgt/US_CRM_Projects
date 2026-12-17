"""Modules 2, 4 and 6: interactions, follow-ups, feedback."""
from datetime import datetime, time, timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import db, services
from ..auth import login_required
from ..util import (CHANNELS, FEEDBACK_CATEGORIES, INQUIRY_TYPES, audit, local_time, now, parse, ts)

bp = Blueprint("engagement", __name__)


def find_customer(cid):
    return db.query("SELECT * FROM customers WHERE customer_id=? AND anonymized=0",
                    ((cid or "").strip().upper(),), one=True)


def ticket_of(tid, cid):
    """Return the ticket ID if it belongs to the customer, '' if none given, None if invalid."""
    tid = (tid or "").strip().upper()
    if not tid:
        return ""
    ok = db.query("SELECT 1 FROM support_tickets WHERE ticket_id=? AND customer_id=?", (tid, cid), one=True)
    return tid if ok else None


@bp.route("/interactions")
@login_required
def interactions():
    f = {k: request.args.get(k, "").strip() for k in ("q", "channel", "inquiry_type")}
    where, params = ["1=1"], []
    if f["q"]:
        where.append("(c.full_name LIKE ? OR i.customer_id LIKE ? OR i.summary LIKE ?)")
        params += [f"%{f['q']}%"] * 3
    for col in ("channel", "inquiry_type"):
        if f[col]:
            where.append(f"i.{col}=?")
            params.append(f[col])
    rows = db.query("SELECT i.*, c.full_name customer_name, a.full_name who FROM customer_interactions i "
                    "JOIN customers c USING(customer_id) JOIN associates a USING(associate_id) "
                    f"WHERE {' AND '.join(where)} ORDER BY occurred_at DESC LIMIT 100", params)
    return render_template("interactions.html", rows=rows, f=f)


@bp.route("/interactions/new", methods=["GET", "POST"])
@login_required
def new_interaction():
    v = request.form if request.method == "POST" else request.args
    if request.method == "POST":
        c = find_customer(v.get("customer_id"))
        summary = v.get("summary", "").strip()
        tid = ticket_of(v.get("ticket_id"), c["customer_id"]) if c else None
        errors = []
        if not c:
            errors.append("Customer ID not found.")
        elif tid is None:
            errors.append("That ticket does not belong to this customer.")
        if v.get("channel") not in CHANNELS or v.get("direction") not in ("Inbound", "Outbound") \
                or v.get("inquiry_type") not in INQUIRY_TYPES:
            errors.append("Choose channel, direction and inquiry type.")
        if len(summary) < 10:
            errors.append("Summary must be at least 10 characters.")
        if not errors:
            db.execute("INSERT INTO customer_interactions(customer_id,ticket_id,associate_id,occurred_at,channel,"
                       "direction,inquiry_type,summary,next_action) VALUES(?,?,?,?,?,?,?,?,?)",
                       (c["customer_id"], tid or None, g.user["associate_id"], ts(now()), v["channel"],
                        v["direction"], v["inquiry_type"], summary, v.get("next_action", "").strip() or None))
            if tid and v["direction"] == "Outbound":
                services.record_first_response(tid)
            db.commit()
            flash("Interaction recorded.", "ok")
            return redirect(url_for("tickets.detail", tid=tid) if tid
                            else url_for("customers.detail", cid=c["customer_id"]))
        for e in errors:
            flash(e, "error")
    return render_template("interaction_form.html", v=v)


@bp.route("/followups")
@login_required
def followups():
    view = request.args.get("view", "today")
    day = request.args.get("date") or ts(now())[:10]
    try:
        datetime.strptime(day, "%Y-%m-%d")
    except ValueError:
        day = ts(now())[:10]
    where, params = {
        "today": ("substr(f.scheduled_at,1,10)=?", [day]),
        "overdue": ("f.status='Pending' AND f.scheduled_at<?", [ts(now())]),
        "pending": ("f.status='Pending'", []),
        "history": ("f.status<>'Pending'", []),
    }.get(view, ("1=1", []))
    if request.args.get("mine"):
        where += " AND f.associate_id=?"
        params.append(g.user["associate_id"])
    order = "DESC" if view == "history" else "ASC"
    rows = db.query("SELECT f.*, c.full_name customer_name, c.phone, c.state, a.full_name who FROM follow_ups f "
                    "JOIN customers c USING(customer_id) JOIN associates a USING(associate_id) "
                    f"WHERE {where} ORDER BY f.scheduled_at {order} LIMIT 200", params)
    items = [(r, local_time(parse(r["scheduled_at"]), r["state"]).strftime("%I:%M %p")) for r in rows]
    return render_template("followups.html", items=items, view=view, day=day, now_ts=ts(now()))


def contact_block(customer, method, when_central):
    """Company contact policy (TCPA-conscious). Returns an error message or None."""
    if method == "Email":
        return None
    if customer["do_not_call"] or not customer["phone_consent"]:
        return "This customer has not consented to phone/SMS contact. Use email."
    local = local_time(when_central, customer["state"])
    if not time(8) <= local.time() <= time(21):
        return (f"{local.strftime('%I:%M %p')} is outside 8:00 AM-9:00 PM in the customer's "
                f"local time ({customer['state']}).")
    return None


@bp.route("/followups/new", methods=["GET", "POST"])
@login_required
def new_followup():
    v = request.form if request.method == "POST" else request.args
    if request.method == "POST":
        c = find_customer(v.get("customer_id"))
        tid = ticket_of(v.get("ticket_id"), c["customer_id"]) if c else None
        errors, when = [], None
        try:
            when = datetime.strptime(v.get("scheduled_at", ""), "%Y-%m-%dT%H:%M")
        except ValueError:
            errors.append("Choose a date and time.")
        if not c:
            errors.append("Customer ID not found.")
        elif tid is None:
            errors.append("That ticket does not belong to this customer.")
        if v.get("method") not in ("Phone", "Email", "SMS"):
            errors.append("Choose a contact method.")
        if len(v.get("purpose", "").strip()) < 5:
            errors.append("State the purpose of the follow-up.")
        if when and when < now() - timedelta(minutes=1):
            errors.append("A follow-up cannot be scheduled in the past.")
        if c and when and not errors:
            blocked = contact_block(c, v["method"], when)
            if blocked:
                errors.append(blocked)
        if not errors:
            cur = db.execute("INSERT INTO follow_ups(customer_id,ticket_id,associate_id,scheduled_at,method,purpose,"
                             "status) VALUES(?,?,?,?,?,?,'Pending')",
                             (c["customer_id"], tid or None, g.user["associate_id"], ts(when), v["method"],
                              v["purpose"].strip()))
            audit("CREATE", "followup", cur.lastrowid, {"customer": c["customer_id"]})
            db.commit()
            flash("Follow-up scheduled.", "ok")
            return redirect(url_for("engagement.followups", view="pending"))
        for e in errors:
            flash(e, "error")
    return render_template("followup_form.html", v=v)


@bp.route("/followups/<int:fid>/close", methods=["POST"])
@login_required
def close_followup(fid):
    row = db.query("SELECT * FROM follow_ups WHERE followup_id=? AND status='Pending'", (fid,), one=True) or abort(404)
    if g.user["role"] == "Associate" and row["associate_id"] != g.user["associate_id"]:
        abort(403)
    action = request.form.get("action")
    response = request.form.get("customer_response", "").strip()
    if action not in ("Completed", "Cancelled") or len(response) < 3:
        flash("Record the customer's response (or the cancellation reason).", "error")
    else:
        db.execute("UPDATE follow_ups SET status=?, completed_at=?, customer_response=? WHERE followup_id=?",
                   (action, ts(now()), response, fid))
        audit(action.upper(), "followup", fid)
        db.commit()
        flash(f"Follow-up {action.lower()}.", "ok")
    return redirect(url_for("engagement.followups", view="pending"))


@bp.route("/feedback")
@login_required
def feedback():
    only_negative = bool(request.args.get("negative"))
    rows = db.query("SELECT f.*, c.full_name customer_name FROM customer_feedback f JOIN customers c "
                    "USING(customer_id) " + ("WHERE rating<=2 " if only_negative else "") +
                    "ORDER BY submitted_at DESC")
    return render_template("feedback.html", rows=rows, negative=only_negative)


@bp.route("/feedback/new/<tid>", methods=["GET", "POST"])
@login_required
def new_feedback(tid):
    t = db.query(services.TICKET_SQL + " WHERE t.ticket_id=?", (tid,), one=True) or abort(404)
    if t["status"] not in ("Resolved", "Closed"):
        abort(403, "Feedback is collected only after resolution.")
    if db.query("SELECT 1 FROM customer_feedback WHERE ticket_id=?", (tid,), one=True):
        abort(403, "Feedback for this ticket was already recorded.")
    if request.method == "POST":
        rating = request.form.get("rating", type=int)
        nps = request.form.get("nps", type=int)
        category = request.form.get("category")
        if rating not in range(1, 6) or nps not in range(0, 11) or category not in FEEDBACK_CATEGORIES:
            flash("Give a rating (1-5), an NPS score (0-10) and a category.", "error")
        else:
            db.execute("INSERT INTO customer_feedback(customer_id,ticket_id,rating,nps,category,comments,"
                       "submitted_at) VALUES(?,?,?,?,?,?,?)",
                       (t["customer_id"], tid, rating, nps, category,
                        request.form.get("comments", "").strip() or None, ts(now())))
            if rating <= 2:  # negative feedback opens a recovery callback automatically
                db.execute("INSERT INTO follow_ups(customer_id,ticket_id,associate_id,scheduled_at,method,purpose,"
                           "status) VALUES(?,?,?,?,'Email',?,'Pending')",
                           (t["customer_id"], tid, t["assigned_to"], ts(now() + timedelta(hours=24)),
                            "Service recovery: respond to negative feedback"))
                flash("Negative feedback: a recovery follow-up was scheduled.", "ok")
            audit("FEEDBACK", "ticket", tid, {"rating": rating, "nps": nps})
            db.commit()
            flash("Feedback saved.", "ok")
            return redirect(url_for("tickets.detail", tid=tid))
    return render_template("feedback_form.html", t=t)
