"""Resume numbered PDF extraction without deleting a partial year."""
import sys
import re
import json
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from google import genai
from google.genai import types

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.database import SessionLocal, Base, engine
from app.models import Question, PaperEnum
from app.migrations import migrate_existing_schema
from app.services.llm_structurer import StructuredQuestion


def norm(s):
    return re.sub(r'[\W_]+', '', s.casefold())


def process_pdf(pdf_path):
    path = Path(pdf_path)
    year, code = path.stem.split("-")
    paper = PaperEnum(code)
    year = int(year)
    with SessionLocal() as db:
        existing = db.query(Question).filter_by(year=year, paper=paper).order_by(Question.id).all()
        if len(existing) >= 100 and not (year==2026 and any(not q.question_hi for q in existing)):
            return 0
        db.expunge_all()
    cache = ROOT / 'data' / 'extraction' / path.stem
    cache.mkdir(exist_ok=True, parents=True)
    print(path.stem, len(existing), 'already stored', flush=True)
    with genai.Client(api_key=os.environ['GEMINI_API_KEY'], http_options=types.HttpOptions(timeout=150000)) as client:
        file = client.files.upload(file=str(path))
        try:
            size = 5 if path.stem == "2025-CSAT" else 25
            for start in range(1, 101, size):
                missing = [n for n in range(start, start+size) if not (cache / f'{n}.json').exists()]
                if not missing:
                    continue
                prompt = f"""Transcribe MPPSC {year} {code} printed question numbers {missing} only.
Return JSON object questions array. Each entry has number (integer), question_en, question_hi,
options_en and options_hi (four strings each in ABCD order without letters), subject, topic,
estimated_difficulty. Include all shared passages, tables and describe diagrams exactly for each
dependent question. For Hindi grammar provide a transliteration with meaning in English.
Use nonempty strings for all fields, including diagram descriptions in option strings.
Translate if needed. Skip unreadable items. Never invent data."""
                try:
                    response = client.models.generate_content(model=os.getenv('PDF_MODEL','gemini-3.5-flash-lite'),
                        contents=[prompt,file], config=types.GenerateContentConfig(
                            response_mime_type='application/json',temperature=0.1))
                    for row in json.loads(response.text)['questions']:
                        try:
                            n = int(row['number'])
                            q = StructuredQuestion.model_validate(row)
                        except (ValueError, TypeError, KeyError):
                            continue
                        if n not in missing:
                            continue
                        if all(s.strip() for s in [q.question_en,q.question_hi,q.subject,q.topic,*q.options_en,*q.options_hi]):
                            (cache / f'{n}.json').write_text(q.model_dump_json(),encoding='utf8')
                    print(path.stem, start, len(list(cache.glob('*.json'))), 'cached', flush=True)
                except Exception as err:
                    print(path.stem, start, type(err).__name__, getattr(err,'code',''), flush=True)
                    if getattr(err,'code',None) == 429:
                        break
        finally:
            client.files.delete(name=file.name)
    # Match legacy questions to their numbered counterparts before inserting gaps.
    rows = {int(p.stem): json.loads(p.read_text(encoding='utf8')) for p in cache.glob('*.json')}
    if len(existing)>=100:
        return 0
    if existing and len(rows) < 100:
        print(path.stem, 'waiting for complete numbered set before merging')
        return 0
    def similarity(old, new):
        def ratio(a,b):
            return SequenceMatcher(None,norm(a),norm(b),autojunk=False).ratio()
        return ratio(old.question_en,new['question_en']) + ratio(' '.join(old.options_en),' '.join(new['options_en']))
    remaining = set(rows)
    for old in existing:
        if not remaining:
            break
        best = max(remaining,key=lambda n:similarity(old,rows[n]))
        if similarity(old,rows[best]) < 1.1:
            print(path.stem, 'needs manual match for', old.id)
            return 0
        remaining.remove(best)
    with SessionLocal() as db:
        if db.query(Question).filter_by(year=year,paper=paper).count() != len(existing):
            return 0
        db.add_all(Question(year=year,paper=paper,**rows[n]) for n in sorted(remaining))
        db.commit()
    print(path.stem,'added',len(remaining),flush=True)
    return len(remaining)


def run(path):
    try:
        return process_pdf(path)
    except Exception as err:
        print(path.name,type(err).__name__,getattr(err,'code',''),flush=True)
        return 0


if __name__ == '__main__':
    Base.metadata.create_all(engine)
    migrate_existing_schema()
    files = sorted((ROOT/'data'/'pyq_raw').glob('*.pdf'),key=lambda p: ('CSAT' not in p.name,p.name))
    with ThreadPoolExecutor(max_workers=2) as pool:
        print('Added', sum(pool.map(run,files)))
