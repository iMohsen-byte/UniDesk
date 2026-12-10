import secrets
import hashlib
import os
import sqlite3

from attachments import save_attachment, UPLOAD_FOLDER
from flask import send_from_directory, abort

from pathlib import Path
from functools import wraps
from datetime import timedelta

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session
)

from dotenv import load_dotenv
from werkzeug.security import check_password_hash
from flask_wtf.csrf import CSRFProtect
from notifications import send_telegram_notification

load_dotenv()

app = Flask(__name__)

app.config.update(
    SECRET_KEY=os.environ["SECRET_KEY"],
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    PERMANENT_SESSION_LIFETIME=timedelta(hours=8)
)

app.config["MAX_CONTENT_LENGTH"] = 6 * 1024 * 1024

csrf = CSRFProtect(app)

ADMIN_USERNAME = os.environ["ADMIN_USERNAME"]
ADMIN_PASSWORD_HASH = os.environ["ADMIN_PASSWORD_HASH"]


DATABASE = Path(__file__).resolve().parent / "unidesk.db"

CATEGORIES = [
    "Network / Internet",
    "Computer / Hardware",
    "Printer / Scanner",
    "Projector / Classroom",
    "Software",
    "Account / Login",
    "Other"
]

PRIORITIES = ["Low", "Normal", "Urgent"]




def init_db():
    with sqlite3.connect(DATABASE) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                department TEXT NOT NULL,
                room TEXT NOT NULL,
                category TEXT NOT NULL,
                priority TEXT NOT NULL DEFAULT 'Normal',
                description TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Open',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                tracking_hash TEXT,
                attachment TEXT
            )
        """)

        columns = conn.execute(
            "PRAGMA table_info(tickets)"
        ).fetchall()

        column_names = [column[1] for column in columns]

        if "tracking_hash" not in column_names:
            conn.execute("""
                ALTER TABLE tickets
                ADD COLUMN tracking_hash TEXT
            """)

        if "attachment" not in column_names:
            conn.execute("""
                ALTER TABLE tickets
                ADD COLUMN attachment TEXT
            """)




def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):

        if not session.get("logged_in"):
            return redirect(url_for("login"))

        return view(*args, **kwargs)

    return wrapped_view


@app.route("/login", methods=["GET", "POST"])
def login():

    if session.get("logged_in"):
        return redirect(url_for("dashboard"))

    error = None

    if request.method == "POST":

        username = request.form.get("username", "")
        password = request.form.get("password", "")

        if (
            username == ADMIN_USERNAME
            and check_password_hash(
                ADMIN_PASSWORD_HASH, password
            )
        ):
            session.clear()
            session["logged_in"] = True
            session.permanent = True

            return redirect(url_for("dashboard"))

        error = "Invalid username or password."

    return render_template("login.html", error=error)


@app.route("/logout", methods=["POST"])
@login_required
def logout():

    session.clear()

    return redirect(url_for("login"))




@app.route("/")
def home():
    return render_template("index.html")


@app.route("/submit", methods=["GET", "POST"])
def submit_ticket():

    if request.method == "POST":

        fields = [
            "name", "email", "department", "room",
            "category", "priority", "description"
        ]

        data = {
            field: request.form.get(field, "").strip()
            for field in fields
        }

        if not all(data.values()):
            return "All fields are required.", 400

        if data["category"] not in CATEGORIES:
            return "Invalid category.", 400

        if data["priority"] not in PRIORITIES:
            return "Invalid priority.", 400

        limits = {
            "name": 150,
            "email": 254,
            "department": 150,
            "room": 30,
            "description": 2000
        }

        for field, limit in limits.items():
            if len(data[field]) > limit:
                return f"{field} is too long.", 400
        
        try:
            attachment = save_attachment(
                request.files.get("attachment")
            )

        except ValueError as error:
            return render_template(
                "submit.html",
                error=str(error)
            ), 400

        tracking_code = secrets.token_hex(8).upper()

        tracking_hash = hashlib.sha256(
            tracking_code.encode("utf-8")
        ).hexdigest()


        
        try:
            with sqlite3.connect(DATABASE) as conn:
                cursor = conn.execute("""
                    INSERT INTO tickets
                    (name, email, department, room,
                     category, priority, description,
                     tracking_hash, attachment)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    *tuple(data[field] for field in fields),
                    tracking_hash,
                    attachment
                ))

                ticket_id = cursor.lastrowid

        except sqlite3.Error:
            if attachment:
                (UPLOAD_FOLDER / attachment).unlink(
                    missing_ok=True
                )

            app.logger.exception("Failed to save ticket.")
            return "Unable to save support request.", 500

        message = (
            "🔔 New IT Support Request\n\n"
            f"Ticket: UD-{ticket_id:04d}\n"
            f"Category: {data['category']}\n"
            f"Priority: {data['priority']}\n"
            "Status: Open\n\n"
            "Sign in to your UniDesk dashboard "
            "to view the full request."
        )


        notification_sent = send_telegram_notification(message)

        if not notification_sent:
            app.logger.warning(
                "Notification failed for ticket %s",
                ticket_id
            )
            
        return render_template(
            "success.html",
            ticket_id=ticket_id,
            tracking_code=tracking_code
        )


    return render_template("submit.html")



@app.route("/dashboard")
@login_required
def dashboard():

    search = request.args.get("search", "").strip()
    status = request.args.get("status", "")
    priority = request.args.get("priority", "")
    category = request.args.get("category", "")

    allowed_statuses = [
        "Open", "In Progress", "Resolved"
    ]

    query = "SELECT * FROM tickets WHERE 1=1"
    params = []

    # Search tickets
    if search:
        keyword = f"%{search}%"

        query += """
            AND (
                printf('UD-%04d', id) LIKE ?
                OR name LIKE ?
                OR email LIKE ?
                OR department LIKE ?
                OR room LIKE ?
                OR description LIKE ?
                OR category LIKE ?
            )
        """

        params.extend([keyword] * 7)

    # Filter by status
    if status in allowed_statuses:
        query += " AND status = ?"
        params.append(status)

    # Filter by priority
    if priority in PRIORITIES:
        query += " AND priority = ?"
        params.append(priority)

    # Filter by category
    if category in CATEGORIES:
        query += " AND category = ?"
        params.append(category)

    query += " ORDER BY id DESC"

    with sqlite3.connect(DATABASE) as conn:
        conn.row_factory = sqlite3.Row

        tickets = conn.execute(
            query, params
        ).fetchall()

        all_tickets = conn.execute(
            "SELECT status FROM tickets"
        ).fetchall()

    stats = {
        "total": len(all_tickets),
        "open": sum(
            t["status"] == "Open"
            for t in all_tickets
        ),
        "in_progress": sum(
            t["status"] == "In Progress"
            for t in all_tickets
        ),
        "resolved": sum(
            t["status"] == "Resolved"
            for t in all_tickets
        )
    }

    return render_template(
        "dashboard.html",
        tickets=tickets,
        stats=stats,
        search=search,
        selected_status=status,
        selected_priority=priority,
        selected_category=category,
        categories=CATEGORIES,
        priorities=PRIORITIES,
        statuses=allowed_statuses
    )


@app.route("/ticket/<int:ticket_id>/status", methods=["POST"])
@login_required
def update_status(ticket_id):

    new_status = request.form.get("status")

    allowed_statuses = [
        "Open",
        "In Progress",
        "Resolved"
    ]

    if new_status not in allowed_statuses:
        return "Invalid ticket status.", 400

    with sqlite3.connect(DATABASE) as conn:

        cursor = conn.execute("""
            UPDATE tickets
            SET status = ?
            WHERE id = ?
        """, (new_status, ticket_id))

        if cursor.rowcount == 0:
            return "Ticket not found.", 404

    return redirect(url_for("dashboard"))



@app.route("/track", methods=["GET", "POST"])
def track_ticket():

    ticket = None
    error = None

    if request.method == "POST":

        ticket_number = request.form.get(
            "ticket_number", ""
        ).strip().upper()

        tracking_code = request.form.get(
            "tracking_code", ""
        ).strip().upper()

        try:
            if not ticket_number.startswith("UD-"):
                raise ValueError

            ticket_id = int(ticket_number[3:])

            if not 1 <= ticket_id <= 9223372036854775807:
                raise ValueError

        except ValueError:
            return render_template(
                "track.html",
                ticket=None,
                error="Invalid ticket number or tracking code."
            )

        if len(tracking_code) == 16:

            tracking_hash = hashlib.sha256(
                tracking_code.encode("utf-8")
            ).hexdigest()

            with sqlite3.connect(DATABASE) as conn:
                conn.row_factory = sqlite3.Row

                ticket = conn.execute("""
                    SELECT id, category, priority,
                           status, created_at
                    FROM tickets
                    WHERE id = ?
                    AND tracking_hash = ?
                """, (
                    ticket_id,
                    tracking_hash
                )).fetchone()

        if ticket is None:
            error = "Invalid ticket number or tracking code."

    return render_template(
        "track.html",
        ticket=ticket,
        error=error
    )


@app.route("/attachments/<int:ticket_id>")
@login_required
def view_attachment(ticket_id):

    with sqlite3.connect(DATABASE) as conn:
        ticket = conn.execute("""
            SELECT attachment
            FROM tickets
            WHERE id = ?
        """, (ticket_id,)).fetchone()

    if not ticket or not ticket[0]:
        abort(404)

    response = send_from_directory(
        UPLOAD_FOLDER,
        ticket[0],
        mimetype="image/jpeg"
    )

    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"

    return response



init_db()

if __name__ == "__main__":
    app.run(debug=True)
