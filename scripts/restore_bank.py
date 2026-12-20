"""Restore the exported scorable bank into a fresh database."""
from verify_answers import ROOT, SessionLocal, Question, json, migrate_existing_schema
from app.database import Base, engine

if __name__ == "__main__":
    Base.metadata.create_all(engine)
    migrate_existing_schema()
    with SessionLocal() as db:
        if db.query(Question).first():
            raise SystemExit("This database already contains questions. Restore requires an empty bank.")
        rows = json.loads((ROOT/"data"/"answer_key.json").read_text(encoding="utf8"))
        for row in rows:
            sources = row.pop("sources")
            db.add(Question(**row, verified=True, source_urls=sources))
        db.commit()
        print("Restored", len(rows), "questions")
