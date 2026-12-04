import os

from dotenv import load_dotenv
from flask import Flask, render_template

from routes.auth import auth_bp
from routes.chat import chat_bp
from routes.notes import notes_bp
from routes.reminders import reminders_bp
from routes.events import events_bp

load_dotenv()


def create_app():
    app = Flask(__name__)
    secret_key = os.getenv("FLASK_SECRET_KEY")
    if not secret_key:
        raise RuntimeError("FLASK_SECRET_KEY must be set in the environment.")

    app.config.update(
        SECRET_KEY=secret_key,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )

    @app.get("/")
    def home():
        return render_template("index.html")

    app.register_blueprint(auth_bp)
    app.register_blueprint(chat_bp)
    app.register_blueprint(notes_bp)
    app.register_blueprint(reminders_bp)
    app.register_blueprint(events_bp)
    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True)