"""Build a resumable, search-backed bilingual answer bank."""
import sys
import re
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections import Counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.database import SessionLocal
from app.models import Question, ConfidenceEnum
from app.migrations import migrate_existing_schema
from app.services.answer_explainer import explain_question_from_web
from app.services.reference_answers import research


def lookup(q):
    try:
        result = research(q) if '--references' in sys.argv else explain_question_from_web(q)
        if (result["answer"] and result["sources"]
                and re.search("[a-zA-Z]", result["explanation_en"])
                and re.search("[ऀ-ॿ]", result["explanation_hi"])):
            return result
        return "missing evidence or explanation"
    except Exception as exc:
        return f"{type(exc).__name__} {getattr(exc, 'status_code', None) or getattr(exc, 'code', '')}"


def export(db):
    rows = [dict(id=q.id, year=q.year, paper=q.paper.value, subject=q.subject, topic=q.topic,
                 question_en=q.question_en, question_hi=q.question_hi,
                 options_en=q.options_en, options_hi=q.options_hi, answer=q.answer,
                 explanation_en=q.explanation_en, explanation_hi=q.explanation_hi,
                 sources=q.source_urls)
            for q in db.query(Question).filter_by(verified=True).order_by(Question.id)
            if q.answer and q.source_urls]
    path = ROOT / "data" / "answer_key.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf8")
    tmp.replace(path)
    print("Exported", len(rows), flush=True)


def main():
    migrate_existing_schema()
    errors = Counter()
    with SessionLocal() as db, ThreadPoolExecutor(max_workers=1 if '--references' in sys.argv else 2) as pool:
        db.expire_on_commit = False
        pending = [q for q in db.query(Question).order_by(Question.id)
                   if not q.verified and not q.source_urls]
        db.commit()
        print("Pending", len(pending))
        streak = 0
        for start in range(0, len(pending), 8):
            batch = pending[start:start+8]
            results = list(pool.map(lookup, batch))
            for q, result in zip(batch, results):
                if isinstance(result, str):
                    errors[result] += 1
                    streak += 1
                    continue
                q.answer = result["answer"]
                q.explanation_en = result["explanation_en"]
                q.explanation_hi = result["explanation_hi"]
                q.source_urls = result["sources"]
                q.confidence = ConfidenceEnum.MEDIUM
                q.verified = True
                streak = 0
            db.commit()
            print(start+len(batch), "processed, pending reasons", dict(errors), flush=True)
            if start % 40 == 0:
                export(db)
            if streak >= 24 or any("429" in err for err in errors):
                break
        export(db)


if __name__ == "__main__":
    main()
