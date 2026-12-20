import os
from dotenv import load_dotenv
from pathlib import Path

load_dotenv()

from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

# Default to SQLite for local development if DATABASE_URL is not set
SQLALCHEMY_DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./sql_app.db")
if SQLALCHEMY_DATABASE_URL.startswith("sqlite:///./"):
    local_db = Path(__file__).resolve().parents[1] / SQLALCHEMY_DATABASE_URL.removeprefix("sqlite:///./")
    SQLALCHEMY_DATABASE_URL = "sqlite:///" + local_db.as_posix()

# For SQLite, we need connect_args={"check_same_thread": False}
connect_args = {}
if SQLALCHEMY_DATABASE_URL.startswith("sqlite"):
    connect_args = {"check_same_thread": False}

engine = create_engine(
    SQLALCHEMY_DATABASE_URL, connect_args=connect_args
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def mongo_enabled():
    return os.getenv("DB_BACKEND", "sqlite").lower() == "mongodb"

def get_db():
    if mongo_enabled():
        from .mongo import MongoStore, database
        db = MongoStore(database())
    else:
        db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
