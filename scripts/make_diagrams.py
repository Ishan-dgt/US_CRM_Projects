"""Render the architecture, ER and data-flow diagrams (needs Graphviz). The ER diagram is read
from the schema itself, so it cannot drift from the database."""
import sqlite3
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "diagrams"
HEAD = ('digraph G{graph[fontname="Arial",dpi=170,pad=0.2,%s];node[fontname="Arial",fontsize=11,shape=box,'
        'style="rounded,filled",fillcolor="#eef3fa",color="#14355c"];edge[fontname="Arial",fontsize=9,'
        'color="#5c6a7a"];')


def render(name, body, graph="rankdir=LR"):
    src = HEAD % graph + body + "}"
    (OUT / f"{name}.dot").write_text(src, encoding="utf-8")
    subprocess.run(["dot", "-Tpng", "-o", str(OUT / f"{name}.png")], input=src, text=True, check=True)


def er():
    con = sqlite3.connect(":memory:")
    con.executescript((ROOT / "database" / "schema.sql").read_text(encoding="utf-8"))
    tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                        "AND name NOT LIKE 'sqlite_%'")]
    body = 'node[shape=plain,style=""];'
    for t in tables:
        fks = {f[3] for f in con.execute(f"PRAGMA foreign_key_list({t})")}
        rows = ""
        for _, col, _typ, _nn, _d, pk in con.execute(f"PRAGMA table_info({t})"):
            tag = " ".join(x for x, on in (("PK", pk), ("FK", col in fks)) if on)
            rows += f'<tr><td align="left" port="{col}">{col}</td><td><font color="#2a78d6">{tag or " "}</font></td></tr>'
        body += (f'{t}[label=<<table border="0" cellborder="1" cellspacing="0" cellpadding="3" color="#8b9bb0">'
                 f'<tr><td colspan="2" bgcolor="#14355c"><font color="white"><b>{t}</b></font></td></tr>{rows}</table>>];')
    one_to_one = {("complaints", "ticket_id"), ("sla_records", "ticket_id"),
                  ("customer_feedback", "ticket_id"), ("customer_feedback", "interaction_id")}
    for t in tables:
        for f in con.execute(f"PRAGMA foreign_key_list({t})"):
            parent, col = f[2], f[3]
            child = "teeodot" if (t, col) in one_to_one else "crowodot"
            body += f'{parent} -> {t}[dir=both,arrowtail=teetee,arrowhead={child}];'
    render("er_diagram", body, "rankdir=LR,nodesep=0.25,ranksep=0.9")


def architecture():
    render("architecture", '''
    subgraph cluster_c{label="Client";color="#c9d2de";b[label="Web browser\\nHTML + CSS + JavaScript\\nChart.js dashboard"];}
    subgraph cluster_a{label="Flask application (Python)";color="#c9d2de";
      sec[label="Security\\nlogin, roles, CSRF, lockout"];r[label="Blueprints\\ncustomers, tickets, engagement,\\ninsights, admin"];
      s[label="Business services\\nSLA engine, ticket numbering,\\npriority rules, validation"];p[label="Pandas analytics\\nKPIs and 8 reports"];
      x[label="Exporters\\nExcel, CSV, PDF"];}
    d[label="SQLite database\\n11 tables",shape=cylinder];
    b->sec[label="HTTP (localhost)"];sec->r;r->s;r->p;p->x;s->d;p->d[label="read"];x->b[label="download",style=dashed,constraint=false];''')


def dfd():
    ext = 'node[shape=box,style=filled,fillcolor="#fff3d6"];C[label="Customer"];A[label="Associate"];S[label="Supervisor / Admin"];'
    render("dfd_level0", ext + '''node[shape=circle,style=filled,fillcolor="#eef3fa"];P[label="0\\nUS CRM\\nSystem"];
      C->A[label="calls, emails, chats"];A->P[label="records, updates"];P->A[label="queues, alerts, history"];
      S->P[label="assignments, users"];P->S[label="dashboard, reports, audit"];A->C[label="responses, resolutions"];''')
    render("dfd_level1", ext + '''node[shape=ellipse,style=filled,fillcolor="#eef3fa"];
      P1[label="1 Manage\\nprofiles"];P2[label="2 Record\\ninteractions"];P3[label="3 Manage tickets\\nand complaints"];
      P4[label="4 Monitor SLA\\nand escalate"];P5[label="5 Schedule\\nfollow-ups"];P6[label="6 Collect\\nfeedback"];P7[label="7 Analyse\\nand report"];
      node[shape=cylinder,fillcolor="#f4f6f9"];D1[label="D1 Customers"];D2[label="D2 Interactions"];D3[label="D3 Tickets,\\ncomplaints, resolutions"];
      D4[label="D4 SLA records"];D5[label="D5 Follow-ups"];D6[label="D6 Feedback"];
      C->A[label="request"];A->P1;A->P2;A->P3;A->P5;A->P6;P1->D1;P2->D2;P3->D3;P3->D4;P4->D4;D3->P4;P5->D5;P6->D6;
      P4->S[label="escalations"];D1->P7;D2->P7;D3->P7;D4->P7;D5->P7;D6->P7;P7->S[label="reports"];''',
           "rankdir=LR,nodesep=0.25")


def workflow():
    steps = ["Customer contacts\\n(phone / email / chat)", "Verify identity,\\nfind profile", "Log interaction,\\nregister complaint",
             "Ticket number +\\npriority + SLA", "Respond, investigate,\\nfollow up", "Resolve with notes", "Collect feedback,\\nclose"]
    body = "".join(f'n{i}[label="{s}"];' for i, s in enumerate(steps))
    body += "".join(f"n{i}->n{i + 1};" for i in range(len(steps) - 1))
    body += ('e[label="Escalate to supervisor",fillcolor="#fdecea"];n4->e[label="SLA breach /\\nrequest"];e->n5;'
             '{rank=same;n4;e}')
    render("workflow", body)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    er(), architecture(), dfd(), workflow()
    print("Diagrams written to", OUT)
