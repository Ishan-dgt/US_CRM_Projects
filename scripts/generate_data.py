"""Build the SQLite database with reproducible SYNTHETIC data.

  python scripts/generate_data.py                      history ends today
  python scripts/generate_data.py --date 2026-12-16    reproduce the shipped dataset
  python scripts/generate_data.py --export             also write data/*.csv and database/seed_data.sql
"""
import argparse
import csv
import random
import sys
from datetime import datetime, timedelta
from pathlib import Path

from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from crm import db, services, sla  # noqa: E402
from crm.util import BUSINESS_TZ, STATE_TZ, local_time, now, parse, ts  # noqa: E402
from scenarios_data import SCENARIOS  # noqa: E402

DEMO_PASSWORD = "Demo@12345"  # demo only; change before any real use
STAFF = [("Morgan Reed", "admin", "Admin"), ("Priya Shah", "supervisor", "Supervisor"),
         ("Daniel Ortiz", "supervisor2", "Supervisor"), ("Ashley Kim", "ashley", "Associate"),
         ("Marcus Bell", "marcus", "Associate"), ("Elena Rossi", "elena", "Associate"),
         ("Jordan Lee", "jordan", "Associate"), ("Sam Carter", "sam", "Associate")]
ASSOCIATES = [4, 5, 6, 7, 8]
PLACES = {  # state: [(city, ZIP, area code)], weight
    "CA": ([("Los Angeles", "90012", "213"), ("San Diego", "92101", "619"), ("San Jose", "95113", "408")], 18),
    "TX": ([("Austin", "78701", "512"), ("Dallas", "75201", "214"), ("Houston", "77002", "713")], 16),
    "NY": ([("New York", "10001", "212"), ("Buffalo", "14202", "716")], 13),
    "FL": ([("Miami", "33131", "305"), ("Orlando", "32801", "407"), ("Tampa", "33602", "813")], 12),
    "IL": ([("Chicago", "60601", "312"), ("Springfield", "62701", "217")], 10),
    "WA": ([("Seattle", "98101", "206"), ("Spokane", "99201", "509")], 9),
    "GA": ([("Atlanta", "30303", "404")], 6), "AZ": ([("Phoenix", "85004", "602")], 5),
    "CO": ([("Denver", "80202", "303")], 4), "MA": ([("Boston", "02108", "617")], 4),
    "NC": ([("Charlotte", "28202", "704")], 3),
}
FIRST = ("James Mary Robert Patricia John Jennifer Michael Linda David Barbara William Susan Richard Jessica "
         "Joseph Sarah Thomas Karen Carlos Nancy Aisha Kevin Mei Brian Sofia Andre Olivia Ravi Hannah Luis").split()
LAST = ("Smith Johnson Williams Brown Jones Garcia Miller Davis Rodriguez Martinez Hernandez Lopez Wilson "
        "Anderson Thomas Taylor Moore Jackson Nguyen Patel Chen Walker Young Allen Scott Rivera Brooks").split()
STREETS = ["Maple Ave", "Oak St", "Cedar Ln", "Pine Dr", "Elm St", "Lakeview Rd", "Sunset Blvd", "Park Pl"]

# category: [(subject, description, wanted outcome, root cause, resolution)]
ISSUES = {
    "Billing Dispute": [
        ("Incorrect amount on monthly invoice", "Invoice total is higher than the agreed plan price.",
         "Corrected invoice and credit", "Promotional discount not carried to renewal",
         "Restored the discount and applied a credit to the account; customer confirmed the new total."),
        ("Charged twice for the same month", "Two identical charges appear on the card statement.",
         "Reverse the duplicate charge", "Payment retried after gateway timeout",
         "Verified the duplicate and reversed the second charge; bank posting time explained.")],
    "Refund Request": [
        ("Refund for cancelled service", "Service was cancelled but the prepaid amount was not returned.",
         "Refund to original card", "Refund not triggered at cancellation",
         "Raised the refund to the original payment method and sent written confirmation.")],
    "Delayed Order": [
        ("Equipment order has not arrived", "Order is past the promised delivery date with no tracking update.",
         "Delivery date or replacement", "Carrier delay at regional hub",
         "Confirmed with the carrier, shipped a replacement and credited the shipping fee.")],
    "Account Access": [
        ("Locked out of online account", "Password reset email is not arriving and the customer is locked out.",
         "Regain access", "Outdated email address on file",
         "Verified identity, updated the sign-in email and confirmed a successful login.")],
    "Cancellation": [
        ("Cancel subscription", "Customer wants to cancel the subscription at the end of the billing cycle.",
         "Written cancellation confirmation", "Price no longer fits the customer's budget",
         "Processed the cancellation as requested and emailed the confirmation and end date.")],
    "Service Quality": [
        ("Unhappy with previous support contact", "Customer had to repeat the issue to several associates.",
         "One owner for the case", "Call notes missing at hand-off",
         "Assigned a single owner, reviewed the history and agreed the next steps with the customer.")],
    "Service Update": [
        ("Status of plan upgrade", "Customer asks when the requested upgrade will become active.",
         "Confirmed activation date", "Upgrade queued for provisioning",
         "Confirmed provisioning is complete and walked the customer through the new features.")],
    "Technical Issue": [
        ("Intermittent service connection", "Connection drops several times a day.",
         "Stable service", "Firmware out of date",
         "Pushed the firmware update and monitored for 24 hours with no further drops.")],
}
# rating: [(feedback category, customer comment)]
COMMENTS = {5: [("Agent Courtesy", "Fast and friendly help."), ("Resolution Quality", "Solved on the first call."),
                ("Agent Courtesy", "Very clear explanation.")],
            4: [("Response Speed", "Good support, a little wait."), ("Resolution Quality", "Issue fixed as promised.")],
            3: [("Response Speed", "Resolved, but it took a while."), ("Product/Service", "Average experience.")],
            2: [("Resolution Quality", "Had to follow up more than once."),
                ("Response Speed", "Too slow for something this simple.")],
            1: [("Response Speed", "Nobody called me back when expected."),
                ("Product/Service", "Very frustrating experience.")]}


def build(path, anchor):
    """Create a fresh database at `path` with history ending at `anchor` (Central time)."""
    rng = random.Random(42)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    con = db.connect(path)
    con.executescript((ROOT / "database" / "schema.sql").read_text(encoding="utf-8"))

    def add(table, **row):
        cur = con.execute(f"INSERT INTO {table}({','.join(row)}) VALUES({','.join('?' * len(row))})",
                          list(row.values()))
        return cur.lastrowid

    def log(at, who, action, entity, eid, details=None):
        add("audit_log", at=ts(at), associate_id=who, action=action, entity=entity, entity_id=str(eid),
            details=details)

    pw = generate_password_hash(DEMO_PASSWORD)
    for name, user, role in STAFF:
        add("associates", full_name=name, username=user, email=f"{user}@example.com", password_hash=pw, role=role)

    customers, names, used_phone = {}, {s["customer"] for s in SCENARIOS}, set()

    def add_customer(i, name, state, account, consent=1, status="Active"):
        city, zip_code, area = rng.choice(PLACES[state][0])
        while True:
            phone = f"+1-{area}-555-01{rng.randrange(100):02d}"  # 555-01XX is reserved for fiction
            if phone not in used_phone:
                break
        used_phone.add(phone)
        cid = f"CUS-{i:05d}"
        first, last = name.lower().split()
        row = dict(customer_id=cid, full_name=name, email=f"{first}.{last}{i}@example.com", phone=phone,
                   street=f"{rng.randrange(100, 9900)} {rng.choice(STREETS)}", city=city, state=state,
                   zip_code=zip_code, account_type=account, status=status,
                   registration_date=(anchor - timedelta(days=rng.randrange(200, 1000))).strftime("%Y-%m-%d"),
                   phone_consent=consent, do_not_call=0 if consent else 1)
        add("customers", **row)
        customers[cid] = row

    for i, s in enumerate(SCENARIOS, 1):
        add_customer(i, s["customer"], s["state"], s["account"])
    for i in range(len(SCENARIOS) + 1, 101):
        while True:
            name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            if name not in names:
                break
        names.add(name)
        state = rng.choices(list(PLACES), weights=[v[1] for v in PLACES.values()])[0]
        add_customer(i, name, state, rng.choices(["Residential", "Small Business", "Enterprise"], [65, 25, 10])[0],
                     consent=0 if rng.random() < 0.12 else 1,
                     status=rng.choices(["Active", "Inactive", "Suspended", "Cancelled"], [85, 7, 3, 5])[0])

    def contact_time(day, state):
        """A time on `day` between 9 AM and 5 PM in the customer's local zone, as Central time."""
        local = day.replace(hour=rng.randrange(9, 17), minute=rng.choice([0, 15, 30, 45]), second=0)
        from zoneinfo import ZoneInfo
        return local.replace(tzinfo=ZoneInfo(STATE_TZ[state])).astimezone(BUSINESS_TZ).replace(tzinfo=None)

    # ---- tickets: plan them first so that numbering follows creation time
    plans = [dict(s, scenario_data=s, created=anchor - timedelta(hours=s["hours_ago"])) for s in SCENARIOS]
    pool = [c for c in customers if int(c[4:]) > len(SCENARIOS)]
    frequent = rng.sample(pool, 12)
    for n in range(92):
        cid = rng.choice(frequent) if rng.random() < 0.22 else rng.choice(pool)
        category = rng.choices(list(ISSUES), [22, 12, 14, 12, 9, 8, 10, 13])[0]
        issue = rng.choice(ISSUES[category])
        age = rng.uniform(1, 190) if n < 14 else rng.uniform(190, 182 * 24)  # hours
        plans.append(dict(cid=cid, category=category, subject=issue[0], description=issue[1], outcome=issue[2],
                          root_cause=issue[3], resolution=issue[4], created=anchor - timedelta(hours=age)))
    for i, s in enumerate(SCENARIOS, 1):
        plans[i - 1]["cid"] = f"CUS-{i:05d}"
    # exactly 50 complaints: every scenario flagged as one, then a random draw of other tickets
    flagged = [p for p in plans if p.get("complaint")]
    others = [p for p in plans[len(SCENARIOS):] if p["category"] not in ("Service Update",)]
    for p in rng.sample(others, 50 - len(flagged)):
        p["complaint"] = True
    plans.sort(key=lambda p: p["created"])

    sequence, tickets, interactions, followups, surveys = {}, [], 0, 0, 0

    def interaction(cid, tid, who, at, channel, direction, kind, summary, next_action=None):
        nonlocal interactions
        interactions += 1
        return add("customer_interactions", customer_id=cid, ticket_id=tid, associate_id=who, occurred_at=ts(at),
                   channel=channel, direction=direction, inquiry_type=kind, summary=summary,
                   next_action=next_action)

    def followup(cid, tid, who, at, method, purpose, status, done=None, response=None):
        nonlocal followups
        followups += 1
        if method != "Email" and not customers[cid]["phone_consent"]:
            method = "Email"
        add("follow_ups", customer_id=cid, ticket_id=tid, associate_id=who, scheduled_at=ts(at), method=method,
            purpose=purpose, status=status, completed_at=ts(done) if done else None, customer_response=response)

    def survey(cid, rating, at, category, comment, ticket_id=None, interaction_id=None):
        nonlocal surveys
        surveys += 1
        nps = rng.choice({5: [9, 10, 10], 4: [8, 9, 7], 3: [6, 7, 8], 2: [3, 4, 5], 1: [0, 1, 3]}[rating])
        add("customer_feedback", customer_id=cid, ticket_id=ticket_id, interaction_id=interaction_id,
            rating=rating, nps=nps, category=category, comments=comment, submitted_at=ts(at))

    for p in plans:
        cid, created, s = p["cid"], p["created"].replace(microsecond=0), p.get("scenario_data")
        sequence[created.year] = sequence.get(created.year, 0) + 1
        tid = f"TKT-{created.year}-{sequence[created.year]:06d}"
        who = s["associate"] if s else rng.choice(ASSOCIATES)
        priority = s["priority"] if s else services.classify_priority(
            p["category"], f"{p['subject']} {p['description']}")
        if not s and rng.random() < 0.04:
            priority = "Critical"
        fr_due, res_due = sla.due_dates(con, priority, ts(created))
        fr_h = (parse(fr_due) - created).total_seconds() / 3600
        res_h = (parse(res_due) - created).total_seconds() / 3600
        responded = created + timedelta(hours=fr_h * (rng.uniform(.1, .95) if rng.random() < .87
                                                      else rng.uniform(1.05, 2.2)))
        resolved = created + timedelta(hours=res_h * (rng.uniform(.15, .95) if rng.random() < .8
                                                      else rng.uniform(1.05, 1.8)))
        resolved = max(resolved, responded + timedelta(minutes=30))
        if s:
            responded = created + timedelta(hours=s["response_after"])
            resolved = created + timedelta(hours=s["resolved_after"]) if s["resolved_after"] else None
        if responded and responded > anchor:
            responded = None
        if resolved and (resolved > anchor or responded is None):
            resolved = None
        if not s and resolved and anchor - created < timedelta(days=21) and rng.random() < .4:
            resolved = None  # recent cases still being worked
        if resolved:
            status = "Closed" if anchor - resolved > timedelta(days=7) else "Resolved"
        else:
            status = rng.choice(["In Progress", "In Progress", "Pending", "Open"]) if responded else "Open"
        escalated, reason = None, None
        breach = parse(res_due)
        if s and s.get("escalation"):
            escalated, reason = created + timedelta(hours=s["escalated_after"]), s["escalation"]
        elif priority in ("High", "Critical") and breach < (resolved or anchor):
            escalated, reason = breach, "AUTO: Resolution SLA breached"
        if escalated and not resolved:
            status = "Escalated"

        add("support_tickets", ticket_id=tid, customer_id=cid, category=p["category"], subject=p["subject"],
            description=p["description"], priority=priority, assigned_to=who, created_by=who,
            created_at=ts(created), status=status, scenario=s["scenario"] if s else None)
        add("sla_records", ticket_id=tid, first_response_due=fr_due, resolution_due=res_due,
            first_response_at=ts(responded) if responded else None,
            escalated_at=ts(escalated) if escalated else None, escalation_reason=reason)
        log(created, who, "CREATE", "ticket", tid, f'{{"priority": "{priority}"}}')
        channel = s["channel"] if s else rng.choices(["Phone", "Email", "Live Chat"], [50, 28, 22])[0]
        if p.get("complaint"):
            add("complaints", ticket_id=tid, received_channel=channel, desired_outcome=p["outcome"],
                root_cause=p["root_cause"] if resolved else None)
        if escalated:
            log(escalated, None if reason.startswith("AUTO") else who, "ESCALATE", "ticket", tid, reason)
        if resolved:
            add("resolutions", ticket_id=tid, resolved_by=who, resolved_at=ts(resolved),
                resolution_notes=p["resolution"])
            log(resolved, who, "STATUS", "ticket", tid, f'{{"to": "{status}"}}')
        tickets.append(dict(p, tid=tid, who=who, status=status, created=created, responded=responded,
                            resolved=resolved, res_due=res_due, channel=channel, s=s))

    # ---- conversations, follow-ups and feedback for the scripted scenarios
    for t in [x for x in tickets if x["s"]]:
        s, cid, tid, who, created = t["s"], t["cid"], t["tid"], t["who"], t["created"]
        for after, ch, direction, kind, summary, nxt in s["conversation"]:
            interaction(cid, tid, who, created + timedelta(hours=after), ch, direction, kind, summary, nxt)
        for after, method, purpose, response in s["followups"]:
            at = created + timedelta(hours=after)
            done = response and at <= anchor
            followup(cid, tid, who, at, method, purpose, "Completed" if done else "Pending",
                     at + timedelta(minutes=10) if done else None, response if done else None)
        if s["feedback"] and t["resolved"]:
            rating, category, comment = s["feedback"]
            survey(cid, rating, min(t["resolved"] + timedelta(hours=2), anchor), category, comment, ticket_id=tid)

    normal = [x for x in tickets if not x["s"]]
    for t in normal:
        kind = "Complaint Inquiry" if t.get("complaint") else (
            "Account Question" if t["category"] in ("Account Access", "Billing Dispute") else "Service Request")
        interaction(t["cid"], t["tid"], t["who"], t["created"], t["channel"], "Inbound", kind,
                    f"Customer reported: {t['description']}", "Investigate and respond within SLA")
    responded = [x for x in normal if x["responded"]]
    for t in rng.sample(responded, min(40, len(responded))):
        interaction(t["cid"], t["tid"], t["who"], t["responded"], rng.choice(["Phone", "Email"]), "Outbound",
                    "Complaint Inquiry" if t.get("complaint") else "Service Request",
                    f"Acknowledged '{t['subject'].lower()}', explained the next steps and expected timeline.",
                    "Update the customer when resolved")
    general = [("Account Question", "Asked how to update the card used for automatic payments; guided in portal."),
               ("Service Request", "Requested a copy of the latest invoice; emailed it."),
               ("General", "Asked about holiday support hours; shared the schedule."),
               ("Account Question", "Asked to confirm the plan renewal date; confirmed."),
               ("Service Request", "Asked to add an authorized contact; sent the verification form.")]
    general_ids = []
    while interactions < 200:
        cid = rng.choice(pool)
        kind, text = rng.choice(general)
        at = contact_time(anchor - timedelta(days=rng.randrange(1, 180)), customers[cid]["state"])
        general_ids.append((interaction(cid, None, rng.choice(ASSOCIATES), at,
                                        rng.choice(["Phone", "Email", "Live Chat"]), "Inbound", kind, text), cid, at))

    for t in rng.sample([x for x in normal if x["resolved"]], sum(1 for x in normal if x["resolved"]))[:70 - surveys]:
        met = t["resolved"] <= parse(t["res_due"])
        rating = rng.choices([5, 4, 3, 2, 1], [46, 34, 12, 5, 3] if met else [8, 20, 28, 26, 18])[0]
        category, comment = rng.choice(COMMENTS[rating])
        if t["category"] == "Billing Dispute":
            category = "Billing"
        survey(t["cid"], rating, min(t["resolved"] + timedelta(hours=rng.uniform(1, 30)), anchor),
               category, comment, ticket_id=t["tid"])
    for iid, cid, at in rng.sample(general_ids, min(100 - surveys, len(general_ids))):
        rating = rng.choices([5, 4, 3, 2], [45, 38, 12, 5])[0]
        category, comment = rng.choice(COMMENTS[rating])
        survey(cid, rating, min(at + timedelta(hours=3), anchor), category, comment, interaction_id=iid)

    # ---- remaining follow-ups up to exactly 75: 12 upcoming, 5 overdue, 3 cancelled, rest completed
    open_t = [x for x in normal if not x["resolved"]]
    for i in range(12):
        t = rng.choice(open_t)
        at = contact_time(anchor + timedelta(days=i % 5 + (0 if i else 0)), customers[t["cid"]]["state"])
        if at <= anchor:
            at += timedelta(days=1)
        followup(t["cid"], t["tid"], t["who"], at, rng.choice(["Phone", "Email"]),
                 "Share progress update on the open ticket", "Pending")
    for i in range(5):
        t = rng.choice(open_t)
        at = contact_time(anchor - timedelta(days=i + 1), customers[t["cid"]]["state"])
        followup(t["cid"], t["tid"], t["who"], at, "Phone", "Promised callback with an update", "Pending")
    done_pool = [x for x in normal if x["resolved"] and x["resolved"] < anchor - timedelta(days=4)]
    for i, t in enumerate(rng.sample(done_pool, 75 - followups)):
        at = contact_time(t["resolved"] + timedelta(days=2), customers[t["cid"]]["state"])
        cancelled = i < 3
        followup(t["cid"], t["tid"], t["who"], at, rng.choice(["Phone", "Email"]),
                 "Confirm the fix is still working", "Cancelled" if cancelled else "Completed",
                 at + timedelta(minutes=12),
                 "Customer asked not to be contacted again about this." if cancelled else
                 rng.choice(["Customer confirmed everything is working.", "Customer is satisfied; no further action.",
                             "Left a voicemail and emailed a summary; no reply needed."]))
    con.commit()
    con.close()


TABLES = ["associates", "customers", "sla_policies", "support_tickets", "complaints", "sla_records",
          "resolutions", "customer_interactions", "follow_ups", "customer_feedback", "audit_log"]


def export(path):
    con = db.connect(path)
    (ROOT / "data").mkdir(exist_ok=True)
    for table in TABLES:
        if table in ("associates", "audit_log"):
            continue
        cur = con.execute(f"SELECT * FROM {table}")
        with open(ROOT / "data" / f"{table}.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow([d[0] for d in cur.description])
            w.writerows(tuple(r) for r in cur)
    lines = ["-- Complete script: schema + synthetic data. Run:  sqlite3 crm.db < database/seed_data.sql"]
    lines += list(con.iterdump())
    (ROOT / "database" / "seed_data.sql").write_text("\n".join(lines) + "\n", encoding="utf-8")
    con.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="YYYY-MM-DD: end of the synthetic history (default: today)")
    ap.add_argument("--db", default=str(ROOT / "instance" / "crm.db"))
    ap.add_argument("--export", action="store_true")
    ap.add_argument("--force", action="store_true", help="overwrite an existing database")
    args = ap.parse_args()
    if Path(args.db).exists() and not args.force:
        sys.exit(f"{args.db} already exists. Use --force to replace it (all changes will be lost).")
    end = datetime.strptime(args.date, "%Y-%m-%d").replace(hour=12) if args.date else now()
    build(args.db, end)
    if args.export:
        export(args.db)
    print("Database ready:", args.db)
