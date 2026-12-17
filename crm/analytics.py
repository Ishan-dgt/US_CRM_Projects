"""Pandas analytics: dashboard KPIs and the eight business reports. Every figure and insight is
computed from the database at request time."""
from datetime import timedelta

import pandas as pd

from . import db, services, sla
from .util import now, parse, ts

DONE = ["Resolved", "Closed"]


def frame(sql):
    return pd.read_sql_query(sql, db.get_db())


def pct(part, whole):
    return round(float(100 * part / whole), 1) if whole else None


def mean(series, digits=1):
    value = series.mean()
    return None if pd.isna(value) else round(float(value), digits)


def nps_of(scores):
    if not len(scores):
        return None
    return round(float(100 * ((scores >= 9).sum() - (scores <= 6).sum()) / len(scores)), 1)


def hours_between(df, start, end):
    return (pd.to_datetime(df[end]) - pd.to_datetime(df[start])).dt.total_seconds() / 3600


def load(filters=None):
    """Return tickets, customers, follow-ups and feedback frames with filters applied."""
    f = filters or {}
    at = ts(now())
    t = frame(services.TICKET_SQL)
    c = frame("SELECT * FROM customers")
    fu = frame("SELECT f.*, c.state FROM follow_ups f JOIN customers c USING(customer_id)")
    fb = frame("SELECT f.*, c.state, COALESCE(t.assigned_to, i.associate_id) AS associate_id, t.category AS "
               "ticket_category, t.priority FROM customer_feedback f JOIN customers c USING(customer_id) "
               "LEFT JOIN support_tickets t ON t.ticket_id=f.ticket_id "
               "LEFT JOIN customer_interactions i ON i.interaction_id=f.interaction_id")
    t["month"] = t.created_at.str[:7]
    t["done"] = t.status.isin(DONE)
    t["is_complaint"] = t.complaint_id.notna()
    t["resolution_hours"] = hours_between(t, "created_at", "resolved_at")
    t["response_hours"] = hours_between(t, "created_at", "first_response_at")
    states = [sla.state_of(r, at) for r in t[["created_at", "first_response_due", "first_response_at",
              "resolution_due", "resolved_at"]].astype(object).where(lambda x: x.notna(), None).to_dict("records")]
    t["sla_resolution"] = [s["resolution"] for s in states]
    t["sla_response"] = [s["first_response"] for s in states]
    t["sla_label"] = [s["label"] for s in states]
    fb["month"] = fb.submitted_at.str[:7]
    fu["month"] = fu.scheduled_at.str[:7]

    if f.get("state"):
        t, c, fu, fb = (x[x.state == f["state"]] for x in (t, c, fu, fb))
    if f.get("associate"):
        a = int(f["associate"])
        t, fu, fb = t[t.assigned_to == a], fu[fu.associate_id == a], fb[fb.associate_id == a]
    for key in ("category", "priority"):
        if f.get(key):
            t = t[t[key] == f[key]]
            fu = fu[fu.ticket_id.isin(t.ticket_id)]
            fb = fb[fb.ticket_id.isin(t.ticket_id)]
    if f.get("start"):
        t, fb, fu = t[t.month >= f["start"]], fb[fb.month >= f["start"]], fu[fu.month >= f["start"]]
    if f.get("end"):
        t, fb, fu = t[t.month <= f["end"]], fb[fb.month <= f["end"]], fu[fu.month <= f["end"]]
    return t, c, fu, fb


def compliance(t, column):
    decided = t[t[column].isin(["Met", "Breached"])]
    return pct((decided[column] == "Met").sum(), len(decided))


def followup_rate(fu):
    due = fu[(fu.status != "Cancelled") & (fu.scheduled_at <= ts(now()))]
    return pct((due.status == "Completed").sum(), len(due))


def kpis(t, c, fu, fb):
    complaints = t[t.is_complaint]
    return {
        "customers": int(len(c)), "tickets": int(len(t)),
        "open": int((~t.done).sum()), "resolved": int(t.done.sum()),
        "pending_complaints": int((~complaints.done).sum()),
        "avg_resolution_h": mean(t.resolution_hours), "avg_response_h": mean(t.response_hours),
        "sla_resolution": compliance(t, "sla_resolution"), "sla_response": compliance(t, "sla_response"),
        "csat": pct((fb.rating >= 4).sum(), len(fb)), "avg_rating": mean(fb.rating, 2), "nps": nps_of(fb.nps),
        "escalated_complaints": int(complaints.escalated_at.notna().sum()),
        "followup_rate": followup_rate(fu),
    }


def month_comparison(filters):
    """Month-to-date against the same number of days of the previous month."""
    base = {k: v for k, v in filters.items() if k not in ("start", "end")}
    t, _, _, fb = load(base)
    today = now()
    prev_end = today.replace(day=1) - timedelta(days=1)
    out = {}
    for name, ref in (("current", today), ("previous", prev_end)):
        lo = ref.strftime("%Y-%m-01")
        hi = f"{ref.strftime('%Y-%m')}-{min(today.day, ref.day):02d} 23:59:59"
        tm = t[(t.created_at >= lo) & (t.created_at <= hi)]
        fm = fb[(fb.submitted_at >= lo) & (fb.submitted_at <= hi)]
        out[name] = {"label": ref.strftime("%b %Y"), "Tickets": int(len(tm)),
                     "Complaints": int(tm.is_complaint.sum()),
                     "Resolution SLA %": compliance(tm, "sla_resolution"),
                     "CSAT %": pct((fm.rating >= 4).sum(), len(fm))}
    return out


def associate_table(t, fu, fb):
    names = frame("SELECT associate_id, full_name, role FROM associates WHERE role<>'Admin'")
    interactions = frame("SELECT associate_id FROM customer_interactions").associate_id.value_counts()
    rows = []
    for a in names.itertuples():
        mine, f_mine, b_mine = t[t.assigned_to == a.associate_id], fu[fu.associate_id == a.associate_id], \
            fb[fb.associate_id == a.associate_id]
        if not len(mine) and a.role != "Associate":
            continue
        rows.append({"associate_id": a.associate_id, "Associate": a.full_name, "Assigned": len(mine),
                     "Resolved": int(mine.done.sum()), "Open": int((~mine.done).sum()),
                     "Avg resolution (h)": mean(mine.resolution_hours),
                     "SLA %": compliance(mine, "sla_resolution"), "Avg rating": mean(b_mine.rating, 2),
                     "Follow-up %": followup_rate(f_mine),
                     "Interactions (all time)": int(interactions.get(a.associate_id, 0))})
    return pd.DataFrame(rows, columns=["associate_id", "Associate", "Assigned", "Resolved", "Open",
                                       "Avg resolution (h)", "SLA %", "Avg rating", "Follow-up %",
                                       "Interactions (all time)"])


def records(df):
    return df.astype(object).where(df.notna(), None).to_dict("records")


def dashboard(filters, own_id=None):
    t, c, fu, fb = load(filters)
    months = sorted(set(t.month) | set(fb.month))
    monthly = []
    for m in months:
        tm, fm = t[t.month == m], fb[fb.month == m]
        monthly.append({"month": m, "complaints": int(tm.is_complaint.sum()),
                        "other": int((~tm.is_complaint).sum()), "sla": compliance(tm, "sla_resolution"),
                        "csat": pct((fm.rating >= 4).sum(), len(fm)), "nps": nps_of(fm.nps)})
    table = associate_table(t, fu, fb)
    if own_id and len(table):
        table = table[table.associate_id == own_id]
    counts = lambda col: {str(k): int(v) for k, v in t[col].value_counts().items()}
    return {"kpis": kpis(t, c, fu, fb), "monthly": monthly, "status": counts("status"),
            "category": counts("category"), "priority": counts("priority"),
            "associates": records(table), "comparison": month_comparison(filters)}


# ---------------------------------------------------------------- reports
REPORTS = {
    "complaints": "Monthly Customer Complaint Analysis", "resolution": "Ticket Resolution Performance",
    "satisfaction": "Customer Satisfaction Analysis", "productivity": "Associate-wise Productivity",
    "sla": "SLA Compliance", "followups": "Pending and Overdue Follow-ups",
    "categories": "Complaint Category Analysis", "retention": "Customer Retention Indicators",
}


def build_report(key):
    t, c, fu, fb = load()
    k = kpis(t, c, fu, fb)
    comp = t[t.is_complaint]
    summary, tables, insights, actions = [], [], [], []

    if key == "complaints":
        g = comp.groupby("month").agg(Complaints=("ticket_id", "count"), Resolved=("done", "sum"),
                                      Escalated=("escalated_at", "count")).reset_index()
        tables = [("By month", g.rename(columns={"month": "Month"})),
                  ("By state (top 10)", comp.state.value_counts().head(10).rename_axis("State")
                   .reset_index(name="Complaints"))]
        summary = [("Total complaints", len(comp)), ("Unresolved", k["pending_complaints"]),
                   ("Ever escalated", k["escalated_complaints"])]
        full = g[g.month < ts(now())[:7]]
        if len(full):
            peak = full.loc[full.Complaints.idxmax()]
            insights.append(f"The busiest complete month was {peak.month} with {peak.Complaints} complaints "
                            f"(monthly average {full.Complaints.mean():.1f}).")
        insights.append("The current month is partial, so compare it with the same days of earlier months.")
        actions += ["Review unresolved complaints in a daily supervisor stand-up, oldest first.",
                    "Tag a root cause on every complaint so repeat drivers can be removed."]

    elif key == "resolution":
        g = t.groupby("priority").agg(Tickets=("ticket_id", "count"), Resolved=("done", "sum"),
                                      Avg_first_response_h=("response_hours", "mean"),
                                      Avg_resolution_h=("resolution_hours", "mean")).round(1).reset_index()
        order = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
        g = g.sort_values("priority", key=lambda s: s.map(order))
        tables = [("By priority", g.rename(columns={"priority": "Priority", "Avg_first_response_h":
                   "Avg first response (h)", "Avg_resolution_h": "Avg resolution (h)"})),
                  ("Status", t.status.value_counts().rename_axis("Status").reset_index(name="Tickets"))]
        summary = [("Tickets", k["tickets"]), ("Resolved or closed", k["resolved"]),
                   ("Average resolution (hours)", k["avg_resolution_h"]),
                   ("Average first response (hours)", k["avg_response_h"])]
        insights.append(f"{pct(k['resolved'], k['tickets'])}% of tickets are resolved or closed; "
                        f"{k['open']} remain open.")
        actions.append("Work the open queue by SLA due time, not by arrival order.")

    elif key == "satisfaction":
        monthly = [{"Month": m, "Responses": len(x), "Avg rating": mean(x.rating, 2),
                    "CSAT %": pct((x.rating >= 4).sum(), len(x)), "NPS": nps_of(x.nps)}
                   for m, x in fb.groupby("month")]
        neg = fb[fb.rating <= 2]
        tables = [("Monthly trend", pd.DataFrame(monthly)),
                  ("Rating distribution", fb.rating.value_counts().sort_index().rename_axis("Rating")
                   .reset_index(name="Responses")),
                  ("Negative feedback by category", neg.category.value_counts().rename_axis("Category")
                   .reset_index(name="Responses")),
                  ("Latest negative comments", neg.sort_values("submitted_at", ascending=False).head(10)
                   [["submitted_at", "customer_id", "rating", "nps", "comments"]])]
        summary = [("Responses", len(fb)), ("CSAT (% rating 4-5)", k["csat"]), ("Average rating", k["avg_rating"]),
                   ("NPS (-100 to 100)", k["nps"]), ("Negative (rating 1-2)", len(neg))]
        if len(neg):
            insights.append(f"'{neg.category.mode()[0]}' is the most frequent theme in negative feedback "
                            f"({len(neg)} negative responses, {pct(len(neg), len(fb))}% of all).")
        both = fb.merge(t[["ticket_id", "sla_resolution"]], on="ticket_id")
        met, missed = both[both.sla_resolution == "Met"], both[both.sla_resolution == "Breached"]
        if len(met) and len(missed):
            insights.append(f"Tickets resolved within SLA average {met.rating.mean():.2f}/5 against "
                            f"{missed.rating.mean():.2f}/5 for breached ones.")
        actions += ["Call or email every 1-2 rating within one business day.",
                    "Coach associates using real negative comments each week."]

    elif key == "productivity":
        table = associate_table(t, fu, fb).drop(columns="associate_id")
        tables = [("Associates", table)]
        summary = [("Associates with tickets", int((table.Assigned > 0).sum())),
                   ("Average tickets per associate", mean(table.Assigned))]
        if int(table.Assigned.sum()):
            top, low = table.loc[table.Resolved.idxmax()], table.loc[table.Open.idxmax()]
            insights.append(f"{top.Associate} resolved the most tickets ({top.Resolved}); "
                            f"{low.Associate} has the largest open queue ({low.Open}).")
        insights.append("Counts alone do not measure quality: read them with SLA % and rating, and allow "
                        "for differences in ticket difficulty.")
        actions.append("Rebalance new assignments toward associates with shorter open queues.")

    elif key == "sla":
        rows = []
        for p in ["Critical", "High", "Medium", "Low"]:
            x = t[t.priority == p]
            rows.append({"Priority": p, "Tickets": len(x), "First response %": compliance(x, "sla_response"),
                         "Resolution %": compliance(x, "sla_resolution"),
                         "Breached (resolution)": int((x.sla_resolution == "Breached").sum()),
                         "At risk now": int((x.sla_label == "At Risk").sum())})
        tables = [("Illustrative targets", frame("SELECT priority AS Priority, first_response_hours AS "
                   "'First response (h)', resolution_hours AS 'Resolution (h)' FROM sla_policies")),
                  ("Compliance by priority", pd.DataFrame(rows)),
                  ("Open breached tickets", t[(~t.done) & (t.sla_resolution == "Breached")]
                   [["ticket_id", "priority", "status", "associate_name", "resolution_due"]])]
        summary = [("Resolution SLA compliance %", k["sla_resolution"]),
                   ("First response SLA compliance %", k["sla_response"])]
        scored = [r for r in rows if r["Resolution %"] is not None]
        if scored:
            worst = min(scored, key=lambda r: r["Resolution %"])
            insights.append(f"{worst['Priority']} priority has the lowest resolution compliance "
                            f"({worst['Resolution %']}% across {worst['Tickets']} tickets).")
        insights.append("Targets are illustrative company policy measured 24x7, not a US industry standard.")
        actions += ["Alert the supervisor when a ticket reaches 75% of its resolution window.",
                    "Add evening and weekend cover for High and Critical queues if breaches cluster there."]

    elif key == "followups":
        pend = fu[fu.status == "Pending"]
        over = pend[pend.scheduled_at < ts(now())]
        cols = ["followup_id", "customer_id", "ticket_id", "scheduled_at", "method", "purpose"]
        tables = [("Overdue", over.sort_values("scheduled_at")[cols]),
                  ("Upcoming", pend[pend.scheduled_at >= ts(now())].sort_values("scheduled_at")[cols])]
        summary = [("Pending", len(pend)), ("Overdue", len(over)), ("Completion rate %", k["followup_rate"])]
        insights.append(f"{len(over)} of {len(pend)} pending follow-ups are overdue.")
        actions += ["Start each shift with the overdue list.", "Reassign follow-ups of absent associates."]

    elif key == "categories":
        g = comp.groupby("category").agg(Complaints=("ticket_id", "count"), Unresolved=("done", lambda s: (~s).sum()),
                                         Escalated=("escalated_at", "count"),
                                         Avg_resolution_h=("resolution_hours", "mean")).round(1)
        g = g.sort_values("Complaints", ascending=False).reset_index()
        g["Share %"] = (100 * g.Complaints / max(len(comp), 1)).round(1)
        repeat = t.groupby(["customer_id", "category"]).size()
        tables = [("Complaint categories", g.rename(columns={"category": "Category",
                   "Avg_resolution_h": "Avg resolution (h)"})),
                  ("Recurring (same customer, same category)", repeat[repeat > 1].rename("Tickets").reset_index()),
                  ("Recorded root causes", comp.root_cause.dropna().value_counts().rename_axis("Root cause")
                   .reset_index(name="Complaints"))]
        summary = [("Categories with complaints", len(g))]
        if len(g):
            top2 = g.head(2)
            insights.append(f"{' and '.join(top2.category)} together make up {top2['Share %'].sum():.0f}% "
                            f"of complaints.")
            actions.append(f"Run a root-cause review for {g.category.iloc[0]} with the owning department.")
        actions.append("Publish help articles for the top recurring issues to deflect repeat contacts.")

    elif key == "retention":
        per = t.groupby("customer_id").size()
        neg_ids = set(fb[fb.rating <= 2].customer_id)
        cancel_ids = set(t[t.category == "Cancellation"].customer_id)
        repeat_ids = set(per[per >= 3].index)
        risk = []
        for r in c[c.status.isin(["Active", "Suspended"])].itertuples():
            flags = [n for n, s in (("Negative feedback", neg_ids), ("Cancellation request", cancel_ids),
                                    ("3+ tickets", repeat_ids)) if r.customer_id in s]
            if flags:
                risk.append({"Customer": r.customer_id, "State": r.state, "Type": r.account_type,
                             "Signals": ", ".join(flags), "Score": len(flags)})
        risk = pd.DataFrame(risk, columns=["Customer", "State", "Type", "Signals", "Score"])
        status = c.status.value_counts().rename_axis("Status").reset_index(name="Customers")
        tables = [("Account status", status), ("At-risk customers", risk.sort_values("Score", ascending=False))]
        summary = [("Customers", len(c)), ("Active %", pct((c.status == "Active").sum(), len(c))),
                   ("Cancelled %", pct((c.status == "Cancelled").sum(), len(c))),
                   ("Repeat-contact customers % (2+ tickets)", pct((per >= 2).sum(), len(per))),
                   ("At-risk customers", len(risk))]
        insights.append(f"{len(risk)} current customers show at least one churn-risk signal.")
        insights.append("These are warning indicators, not a churn prediction or a measured retention rate.")
        actions += ["Assign a relationship manager to customers with two or more signals.",
                    "Offer a save conversation before processing a cancellation, while always honoring "
                    "the customer's decision to cancel."]
    else:
        raise KeyError(key)

    return {"key": key, "title": REPORTS[key], "generated": ts(now()), "summary": summary,
            "tables": tables, "insights": insights, "recommendations": actions}
