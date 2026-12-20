"""Manual UI check: npm install --prefix .ui-tools playwright-core, then run this module."""
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from app.database import get_db
from app.storage import find
from app.models import User
from app.services.auth import create_access_token
from app.routers.views import templates

source = get_db()
try:
    db = next(source)
    user = find(db, User, limit=1)[0]
    token = create_access_token({'sub':user.email, 'ver':user.auth_version or 0})
finally:
    source.close()

sample=templates.get_template('take_test.html').render(
    session=SimpleNamespace(id=999999,session_type=SimpleNamespace(value='Practice')),
    section='GS1',first_paper=False,remaining_ms=720000,
    questions=[dict(id=999999,question_en='Choose the correct option.',question_hi='Choose the correct option in Hindi.',options_en=['One','Two','Three','Four'],options_hi=['One','Two','Three','Four'],selected=None,figure=None)])
review=templates.get_template('review_test.html').render(
    session=SimpleNamespace(id=999999,score=2,total_questions=2),
    review_data=[dict(id=i,question_en='Review example',question_hi='Review example',
        options_en=['One','Two','Three','Four'],options_hi=['One','Two','Three','Four'],
        correct_answer='A',user_answer='A' if i==1 else 'B',is_correct=i==1,
        paper='GS1',year=2026,topic='Example',figure=None,explanation_en='',explanation_hi='',source_urls=[])
        for i in [1,2]])
result=subprocess.run(['node','scripts/check_ui.cjs'],input=json.dumps({'token':token,'sample':sample,'review':review}),text=True,capture_output=True,timeout=120)
print(result.stdout)
if result.returncode: print(result.stderr)
raise SystemExit(result.returncode)
