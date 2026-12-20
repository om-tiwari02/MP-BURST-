"""MongoDB persistence for the web app. SQLAlchemy models also serve as typed records."""
from collections import defaultdict
from datetime import datetime
from enum import Enum
from functools import lru_cache
import os

from pymongo import MongoClient, ReturnDocument, UpdateOne
from pymongo.write_concern import WriteConcern

from .models import LoginOTP, Question, ScheduledTest, TestAttempt, TestSession, User

MODELS = (User, Question, TestSession, TestAttempt, ScheduledTest, LoginOTP)


@lru_cache(maxsize=1)
def database():
    uri = os.environ.get("MONGODB_URI")
    if not uri:
        raise RuntimeError("Set MONGODB_URI before enabling MongoDB.")
    client = MongoClient(uri, appname="MP BURST", serverSelectionTimeoutMS=12000,
                         connectTimeoutMS=8000, socketTimeoutMS=30000)
    db = client[os.getenv("MONGODB_DATABASE", "mpburst")]
    ensure_indexes(db)
    return db


def ensure_indexes(db):
    db.users.create_index("email", unique=True)
    db.users.update_many({"verified": {"$exists": False}}, {"$set": {"verified": True}})
    db.users.update_many({"auth_version": {"$exists": False}}, {"$set": {"auth_version": 0}})
    db.login_otps.update_many({"purpose": {"$exists": False}}, {"$set": {"purpose": "registration"}})
    db.questions.create_index([("paper", 1), ("verified", 1), ("year", 1)])
    db.questions.create_index([("paper", 1), ("subject", 1), ("topic", 1)])
    db.test_sessions.create_index([("user_id", 1), ("start_time", -1)])
    db.test_attempts.create_index([("session_id", 1), ("question_id", 1)], unique=True)
    db.scheduled_tests.create_index([("user_id", 1), ("due_at", 1)])
    db.login_otps.create_index("token_hash", unique=True)
    # Retain the hourly send limit after a code expires.
    db.login_otps.create_index("last_sent_at", expireAfterSeconds=3600)
    db.request_limits.create_index("expires_at", expireAfterSeconds=0)


def document(row):
    result = {}
    for column in row.__table__.columns:
        value = getattr(row, column.name)
        if isinstance(value, Enum):
            value = value.value
        if isinstance(value, datetime):
            value = value.replace(microsecond=value.microsecond // 1000 * 1000)
        result["_id" if column.primary_key else column.name] = value
    return result


def record(model, doc):
    values = {}
    for col in model.__table__.columns:
        value = doc.get("_id" if col.primary_key else col.name)
        enum = getattr(col.type, "enum_class", None)
        values[col.name] = enum(value) if enum and value is not None else value
    return model(**values)


class MongoStore:
    """One transaction per unit of work, with shared instances for grading and autosave."""

    def __init__(self, db):
        self.db = db
        self.session = db.client.start_session()
        self.loaded = {}

    @property
    def tx(self):
        if not self.session.in_transaction:
            self.session.start_transaction(write_concern=WriteConcern("majority"))
        return self.session

    def find(self, model, filters, sort=None, limit=0):
        cursor = self.db[model.__tablename__].find(filters, session=self.tx)
        if sort:
            cursor = cursor.sort(sort)
        if limit:
            cursor = cursor.limit(limit)
        result = []
        for doc in cursor:
            key = (model, doc["_id"])
            if key not in self.loaded:
                self.loaded[key] = (record(model, doc), doc)
            result.append(self.loaded[key][0])
        return result

    def get(self, model, pk):
        if (model, pk) in self.loaded:
            return self.loaded[model, pk][0]
        return next(iter(self.find(model, {"_id": pk}, limit=1)), None)

    def add(self, row):
        self.add_all([row])

    def add_all(self, rows):
        if not rows:
            return
        table = rows[0].__tablename__
        if table != "login_otps":
            last = self.db.counters.find_one_and_update(
                {"_id": table}, {"$inc": {"value": len(rows)}}, upsert=True,
                return_document=ReturnDocument.AFTER, session=self.tx)["value"]
            for index, row in enumerate(rows, last - len(rows) + 1):
                row.id = index
        for row in rows:
            if isinstance(row, TestSession):
                row.start_time = row.start_time or datetime.utcnow()
                row.score = row.score or 0.0
            elif isinstance(row, ScheduledTest) and row.confirmed is None:
                row.confirmed = False
        docs = [document(row) for row in rows]
        self.db[table].insert_many(docs, session=self.tx)
        for row, doc in zip(rows, docs):
            self.loaded[type(row), doc["_id"]] = (row, doc)

    def commit(self):
        changes = defaultdict(list)
        for (model, pk), (row, original) in self.loaded.items():
            fields = {key: val for key, val in document(row).items() if val != original.get(key)}
            if fields:
                changes[model.__tablename__].append(UpdateOne({"_id": pk}, {"$set": fields}))
        for table, updates in changes.items():
            self.db[table].bulk_write(updates, session=self.tx)
        if self.session.in_transaction:
            self.session.commit_transaction()
        self.loaded.clear()

    def rollback(self):
        if self.session.in_transaction:
            self.session.abort_transaction()
        self.loaded.clear()

    def close(self):
        self.session.end_session()
