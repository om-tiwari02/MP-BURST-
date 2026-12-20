"""Apply transcribed MPPSC keys only to matching numbered questions."""
import json
import sys
import re
import pypdfium2
from pathlib import Path
from difflib import SequenceMatcher

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.ingest_pdfs import norm
from scripts.verify_answers import export
from app.database import SessionLocal
from app.models import Question, ConfidenceEnum, TestAttempt
from app.migrations import migrate_existing_schema

DATA = ROOT/'data'
def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))


def match(q, rows):
    text = norm(q.question_en)
    opts = [norm(s) for s in q.options_en]
    scores = []
    for n, row in rows.items():
        options = [norm(s) for s in row['options_en']]
        if opts != options and any(SequenceMatcher(None,a,b).ratio()<0.82 for a,b in zip(opts,options)):
            continue
        score = SequenceMatcher(None,text,norm(row['question_en']),autojunk=False).ratio()
        if score>=0.8:
            scores.append((score,n))
    scores.sort(reverse=True)
    if scores and (len(scores)==1 or scores[0][0]-scores[1][0]>.08):
        return scores[0][1]


def main():
    migrate_existing_schema()
    urls = read(DATA/'key_sources.json')
    with SessionLocal() as db:
        with pypdfium2.PdfDocument(DATA/'solved17.pdf') as pdf:
            raw = '\n'.join(page.get_textpage().get_text_bounded() for page in pdf)
        solutions = {}
        for num, body, ans in re.findall(r'(?m)^\s*(\d{1,3})\.\s*([\s\S]*?)Answer\s*\|\|\|\s*([A-D])',raw):
            parts = re.split(r'\s+[A-D]\.\s*',body)
            if len(parts)==5:
                solutions[int(num)] = dict(question_en=parts[0],options_en=parts[1:],answer=ans)
        for q in db.query(Question).filter_by(year=2017,paper='GS1'):
            manual = {
                'Which dynasty of Delhi Sultanate':(95,'A'), 'To study meiosis':(77,'C'),
                'The power of a lens':(70,'A'), 'In which of the following years were Olympics':(57,'B'),
                'The tenure of the Chairman':(43,'C'), "Who won the Men's Singles":(37,'B'),
                'In which post was the former':(26,'D'), 'When were the Fundamental Duties':(3,'C')
            }
            if q.question_en.startswith('The final match of IPL-9'):
                q.answer='A'
                q.verified=True
                q.source_urls=[dict(title='IPL 2016 final, Bengaluru',url='https://www.iplt20.com/matches/872a860b-6407-4dfc-83ce-041590fab755/royal-challengers-bangalore-vs-sunrisers-hyderabad')]
                continue
            for prefix,(number,letter) in manual.items():
                if q.question_en.startswith(prefix):
                    q.answer=letter
                    q.verified=True
                    q.source_urls=[dict(title=f'eVidyarthi 2017 · solved Q{number}',url=urls['2017'])]
            n = match(q,solutions)
            if n:
                q.answer=solutions[n]['answer']
                q.verified=True
                q.confidence=ConfidenceEnum.MEDIUM
                q.source_urls=[dict(title=f'eVidyarthi 2017 · solved Q{n}',url=urls['2017'])]
        db.commit()
        for name, key in read(DATA/'booklets.json').items():
            year, paper = name.split('-')
            key = key.replace(' ','')
            if len(key)!=100:
                raise ValueError(name)
            rows = {int(p.stem):read(p) for p in (DATA/'extraction'/name).glob('*.json')}
            used = set()
            group = 'B' if name=='2025-CSAT' else 'D' if year=='2026' else 'A'
            status = 'Provisional' if year in ('2019','2022','2025') else 'Final'
            special = {'2021':dict(X='AC',Y='BD',Z='ABC',W='CD'),
                       '2020':dict(X='AC',Y='AB',Z='AD',W='BC'),
                       '2023':dict(X='AC',Y='BD',W='BC',Z='CD',V='AD'),
                       '2026':dict(X='AC',Y='BD'), '2024':dict(X='BC')}
            questions = db.query(Question).filter_by(year=int(year),paper=paper).order_by(Question.id).all()
            if len(rows)==100:
                # Complete the bank from the printed set, preserving attempted and keyed rows.
                assigned = {}
                unmatched = []
                for q in questions:
                    number = match(q,rows)
                    if number and number not in assigned:
                        assigned[number]=q
                    else:
                        unmatched.append(q)
                if not any(q.source_urls or db.query(TestAttempt).filter_by(question_id=q.id).first() for q in unmatched):
                    for number in sorted(set(rows)-set(assigned)):
                        if unmatched:
                            q=unmatched.pop()
                            for field,value in rows[number].items():
                                setattr(q,field,value)
                        else:
                            q=Question(year=int(year),paper=paper,**rows[number])
                            questions.append(q)
                            db.add(q)
                        assigned[number]=q
                mapping={q:n for n,q in assigned.items()}
            else:
                mapping={}
            for index,q in enumerate(questions,1):
                n = index if year in ('2018','2026') and len(questions)==100 else (mapping.get(q) or match(q,rows))
                if not n or n in used:
                    continue
                used.add(n)
                if q.question_en.strip().upper()=='DELETED':
                    continue
                letter = key[n-1]
                ans = special.get(year,{}).get(letter,letter)
                if q.verified and q.answer and q.answer != ans:
                    print('conflict',name,n)
                    continue
                q.source_urls = [dict(title=f'MPPSC {year} {status} key · Set {group} · Q{n}',
                                      url=urls[year]+('#page=3' if paper=='CSAT' else '#page=1' if year in ('2018','2023') else '#page=2'))]
                if ans=='-':
                    q.answer = None
                    q.verified = False
                    q.explanation_en = 'MPPSC deleted this question from the final key. It carries no score.'
                    q.explanation_hi = 'आयोग ने अंतिम उत्तर कुंजी से यह प्रश्न हटा दिया है। इसके अंक नहीं जुड़ेंगे।'
                    continue
                q.answer = ans
                q.confidence = ConfidenceEnum.HIGH if status=='Final' else ConfidenceEnum.MEDIUM
                q.verified = True
            db.commit()
            print(name,len(used),'matched')
        export(db)


if __name__=='__main__':
    main()
