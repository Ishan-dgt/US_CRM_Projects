# US Customer Relationship Management (CRM) System

A Flask + SQLite CRM for a US customer support team: customer profiles, interactions, complaints and tickets,
follow-ups, SLA tracking, feedback, a Chart.js dashboard and eight business reports (Excel and PDF).
**All data is synthetic.** This is a portfolio/demo project, not a production or compliance-certified system.

## Run on Windows 11 with VS Code

1. **Install Python** (3.11 or newer; built and tested on 3.13) from https://www.python.org/downloads/windows/
   and tick **Add python.exe to PATH** in the installer.
2. **Install VS Code** from https://code.visualstudio.com/ and add the **Python** extension (by Microsoft).
3. **Unzip** the project, for example to `C:\Projects\us-crm`.
4. In VS Code choose **File > Open Folder** and pick the `us-crm` folder (the one that contains `run.py`).
5. Open a terminal: **Terminal > New Terminal**.
6. Create and activate a virtual environment:
   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
   If PowerShell says scripts are disabled, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`,
   confirm with `Y`, and activate again.
7. Install the packages (needs internet once):
   ```powershell
   pip install -r requirements.txt
   ```
8. Start the application:
   ```powershell
   python run.py
   ```
   The first run creates `instance\crm.db` with demo data dated up to today.
9. Open http://127.0.0.1:5000 in your browser. Press `Ctrl+C` in the terminal to stop.

Shortcut: double-click `run.bat` (it does steps 6-8).

## Demo logins (password for all: `Demo@12345`)

| Username | Role | Can do |
|---|---|---|
| `admin` | Admin | Everything, plus users and privacy deletion |
| `supervisor` | Supervisor | Reassign, reports, exports, audit log, privacy export |
| `ashley`, `marcus`, `elena`, `jordan`, `sam` | Associate | Daily work; change only their own tickets and follow-ups |

## A 3-minute demo
1. Sign in as `supervisor`: dashboard, filters, then **Scenarios** and open case 8.
2. Sign in as `ashley`: **Tickets > New ticket**, customer `CUS-00020`, describe a double charge and watch the priority suggestion.
3. Log an outbound interaction, resolve the ticket, record feedback.
4. Back as `supervisor`: **Reports**, export Excel and PDF.

## Reproduce the figures in the documents
The shipped reports, screenshots and slides use a fixed snapshot (16 Dec 2026, 12:00 US Central).
Stop the app, then in PowerShell:
```powershell
python scripts\generate_data.py --date 2026-12-16 --force
$env:CRM_DEMO_NOW = "2026-12-16 12:00:00"
python run.py
```
`Remove-Item Env:CRM_DEMO_NOW` returns to the real clock. `--force` erases anything you entered.

## Tests
```powershell
python -m pytest -v
```

## Folder guide
| Path | Contents |
|---|---|
| `crm/` | Application: auth, SLA rules, services, validation, analytics, exports, `routes/` |
| `templates/`, `static/` | HTML, CSS, JavaScript, Chart.js (bundled, works offline) |
| `database/` | `schema.sql`, `seed_data.sql` (schema + data), `sample_queries.sql` |
| `data/` | Synthetic dataset as CSV |
| `scripts/` | Data generator and diagram generator (diagrams need Graphviz; the images are already included) |
| `tests/` | Automated tests and an optional browser walk-through |
| `reports/` | Sample Excel and PDF reports |
| `docs/` | Project documentation, testing report, diagrams, screenshots |
| `presentation/` | PowerPoint deck |

## Troubleshooting
| Problem | Fix |
|---|---|
| `py` or `python` not recognised | Reinstall Python with **Add to PATH**, restart VS Code |
| `ModuleNotFoundError` | Activate `.venv`, run step 7 again |
| Port 5000 already in use | Change `port=5000` in `run.py` |
| Want fresh demo data | `python scripts\generate_data.py --force` |
| Account locked | Wait 15 minutes, or regenerate the demo data |

## Before any real-world use
Change all passwords, remove demo accounts, run behind a production server with HTTPS, encrypt and back up the
database, and have a privacy/legal professional review contact and data-handling rules.

Third-party: Chart.js 4.4.1 (MIT licence, `static/vendor/chartjs-LICENSE.md`).
