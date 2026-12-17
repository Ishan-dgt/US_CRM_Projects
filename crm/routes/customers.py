"""Module 1: customer profiles, search, timeline, privacy requests."""
import json

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, url_for

from .. import db, services, validators
from ..auth import login_required
from ..util import audit, now, ts

bp = Blueprint("customers", __name__, url_prefix="/customers")
PER_PAGE = 20


def get_customer(cid):
    return db.query("SELECT * FROM customers WHERE customer_id=?", (cid,), one=True) or abort(404)


@bp.route("/")
@login_required
def index():
    f = {k: request.args.get(k, "").strip() for k in ("q", "state", "account_type", "status")}
    where, params = ["1=1"], []
    if f["q"]:
        where.append("(customer_id LIKE ? OR full_name LIKE ? OR email LIKE ? OR phone LIKE ? OR zip_code LIKE ?)")
        params += [f"%{f['q']}%"] * 5
    for col in ("state", "account_type", "status"):
        if f[col]:
            where.append(f"{col}=?")
            params.append(f[col])
    cond = " AND ".join(where)
    total = db.query(f"SELECT COUNT(*) n FROM customers WHERE {cond}", params, one=True)["n"]
    page = max(request.args.get("page", 1, type=int), 1)
    rows = db.query(f"SELECT * FROM customers WHERE {cond} ORDER BY customer_id LIMIT ? OFFSET ?",
                    params + [PER_PAGE, (page - 1) * PER_PAGE])
    return render_template("customers.html", rows=rows, f=f, total=total, page=page,
                           pages=max((total + PER_PAGE - 1) // PER_PAGE, 1))


@bp.route("/new", methods=["GET", "POST"])
@bp.route("/<cid>/edit", methods=["GET", "POST"])
@login_required
def form(cid=None):
    old = get_customer(cid) if cid else None
    if old and old["anonymized"]:
        abort(403, "Anonymized records cannot be edited.")
    data, warnings = dict(old) if old else {"phone_consent": 1, "status": "Active"}, []
    if request.method == "POST":
        data, errors = validators.clean_customer(request.form)
        if not errors:
            blocking, possible = validators.find_duplicates(data, cid)
            if blocking:
                errors += [f"Duplicate: {d['customer_id']} ({d['full_name']}) already uses this email or phone."
                           for d in blocking]
            elif possible and not request.form.get("confirm_duplicate"):
                warnings = possible
        for e in errors:
            flash(e, "error")
        if not errors and not warnings:
            cols = list(data)
            if old:
                changed = {k: [old[k], data[k]] for k in cols if str(old[k]) != str(data[k])}
                db.execute(f"UPDATE customers SET {','.join(c + '=?' for c in cols)} WHERE customer_id=?",
                           [data[c] for c in cols] + [cid])
                audit("UPDATE", "customer", cid, {"changed": changed})
            else:
                cid = services.next_customer_id()
                data.update(customer_id=cid, registration_date=ts(now())[:10])
                db.execute(f"INSERT INTO customers({','.join(data)}) VALUES({','.join('?' * len(data))})",
                           list(data.values()))
                audit("CREATE", "customer", cid)
            db.commit()
            flash("Customer saved.", "ok")
            return redirect(url_for("customers.detail", cid=cid))
    return render_template("customer_form.html", c=data, cid=cid, warnings=warnings)


def timeline(cid):
    events = []
    for r in db.query("SELECT i.*, a.full_name who FROM customer_interactions i JOIN associates a "
                      "USING(associate_id) WHERE customer_id=?", (cid,)):
        events.append((r["occurred_at"], "interaction", f"{r['direction']} {r['channel']} - {r['inquiry_type']}",
                       r["summary"] + (f"  Next: {r['next_action']}" if r["next_action"] else ""), r["who"],
                       r["ticket_id"]))
    for r in db.query("SELECT t.*, a.full_name who FROM support_tickets t JOIN associates a "
                      "ON a.associate_id=t.created_by WHERE customer_id=?", (cid,)):
        events.append((r["created_at"], "ticket", f"Ticket opened - {r['category']} ({r['priority']})",
                       r["subject"], r["who"], r["ticket_id"]))
    for r in db.query("SELECT r.*, a.full_name who FROM resolutions r JOIN support_tickets t USING(ticket_id) "
                      "JOIN associates a ON a.associate_id=r.resolved_by WHERE t.customer_id=?", (cid,)):
        events.append((r["resolved_at"], "resolution", "Ticket resolved", r["resolution_notes"], r["who"],
                       r["ticket_id"]))
    for r in db.query("SELECT f.*, a.full_name who FROM follow_ups f JOIN associates a USING(associate_id) "
                      "WHERE customer_id=?", (cid,)):
        events.append((r["completed_at"] or r["scheduled_at"], "followup",
                       f"{r['method']} follow-up - {r['status']}",
                       r["purpose"] + (f"  Response: {r['customer_response']}" if r["customer_response"] else ""),
                       r["who"], r["ticket_id"]))
    for r in db.query("SELECT * FROM customer_feedback WHERE customer_id=?", (cid,)):
        events.append((r["submitted_at"], "feedback", f"Feedback: {r['rating']}/5, NPS {r['nps']}",
                       r["comments"] or "", "Customer", r["ticket_id"]))
    return sorted(events, key=lambda e: e[0], reverse=True)


@bp.route("/<cid>")
@login_required
def detail(cid):
    return render_template("customer_detail.html", c=get_customer(cid), events=timeline(cid))


@bp.route("/<cid>/privacy-export")
@login_required(roles=("Admin", "Supervisor"))
def privacy_export(cid):
    """Data-access request: everything held about one customer, as JSON."""
    customer = dict(get_customer(cid))
    bundle = {"customer": customer}
    for name, table in (("tickets", "support_tickets"), ("interactions", "customer_interactions"),
                        ("follow_ups", "follow_ups"), ("feedback", "customer_feedback")):
        bundle[name] = [dict(r) for r in db.query(f"SELECT * FROM {table} WHERE customer_id=?", (cid,))]
    for name, table in (("complaints", "complaints"), ("resolutions", "resolutions"), ("sla_records", "sla_records")):
        bundle[name] = [dict(r) for r in db.query(
            f"SELECT x.* FROM {table} x JOIN support_tickets t USING(ticket_id) WHERE t.customer_id=?", (cid,))]
    audit("PRIVACY_EXPORT", "customer", cid)
    db.commit()
    return Response(json.dumps(bundle, indent=2), mimetype="application/json",
                    headers={"Content-Disposition": f"attachment; filename={cid}_data.json"})


@bp.route("/<cid>/anonymize", methods=["POST"])
@login_required(roles=("Admin",))
def anonymize(cid):
    """Deletion request: remove identifiers and free text, keep non-identifying statistics."""
    get_customer(cid)
    if request.form.get("confirm") != cid:
        flash("Type the customer ID exactly to confirm anonymization.", "error")
        return redirect(url_for("customers.detail", cid=cid))
    n = cid[4:]
    db.execute("UPDATE customers SET full_name='Anonymized Customer', email=?, phone=?, street='Removed', "
               "city='Removed', zip_code='00000', status='Cancelled', phone_consent=0, do_not_call=1, "
               "anonymized=1 WHERE customer_id=?", (f"removed-{n}@example.invalid", f"removed-{n}", cid))
    gone = "[removed at customer request]"
    mine = "(SELECT ticket_id FROM support_tickets WHERE customer_id=?)"
    for sql in (f"UPDATE support_tickets SET subject='{gone}', description='{gone}' WHERE customer_id=?",
                f"UPDATE customer_interactions SET summary='{gone}', next_action=NULL WHERE customer_id=?",
                f"UPDATE follow_ups SET purpose='{gone}', customer_response=NULL WHERE customer_id=?",
                "UPDATE follow_ups SET status='Cancelled' WHERE status='Pending' AND customer_id=?",
                "UPDATE customer_feedback SET comments=NULL WHERE customer_id=?",
                f"UPDATE resolutions SET resolution_notes='{gone}' WHERE ticket_id IN {mine}",
                f"UPDATE complaints SET desired_outcome='{gone}', root_cause=NULL WHERE ticket_id IN {mine}",
                f"UPDATE sla_records SET escalation_reason=NULL WHERE ticket_id IN {mine}",
                # earlier audit entries may quote old names, notes or addresses
                f"UPDATE audit_log SET details=NULL WHERE entity_id=? OR entity_id IN {mine}"):
        db.execute(sql, (cid,) * sql.count("?"))
    audit("ANONYMIZE", "customer", cid)
    db.commit()
    flash("Customer anonymized.", "ok")
    return redirect(url_for("customers.detail", cid=cid))
