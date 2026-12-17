"""Module 7 and section 8: dashboard, reports, exports, scenarios."""
import re

from flask import Blueprint, Response, abort, g, jsonify, redirect, render_template, request, url_for

from .. import analytics, db, exports, sla
from ..auth import login_required
from ..util import CATEGORIES, PRIORITIES, STATES, audit, now, ts

bp = Blueprint("insights", __name__)
MANAGERS = ("Admin", "Supervisor")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# Fixed table/column lists: no user input ever reaches these queries.
DATASETS = {
    "customers": "SELECT * FROM customers ORDER BY customer_id",
    "tickets": "SELECT * FROM support_tickets ORDER BY ticket_id",
    "interactions": "SELECT * FROM customer_interactions ORDER BY interaction_id",
    "followups": "SELECT * FROM follow_ups ORDER BY followup_id",
    "feedback": "SELECT * FROM customer_feedback ORDER BY feedback_id",
}


def filters_from_request():
    a = request.args
    month = lambda k: a.get(k, "") if re.fullmatch(r"\d{4}-\d{2}", a.get(k, "")) else ""
    pick = lambda k, allowed: a.get(k, "") if a.get(k) in allowed else ""
    associate = a.get("associate", "")
    return {"start": month("start"), "end": month("end"), "state": pick("state", STATES),
            "category": pick("category", CATEGORIES), "priority": pick("priority", PRIORITIES),
            "associate": associate if associate.isdigit() else ""}


@bp.route("/")
@login_required
def dashboard():
    sla.run_escalations()
    db.commit()
    overdue = db.query("SELECT COUNT(*) n FROM follow_ups WHERE status='Pending' AND scheduled_at<?",
                       (ts(now()),), one=True)["n"]
    breached = db.query("SELECT COUNT(*) n FROM support_tickets t JOIN sla_records s USING(ticket_id) "
                        "WHERE t.status NOT IN ('Resolved','Closed') AND s.resolution_due<?", (ts(now()),), one=True)["n"]
    return render_template("dashboard.html", overdue=overdue, breached=breached, as_of=ts(now()),
                           associates=db.query("SELECT associate_id, full_name FROM associates "
                                               "WHERE role<>'Admin' ORDER BY full_name"))


@bp.route("/api/dashboard")
@login_required
def dashboard_data():
    own = g.user["associate_id"] if g.user["role"] == "Associate" else None
    f = filters_from_request()
    if own:
        f["associate"] = str(own) if f["associate"] else ""
    return jsonify(analytics.dashboard(f, own))


@bp.route("/reports")
@login_required(roles=MANAGERS)
def reports():
    key = request.args.get("key", "complaints")
    if key not in analytics.REPORTS:
        abort(404)
    return render_template("reports.html", report=analytics.build_report(key), reports=analytics.REPORTS,
                           datasets=DATASETS)


@bp.route("/reports/export/<key>.<fmt>")
@login_required(roles=MANAGERS)
def export_report(key, fmt):
    if fmt not in ("xlsx", "pdf") or (key != "all" and key not in analytics.REPORTS):
        abort(404)
    reps = [analytics.build_report(k) for k in (analytics.REPORTS if key == "all" else [key])]
    body = exports.to_xlsx(reps) if fmt == "xlsx" else exports.to_pdf(reps)
    audit("EXPORT", "report", key, fmt)
    db.commit()
    return Response(body, mimetype=XLSX if fmt == "xlsx" else "application/pdf",
                    headers={"Content-Disposition": f"attachment; filename=crm_{key}_report.{fmt}"})


@bp.route("/export/<name>.<fmt>")
@login_required(roles=MANAGERS)
def export_data(name, fmt):
    if name not in DATASETS or fmt not in ("csv", "xlsx"):
        abort(404)
    rows = db.query(DATASETS[name])
    cols = list(rows[0].keys()) if rows else []
    if fmt == "csv":
        body, mime = exports.to_csv(rows, cols), "text/csv"
    else:
        import pandas as pd
        rep = {"key": name, "title": name.title() + " export", "generated": ts(now()), "summary": [],
               "tables": [("Data", pd.DataFrame([dict(r) for r in rows], columns=cols))],
               "insights": [], "recommendations": []}
        body, mime = exports.to_xlsx([rep]), XLSX
    audit("EXPORT", "dataset", name, fmt)
    db.commit()
    return Response(body, mimetype=mime, headers={"Content-Disposition": f"attachment; filename={name}.{fmt}"})


@bp.route("/scenarios")
@login_required
def scenarios():
    rows = db.query("SELECT t.ticket_id, t.scenario, t.priority, t.status, c.full_name, c.state FROM "
                    "support_tickets t JOIN customers c USING(customer_id) WHERE scenario IS NOT NULL "
                    "ORDER BY scenario")
    return render_template("scenarios.html", rows=rows)
