"""Copy the local MP BURST database to an empty Atlas database, verify, then enable it."""
import argparse
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from dotenv import set_key
from bson import BSON
from pymongo.errors import PyMongoError
from pymongo.write_concern import WriteConcern

from app.database import SessionLocal, mongo_enabled
from app.mongo import MODELS, database, document, ensure_indexes
from app.models import LoginOTP

ROOT = Path(__file__).resolve().parents[1]


def snapshot(source):
    data = {}
    for model in MODELS:
        query = source.query(model)
        if model is LoginOTP:
            cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=1)
            query = query.filter(LoginOTP.last_sent_at > cutoff)
        docs = [document(row) for row in query]
        for doc in docs:
            BSON.encode(doc)
        data[model.__tablename__] = docs
    return data


def verify(target, data, session=None):
    for name, docs in data.items():
        actual = {d["_id"]: d for d in target[name].find({}, session=session)}
        expected = {d["_id"]: BSON.encode(d).decode() for d in docs}
        if actual != expected:
            raise RuntimeError(f"Data mismatch in {name}. No existing records will be overwritten.")
        if name != "login_otps":
            counter = target.counters.find_one({"_id": name}, session=session)
            if not counter or counter["value"] < max(expected, default=0):
                raise RuntimeError(f"Invalid counter for {name}.")


def copy_records(target, data, session):
    for name, docs in data.items():
        if docs:
            target[name].insert_many(docs, session=session)
        if name != "login_otps":
            target.counters.insert_one({"_id": name, "value": max((d["_id"] for d in docs), default=0)},
                                        session=session)
    verify(target, data, session)


def migrate(target, data):
    target.command("ping")
    if any(target[name].find_one({}, {"_id": 1}) for name in [*data, "counters"]):
        # An interrupted activation may have already committed a complete identical copy.
        verify(target, data)
        ensure_indexes(target)
        return
    ensure_indexes(target)
    target.counters.create_index("value")
    with target.client.start_session() as session:
        session.with_transaction(lambda tx: copy_records(target, data, tx),
                                 write_concern=WriteConcern("majority"))
    verify(target, data)


def migrate_local(args):
    if args.if_pending and (mongo_enabled() or os.getenv("MONGODB_MIGRATION_PENDING") != "1"):
        return
    if mongo_enabled() and not args.dry_run:
        database().command("ping")
        print("MongoDB is already enabled. No records changed.")
        return
    if not args.dry_run:
        try:
            target = database()
            target.command("ping")
        except PyMongoError:
            if not args.if_pending:
                raise
            print("Atlas is unreachable. Migration is pending and the app will continue using SQLite.")
            return
    with SessionLocal() as source:
        if not args.dry_run and source.get_bind().dialect.name == "sqlite":
            source.connection().exec_driver_sql("BEGIN IMMEDIATE")
        data = snapshot(source)
        print("Local records:", {name: len(docs) for name, docs in data.items()})
        if args.dry_run:
            return
        migrate(target, data)
        print("MongoDB copy verified, including all record IDs and fields.")
        if args.activate:
            set_key(str(ROOT / ".env"), "DB_BACKEND", "mongodb")
            set_key(str(ROOT / ".env"), "MONGODB_MIGRATION_PENDING", "0")
            print("MongoDB enabled for the next server start.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="Validate local records without contacting MongoDB")
    parser.add_argument("--activate", action="store_true", help="Set DB_BACKEND only after successful verification")
    parser.add_argument("--if-pending", action="store_true", help="Retry initial migration at server startup")
    args = parser.parse_args()
    migrate_local(args)


if __name__ == "__main__":
    try:
        main()
    except PyMongoError as exc:
        print("Atlas connection or migration failed:", type(exc).__name__, "code", getattr(exc, "code", None))
        print("Check the Atlas project IP access list and database user permissions. Storage settings unchanged.")
        raise SystemExit(1)
