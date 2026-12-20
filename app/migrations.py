from sqlalchemy import inspect, text

from .database import engine


def migrate_existing_schema() -> None:
    """Add columns introduced after the first local SQLite database was created."""
    inspector = inspect(engine)
    if "users" in inspector.get_table_names():
        user_columns = {column["name"] for column in inspector.get_columns("users")}
        with engine.begin() as connection:
            if "verified" not in user_columns:
                connection.execute(text("ALTER TABLE users ADD COLUMN verified BOOLEAN DEFAULT 0"))
                connection.execute(text("UPDATE users SET verified = 1"))
            if "auth_version" not in user_columns:
                connection.execute(text("ALTER TABLE users ADD COLUMN auth_version INTEGER NOT NULL DEFAULT 0"))

    inspector = inspect(engine)
    if "login_otps" in inspector.get_table_names():
        otp_columns = {column["name"] for column in inspector.get_columns("login_otps")}
        if "purpose" not in otp_columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE login_otps ADD COLUMN purpose VARCHAR NOT NULL DEFAULT 'registration'"))

    if "questions" in inspector.get_table_names():
        question_columns = {column["name"] for column in inspector.get_columns("questions")}
        additions = {
            "explanation_en": "TEXT",
            "explanation_hi": "TEXT",
            "source_urls": "JSON",
        }
        with engine.begin() as connection:
            for name, sql_type in additions.items():
                if name not in question_columns:
                    connection.execute(text(f"ALTER TABLE questions ADD COLUMN {name} {sql_type}"))

    inspector = inspect(engine)
    if "scheduled_tests" in inspector.get_table_names():
        if "exam_at" not in {c["name"] for c in inspector.get_columns("scheduled_tests")}:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE scheduled_tests ADD COLUMN exam_at TIMESTAMP"))
    if "test_sessions" in inspector.get_table_names():
        session_columns = {column["name"] for column in inspector.get_columns("test_sessions")}
        if "second_started_at" not in session_columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE test_sessions ADD COLUMN second_started_at TIMESTAMP"))
        if "time_limit_seconds" not in session_columns:
            with engine.begin() as connection:
                connection.execute(text("ALTER TABLE test_sessions ADD COLUMN time_limit_seconds INTEGER"))
