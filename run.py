"""Start the CRM:  python run.py   then open http://127.0.0.1:5000"""
import sys
from pathlib import Path

from crm import create_app
from crm.util import now

app = create_app()

if __name__ == "__main__":
    if not Path(app.config["DATABASE"]).exists():
        sys.path.insert(0, str(Path(__file__).parent / "scripts"))
        from generate_data import build
        print("First run: creating the demo database...")
        build(app.config["DATABASE"], now())
    print("US CRM running at http://127.0.0.1:5000  (Ctrl+C to stop)")
    app.run(host="127.0.0.1", port=5000, debug=False)
