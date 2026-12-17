"""Automated tests. Run:  python -m pytest -v"""
import io
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from crm import create_app, db, services, sla  # noqa: E402
from crm.analytics import REPORTS, nps_of  # noqa: E402
from crm.exports import safe_csv  # noqa: E402
from crm.util import local_time, now, ts  # noqa: E402
from crm.validators import normalize_phone  # noqa: E402
from generate_data import DEMO_PASSWORD, build  # noqa: E402


@pytest.fixture
def app(tmp_path):
    path = tmp_path / "test.db"
    build(path, now())
    return create_app(path, testing=True)


def sql(app, query, *params):
    with app.app_context():
        rows = db.query(query, params)
        db.commit()
        return rows


def change(app, query, *params):
    with app.app_context():
        db.execute(query, params)
        db.commit()


class Client:
    """Test client that carries the CSRF token like a real browser form."""

    def __init__(self, app, username=None):
        self.c = app.test_client()
        if username:
            assert self.login(username).status_code == 302

    def token(self):
        self.c.get("/login")
        with self.c.session_transaction() as s:
            return s["csrf"]

    def post(self, url, **data):
        data["csrf_token"] = self.token()
        return self.c.post(url, data=data)

    def get(self, url):
        return self.c.get(url)

    def login(self, username, password=DEMO_PASSWORD):
        return self.post("/login", username=username, password=password)


NEW_CUSTOMER = dict(full_name="Test Person", email="test.person@example.com", phone="(512) 555-0199",
                    street="1 Test St", city="Austin", state="TX", zip_code="78701",
                    account_type="Residential", status="Active", phone_consent="1")


def make_ticket(client, app, **extra):
    data = dict(customer_id="CUS-00020", category="Billing Dispute", subject="Wrong invoice total",
                description="The invoice total does not match the plan.")
    data.update(extra)
    res = client.post("/tickets/new", **data)
    assert res.status_code == 302, res.get_data(as_text=True)
    return res.headers["Location"].rsplit("/", 1)[1]


# ---------------- dataset
@pytest.mark.parametrize("table,count", [("customers", 100), ("customer_interactions", 200),
                                         ("support_tickets", 100), ("complaints", 50),
                                         ("follow_ups", 75), ("customer_feedback", 100)])
def test_dataset_volumes(app, table, count):
    assert sql(app, f"SELECT COUNT(*) FROM {table}")[0][0] == count


def test_dataset_consistency(app):
    assert not sql(app, "PRAGMA foreign_key_check")
    for child in ("customer_interactions", "follow_ups", "customer_feedback"):
        assert not sql(app, f"SELECT 1 FROM {child} x JOIN support_tickets t USING(ticket_id) "
                            "WHERE x.customer_id<>t.customer_id")
    assert not sql(app, "SELECT 1 FROM support_tickets WHERE status IN ('Resolved','Closed') "
                        "AND ticket_id NOT IN (SELECT ticket_id FROM resolutions)")
    assert not sql(app, "SELECT 1 FROM customer_interactions WHERE occurred_at > ?", ts(now() + timedelta(minutes=1)))
    assert len(sql(app, "SELECT 1 FROM support_tickets WHERE scenario IS NOT NULL")) == 8


# ---------------- authentication and roles
def test_pages_require_login(app):
    anon = Client(app)
    for url in ("/", "/customers/", "/tickets/", "/reports", "/api/dashboard", "/admin/users"):
        assert anon.get(url).status_code == 302, url


def test_login_logout_and_lockout(app):
    c = Client(app)
    assert c.login("admin", "wrong").status_code == 200
    assert c.login("admin").status_code == 302
    assert c.post("/logout").status_code == 302
    assert c.get("/").status_code == 302
    for _ in range(5):
        c.login("ashley", "wrong")
    assert b"Account locked" in c.login("ashley").data


def test_csrf_is_enforced(app):
    c = Client(app, "admin")
    assert c.c.post("/customers/new", data=NEW_CUSTOMER).status_code == 400


def test_role_permissions(app):
    associate, supervisor, admin = (Client(app, u) for u in ("ashley", "supervisor", "admin"))
    for url in ("/reports", "/export/customers.csv", "/admin/audit", "/admin/users",
                "/customers/CUS-00020/privacy-export"):
        assert associate.get(url).status_code == 403, url
    assert supervisor.get("/reports").status_code == 200
    assert supervisor.get("/admin/users").status_code == 403
    assert admin.get("/admin/users").status_code == 200


def test_associate_cannot_change_another_owners_ticket(app):
    tid = make_ticket(Client(app, "marcus"), app)
    res = Client(app, "ashley").post(f"/tickets/{tid}/status", status="In Progress")
    assert res.status_code == 403


def test_every_page_renders(app):
    c = Client(app, "admin")
    tid = sql(app, "SELECT ticket_id FROM support_tickets LIMIT 1")[0][0]
    urls = ["/", "/customers/", "/customers/new", "/customers/CUS-00001", "/customers/CUS-00001/edit",
            "/tickets/", "/tickets/new", f"/tickets/{tid}", "/interactions", "/interactions/new",
            "/followups", "/followups?view=overdue", "/followups?view=pending", "/followups?view=history",
            "/followups/new", "/feedback", "/feedback?negative=1", "/scenarios", "/admin/users",
            "/admin/audit", "/api/dashboard"] + [f"/reports?key={k}" for k in REPORTS]
    for url in urls:
        assert c.get(url).status_code == 200, url


# ---------------- customers
def test_phone_normalisation():
    assert normalize_phone("(512) 555-0199") == "+1-512-555-0199"
    assert normalize_phone("1 512 555 0199") == "+1-512-555-0199"
    assert normalize_phone("+91 98765 43210") is None
    assert normalize_phone("123") is None


def test_create_customer_and_detect_duplicates(app):
    c = Client(app, "ashley")
    res = c.post("/customers/new", **NEW_CUSTOMER)
    assert res.headers["Location"].endswith("CUS-00101")
    dup = c.post("/customers/new", **NEW_CUSTOMER)
    assert dup.status_code == 200 and b"Duplicate: CUS-00101" in dup.data
    similar = dict(NEW_CUSTOMER, email="other@example.com", phone="512-555-0142")
    assert b"Possible duplicate" in c.post("/customers/new", **similar).data
    assert c.post("/customers/new", confirm_duplicate="1", **similar).status_code == 302


@pytest.mark.parametrize("field,value", [("email", "bad"), ("phone", "12"), ("zip_code", "ABCDE"),
                                         ("state", "ZZ"), ("full_name", "")])
def test_customer_validation(app, field, value):
    res = Client(app, "ashley").post("/customers/new", **dict(NEW_CUSTOMER, **{field: value}))
    assert res.status_code == 200
    assert sql(app, "SELECT COUNT(*) FROM customers")[0][0] == 100


def test_search_and_filter(app):
    c = Client(app, "ashley")
    assert b"Olivia Bennett" in c.get("/customers/?q=Olivia+Bennett").data
    assert b"No customers match" in c.get("/customers/?q=zzzz").data
    tid = sql(app, "SELECT ticket_id FROM support_tickets LIMIT 1")[0][0]
    page = c.get(f"/tickets/?q={tid}").get_data(as_text=True)
    assert set(re.findall(r"TKT-\d{4}-\d{6}", page)) == {tid}
    assert c.get("/customers/?q=%27+OR+1=1--").status_code == 200


# ---------------- tickets and SLA
def test_ticket_numbers_are_sequential_and_unique(app):
    c = Client(app, "ashley")
    a, b = make_ticket(c, app), make_ticket(c, app)
    assert re.fullmatch(rf"TKT-{now().year}-\d{{6}}", a)
    assert int(b[-6:]) == int(a[-6:]) + 1


@pytest.mark.parametrize("category,text,expected", [
    ("Service Update", "when is my upgrade", "Low"), ("Billing Dispute", "wrong amount", "Medium"),
    ("Billing Dispute", "I was charged twice", "High"), ("Technical Issue", "total outage", "Critical"),
    ("Account Access", "cannot sign in", "High")])
def test_priority_classification(category, text, expected):
    assert services.classify_priority(category, text) == expected


def test_sla_targets_applied(app):
    tid = make_ticket(Client(app, "ashley"), app, priority="High")
    r = sql(app, "SELECT t.created_at, s.first_response_due, s.resolution_due FROM support_tickets t "
                 "JOIN sla_records s USING(ticket_id) WHERE ticket_id=?", tid)[0]
    start, fr, res = (datetime.fromisoformat(x) for x in r)
    assert fr - start == timedelta(hours=4) and res - start == timedelta(hours=24)


def test_complete_ticket_lifecycle(app):
    """Complaint -> response -> follow-up -> resolution -> feedback -> close."""
    c = Client(app, "ashley")
    tid = make_ticket(c, app, is_complaint="1", received_channel="Phone", desired_outcome="Corrected bill")
    assert sql(app, "SELECT 1 FROM complaints WHERE ticket_id=?", tid)
    c.post("/interactions/new", customer_id="CUS-00020", ticket_id=tid, channel="Email", direction="Outbound",
           inquiry_type="Complaint Inquiry", summary="Acknowledged and explained next steps.")
    assert sql(app, "SELECT first_response_at FROM sla_records WHERE ticket_id=?", tid)[0][0]
    when = (now() + timedelta(days=1)).strftime("%Y-%m-%dT13:00")
    assert c.post("/followups/new", customer_id="CUS-00020", ticket_id=tid, scheduled_at=when, method="Email",
                  purpose="Share billing review result").status_code == 302
    fid = sql(app, "SELECT followup_id FROM follow_ups WHERE ticket_id=?", tid)[0][0]
    c.post(f"/followups/{fid}/close", action="Completed", customer_response="Happy with the answer")
    assert sql(app, "SELECT status FROM follow_ups WHERE followup_id=?", fid)[0][0] == "Completed"
    assert c.get(f"/feedback/new/{tid}").status_code == 403  # not resolved yet
    c.post(f"/tickets/{tid}/status", status="Resolved", notes="short")
    assert sql(app, "SELECT status FROM support_tickets WHERE ticket_id=?", tid)[0][0] == "Open"
    c.post(f"/tickets/{tid}/status", status="Resolved", notes="Credited the difference and reissued the bill.")
    assert c.post(f"/feedback/new/{tid}", rating="1", nps="2", category="Billing").status_code == 302
    assert sql(app, "SELECT 1 FROM follow_ups WHERE ticket_id=? AND purpose LIKE 'Service recovery%'", tid)
    assert c.get(f"/feedback/new/{tid}").status_code == 403  # only once
    c.post(f"/tickets/{tid}/status", status="Closed")
    assert sql(app, "SELECT status FROM support_tickets WHERE ticket_id=?", tid)[0][0] == "Closed"
    c.post(f"/tickets/{tid}/status", status="Open")  # closed is final
    assert sql(app, "SELECT status FROM support_tickets WHERE ticket_id=?", tid)[0][0] == "Closed"


def test_breached_high_ticket_is_escalated_once(app):
    tid = make_ticket(Client(app, "ashley"), app, priority="High")
    change(app, "UPDATE sla_records SET resolution_due='2000-01-01 00:00:00' WHERE ticket_id=?", tid)
    c = Client(app, "supervisor")
    c.get("/tickets/")
    c.get("/tickets/")
    assert sql(app, "SELECT status FROM support_tickets WHERE ticket_id=?", tid)[0][0] == "Escalated"
    assert len(sql(app, "SELECT 1 FROM audit_log WHERE action='AUTO_ESCALATE' AND entity_id=?", tid)) == 1


def test_supervisor_reassigns_and_recalculates_sla(app):
    tid = make_ticket(Client(app, "ashley"), app, priority="Low")
    before = sql(app, "SELECT resolution_due FROM sla_records WHERE ticket_id=?", tid)[0][0]
    res = Client(app, "supervisor").post(f"/tickets/{tid}/assign", assigned_to="5", priority="Critical")
    assert res.status_code == 302
    assert sql(app, "SELECT resolution_due FROM sla_records WHERE ticket_id=?", tid)[0][0] < before


def test_sla_outcome_rules():
    assert sla.outcome("2026-01-02", "2026-01-01", "2026-01-05") == "Met"
    assert sla.outcome("2026-01-02", "2026-01-03", "2026-01-05") == "Breached"
    assert sla.outcome("2026-01-02", None, "2026-01-05") == "Breached"
    assert sla.outcome("2026-01-09", None, "2026-01-05") == "Running"


# ---------------- follow-up contact rules
def test_calling_hours_use_customer_local_time(app):
    c = Client(app, "ashley")
    day = (now() + timedelta(days=2)).strftime("%Y-%m-%d")
    sql_args = dict(customer_id="CUS-00001", method="Phone", purpose="Callback test")  # California
    early = c.post("/followups/new", scheduled_at=f"{day}T09:00", **sql_args)  # 7 AM Pacific
    assert b"outside 8:00 AM-9:00 PM" in early.data
    assert c.post("/followups/new", scheduled_at=f"{day}T11:00", **sql_args).status_code == 302


def test_no_consent_blocks_phone_but_allows_email(app):
    change(app, "UPDATE customers SET phone_consent=0 WHERE customer_id='CUS-00020'")
    c = Client(app, "ashley")
    when = (now() + timedelta(days=2)).strftime("%Y-%m-%dT12:00")
    args = dict(customer_id="CUS-00020", scheduled_at=when, purpose="Callback test")
    assert b"not consented" in c.post("/followups/new", method="SMS", **args).data
    assert c.post("/followups/new", method="Email", **args).status_code == 302


def test_past_follow_up_rejected(app):
    res = Client(app, "ashley").post("/followups/new", customer_id="CUS-00020", method="Email",
                                     scheduled_at="2020-01-01T10:00", purpose="Too late")
    assert b"cannot be scheduled in the past" in res.data


def test_time_zone_conversion():
    assert local_time(datetime(2026, 1, 15, 12), "CA").hour == 10
    assert local_time(datetime(2026, 1, 15, 12), "NY").hour == 13


# ---------------- analytics, reports, exports
def test_dashboard_matches_database(app):
    k = Client(app, "admin").get("/api/dashboard").get_json()["kpis"]
    assert k["customers"] == 100 and k["tickets"] == 100
    assert k["open"] + k["resolved"] == 100
    assert k["resolved"] == sql(app, "SELECT COUNT(*) FROM support_tickets WHERE status IN ('Resolved','Closed')")[0][0]
    avg = sql(app, "SELECT AVG(rating) FROM customer_feedback")[0][0]
    assert abs(k["avg_rating"] - avg) < 0.01


def test_dashboard_filters_and_associate_scope(app):
    d = Client(app, "admin").get("/api/dashboard?state=CA&priority=Medium").get_json()
    assert 0 < d["kpis"]["tickets"] < 100 and set(d["priority"]) == {"Medium"}
    empty = Client(app, "admin").get("/api/dashboard?start=1999-01&end=1999-02")
    assert empty.status_code == 200 and empty.get_json()["kpis"]["tickets"] == 0
    own = Client(app, "ashley").get("/api/dashboard").get_json()
    assert [a["Associate"] for a in own["associates"]] == ["Ashley Kim"]


def test_nps_formula():
    import pandas as pd
    assert nps_of(pd.Series([10, 9, 8, 7, 6, 0])) == 0.0
    assert nps_of(pd.Series([10, 10, 10, 1])) == 50.0


@pytest.mark.parametrize("key", list(REPORTS) + ["all"])
def test_report_exports(app, key):
    c = Client(app, "supervisor")
    pdf = c.get(f"/reports/export/{key}.pdf")
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF")
    xlsx = c.get(f"/reports/export/{key}.xlsx")
    wb = load_workbook(io.BytesIO(xlsx.data))
    assert len(wb.sheetnames) == (8 if key == "all" else 1)


def test_data_exports_and_formula_injection(app):
    change(app, "UPDATE customers SET full_name='=1+1' WHERE customer_id='CUS-00020'")
    c = Client(app, "supervisor")
    body = c.get("/export/customers.csv").data.decode("utf-8-sig")
    assert "'=1+1" in body and "+1-" in body and len(body.strip().splitlines()) == 101
    wb = load_workbook(io.BytesIO(c.get("/export/customers.xlsx").data))
    cells = [x for row in wb.active.iter_rows() for x in row if x.value == "=1+1"]
    assert cells and cells[0].data_type == "s"
    assert safe_csv("@cmd") == "'@cmd" and safe_csv("+1-512-555-0100") == "+1-512-555-0100"


def test_html_is_escaped(app):
    tid = make_ticket(Client(app, "ashley"), app, subject="<script>alert(1)</script>")
    assert b"<script>alert(1)" not in Client(app, "ashley").get(f"/tickets/{tid}").data


# ---------------- privacy, audit, administration
def test_privacy_export_and_anonymize(app):
    admin = Client(app, "admin")
    bundle = admin.get("/customers/CUS-00001/privacy-export").get_json()
    assert bundle["customer"]["full_name"] == "Olivia Bennett" and bundle["tickets"] and bundle["resolutions"]
    admin.post("/customers/CUS-00001/anonymize", confirm="wrong")
    assert sql(app, "SELECT full_name FROM customers WHERE customer_id='CUS-00001'")[0][0] == "Olivia Bennett"
    admin.post("/customers/CUS-00001/anonymize", confirm="CUS-00001")
    after = admin.get("/customers/CUS-00001/privacy-export").get_data(as_text=True)
    assert "Olivia" not in after and "129.99" not in after


def test_changes_are_audited(app):
    c = Client(app, "ashley")
    c.post("/customers/new", **NEW_CUSTOMER)
    c.post("/customers/CUS-00101/edit", **dict(NEW_CUSTOMER, city="Dallas"))
    row = sql(app, "SELECT details FROM audit_log WHERE action='UPDATE' AND entity_id='CUS-00101'")[0]
    assert "Austin" in row[0] and "Dallas" in row[0]


def test_admin_creates_user_and_enforces_password_rules(app):
    admin = Client(app, "admin")
    args = dict(full_name="New Hire", username="newhire", email="newhire@example.com", role="Associate")
    admin.post("/admin/users", password="weak", **args)
    assert not sql(app, "SELECT 1 FROM associates WHERE username='newhire'")
    admin.post("/admin/users", password="Str0ngPassw0rd", **args)
    assert Client(app).login("newhire", "Str0ngPassw0rd").status_code == 302


def test_shipped_sql_script_loads(tmp_path):
    import sqlite3
    con = sqlite3.connect(tmp_path / "s.db")
    con.executescript((ROOT / "database" / "seed_data.sql").read_text(encoding="utf-8"))
    assert con.execute("SELECT COUNT(*) FROM support_tickets").fetchone()[0] == 100


def test_every_scenario_is_complete(app):
    for table in ("complaints", "resolutions", "customer_feedback", "follow_ups", "customer_interactions"):
        n = sql(app, f"SELECT COUNT(DISTINCT x.ticket_id) FROM {table} x JOIN support_tickets t USING(ticket_id) "
                     "WHERE t.scenario IS NOT NULL")[0][0]
        assert n == 8, table
