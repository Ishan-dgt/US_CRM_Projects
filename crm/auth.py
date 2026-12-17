"""Login/logout, role-based access, CSRF protection and account lockout."""
import functools
import hmac
import secrets
from datetime import timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from . import db
from .util import audit, now, parse, ts

bp = Blueprint("auth", __name__)
MAX_ATTEMPTS, LOCK_MINUTES = 5, 15


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


def login_required(view=None, roles=None):
    def decorate(fn):
        @functools.wraps(fn)
        def wrapped(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("auth.login"))
            if roles and g.user["role"] not in roles:
                abort(403)
            return fn(*args, **kwargs)
        return wrapped
    return decorate(view) if view else decorate


def can_edit_ticket(ticket):
    return g.user["role"] in ("Admin", "Supervisor") or ticket["assigned_to"] == g.user["associate_id"]


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = db.query("SELECT * FROM associates WHERE username=? AND active=1",
                        (request.form.get("username", "").strip().lower(),), one=True)
        if user and user["locked_until"] and parse(user["locked_until"]) > now():
            flash(f"Account locked after repeated failures. Try again in {LOCK_MINUTES} minutes.", "error")
        elif user and check_password_hash(user["password_hash"], request.form.get("password", "")):
            session.clear()
            session.permanent = True
            session["uid"] = user["associate_id"]
            db.execute("UPDATE associates SET failed_logins=0, locked_until=NULL WHERE associate_id=?",
                       (user["associate_id"],))
            audit("LOGIN", "associate", user["associate_id"], user_id=user["associate_id"])
            db.commit()
            return redirect(url_for("insights.dashboard"))
        else:
            if user:
                fails = user["failed_logins"] + 1
                lock = ts(now() + timedelta(minutes=LOCK_MINUTES)) if fails >= MAX_ATTEMPTS else None
                db.execute("UPDATE associates SET failed_logins=?, locked_until=? WHERE associate_id=?",
                           (0 if lock else fails, lock, user["associate_id"]))
                audit("LOGIN_FAILED", "associate", user["associate_id"], user_id=user["associate_id"])
                db.commit()
            flash("Invalid username or password.", "error")
    return render_template("login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    if g.user:
        audit("LOGOUT", "associate", g.user["associate_id"])
        db.commit()
    session.clear()
    return redirect(url_for("auth.login"))


def init_app(app):
    app.register_blueprint(bp)

    @app.before_request
    def load_user_and_check_csrf():
        uid = session.get("uid")
        g.user = db.query("SELECT * FROM associates WHERE associate_id=? AND active=1", (uid,), one=True) if uid else None
        if request.method == "POST":
            sent = request.form.get("csrf_token", "")
            if not hmac.compare_digest(sent.encode(), session.get("csrf", "-").encode()):
                abort(400, "Your form expired. Go back, reload the page and try again.")

    @app.after_request
    def security_headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        if g.get("user"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    app.jinja_env.globals["csrf_token"] = csrf_token
