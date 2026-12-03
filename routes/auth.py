import logging
import re
from functools import wraps

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from mysql.connector import Error, IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from config.database import get_db_connection

auth_bp = Blueprint("auth", __name__)
logger = logging.getLogger(__name__)
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _log_database_error(operation, error):
    logger.error(
        "Database error during %s (errno=%s, SQLSTATE=%s).",
        operation,
        error.errno,
        error.sqlstate,
    )


def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)

    return wrapped_view


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("register.html")

    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    confirm_password = request.form.get("confirm_password", "")

    if not all((full_name, email, password, confirm_password)):
        flash("Please complete all fields.", "error")
        return render_template(
            "register.html", full_name=full_name, email=email
        )

    if not EMAIL_PATTERN.fullmatch(email):
        flash("Enter a valid email address.", "error")
        return render_template(
            "register.html", full_name=full_name, email=email
        )

    if password != confirm_password:
        flash("Passwords do not match.", "error")
        return render_template(
            "register.html", full_name=full_name, email=email
        )

    connection = get_db_connection()
    if connection is None:
        flash("The service is temporarily unavailable. Please try again.", "error")
        return render_template(
            "register.html", full_name=full_name, email=email
        ), 503

    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT id FROM users WHERE email = %s LIMIT 1", (email,))
        if cursor.fetchone():
            flash("An account with that email already exists.", "error")
            return render_template(
                "register.html", full_name=full_name, email=email
            )

        password_hash = generate_password_hash(password)
        cursor.execute(
            """
            INSERT INTO users (full_name, email, password_hash, created_at)
            VALUES (%s, %s, %s, CURRENT_TIMESTAMP)
            """,
            (full_name, email, password_hash),
        )
        connection.commit()
    except IntegrityError as error:
        if error.errno == 1062:
            flash("An account with that email already exists.", "error")
            return render_template(
                "register.html", full_name=full_name, email=email
            )
        _log_database_error("registration", error)
        flash("We could not create your account. Please try again.", "error")
        return render_template(
            "register.html", full_name=full_name, email=email
        ), 503
    except Error as error:
        _log_database_error("registration", error)
        flash("We could not create your account. Please try again.", "error")
        return render_template(
            "register.html", full_name=full_name, email=email
        ), 503
    finally:
        try:
            if cursor is not None:
                cursor.close()
        finally:
            connection.close()

    flash("Your account is ready. Please log in.", "success")
    return redirect(url_for("auth.login"))


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html")

    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    if not email or not password:
        flash("Email and password are required.", "error")
        return render_template("login.html", email=email)

    connection = get_db_connection()
    if connection is None:
        flash("The service is temporarily unavailable. Please try again.", "error")
        return render_template("login.html", email=email), 503

    cursor = None
    try:
        cursor = connection.cursor()
        cursor.execute(
            """
            SELECT id, full_name, password_hash
            FROM users
            WHERE email = %s
            LIMIT 1
            """,
            (email,),
        )
        user = cursor.fetchone()
    except Error as error:
        _log_database_error("login", error)
        flash("We could not sign you in right now. Please try again.", "error")
        return render_template("login.html", email=email), 503
    finally:
        try:
            if cursor is not None:
                cursor.close()
        finally:
            connection.close()

    if user is None or not check_password_hash(user[2], password):
        flash("Invalid email or password.", "error")
        return render_template("login.html", email=email)

    session.clear()
    session["user_id"] = user[0]
    session["user_name"] = user[1]
    return redirect(url_for("auth.dashboard"))


@auth_bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@auth_bp.get("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html", user_name=session["user_name"])
