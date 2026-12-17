"""User administration and audit log."""
import re

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from .. import db
from ..auth import login_required
from ..util import audit
from ..validators import EMAIL_RE

bp = Blueprint("admin", __name__, url_prefix="/admin")


def strong(pw):
    return len(pw) >= 10 and re.search(r"[A-Z]", pw) and re.search(r"[a-z]", pw) and re.search(r"\d", pw)


@bp.route("/users", methods=["GET", "POST"])
@login_required(roles=("Admin",))
def users():
    if request.method == "POST":
        f = request.form
        if f.get("toggle"):
            uid = int(f["toggle"]) if f["toggle"].isdigit() else abort(400)
            if uid == g.user["associate_id"]:
                flash("You cannot deactivate yourself.", "error")
            else:
                db.execute("UPDATE associates SET active=1-active, failed_logins=0, locked_until=NULL "
                           "WHERE associate_id=?", (uid,))
                audit("TOGGLE_ACTIVE", "associate", uid)
        else:
            name, user = f.get("full_name", "").strip(), f.get("username", "").strip().lower()
            email, pw, role = f.get("email", "").strip().lower(), f.get("password", ""), f.get("role")
            if not name or not re.fullmatch(r"[a-z0-9._]{3,30}", user) or not EMAIL_RE.match(email) \
                    or role not in ("Admin", "Supervisor", "Associate"):
                flash("Check name, username, email and role.", "error")
            elif not strong(pw):
                flash("Password needs 10+ characters with upper case, lower case and a digit.", "error")
            elif db.query("SELECT 1 FROM associates WHERE username=? OR email=?", (user, email), one=True):
                flash("Username or email already exists.", "error")
            else:
                cur = db.execute("INSERT INTO associates(full_name,username,email,password_hash,role) "
                                 "VALUES(?,?,?,?,?)", (name, user, email, generate_password_hash(pw), role))
                audit("CREATE", "associate", cur.lastrowid, {"role": role})
                flash("User created.", "ok")
        db.commit()
        return redirect(url_for("admin.users"))
    return render_template("users.html", rows=db.query("SELECT * FROM associates ORDER BY associate_id"))


@bp.route("/audit")
@login_required(roles=("Admin", "Supervisor"))
def audit_log():
    rows = db.query("SELECT l.*, a.full_name who FROM audit_log l LEFT JOIN associates a USING(associate_id) "
                    "ORDER BY audit_id DESC LIMIT 300")
    return render_template("audit.html", rows=rows)
