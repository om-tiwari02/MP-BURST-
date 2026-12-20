"""Generate study notes for sourced options without letting a model edit the key."""
from verify_answers import SessionLocal, Question, export, json
from concurrent.futures import ThreadPoolExecutor
from google import genai
from google.genai import types
from app.services.reference_answers import ask
import os
import re


def explain(rows):
    prompt = """Write MPPSC study notes for these sourced exam keys. Each row contains ID, year,
question, options in ABCD order and accepted letter(s). Explain the fact or reasoning behind
the accepted answer in one concise sentence each in English and natural Hindi. Include the
calculation for maths. Do not restate the key as an explanation. If incomplete, contradictory or
uncertain skip the row. Output only JSON {"notes":[{"id":1,"en":"...","hi":"..."}]}.
""" + json.dumps(rows,ensure_ascii=False)
    try:
        with genai.Client(api_key=os.environ['GEMINI_API_KEY'],http_options=types.HttpOptions(timeout=90000)) as client:
            result = client.models.generate_content(model='gemini-3.5-flash-lite', contents=prompt,
                config=types.GenerateContentConfig(response_mime_type='application/json',temperature=0.15))
            return json.loads(result.text)['notes']
    except Exception as err:
        print('Gemini',type(err).__name__,getattr(err,'code',''))
        try:
            return ask(prompt)['notes']
        except Exception as exc:
            print('Groq',type(exc).__name__)
            return []


if __name__=='__main__':
    with SessionLocal() as db, ThreadPoolExecutor(2) as pool:
        db.expire_on_commit=False
        pending = [[q.id,q.year,q.question_en,q.options_en,q.answer] for q in db.query(Question)
                   .filter_by(verified=True).order_by(Question.id) if q.answer and q.source_urls and not q.explanation_en]
        db.commit()
        count = failures = 0
        for i in range(0,len(pending),40):
            batches = [pending[j:j+20] for j in range(i,min(i+40,len(pending)),20)]
            for batch,notes in zip(batches,pool.map(explain,batches)):
                ids = {row[0] for row in batch}
                failures = failures+1 if not notes else 0
                for item in notes or []:
                    if not isinstance(item,dict) or item.get('id') not in ids:
                        continue
                    en,hi = item.get('en'),item.get('hi')
                    if not en or not hi or not re.search('[ऀ-ॿ]',hi):
                        continue
                    q=db.get(Question,item['id'])
                    if not q.explanation_en:
                        q.explanation_en,q.explanation_hi=en,hi
                        count+=1
                db.commit()
            print('Notes saved',count,'of',len(pending))
            if failures>=4:
                break
        export(db)
