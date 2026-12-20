from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
import os
import datetime
import re
from ..services.exam import attempts as load_attempts, combined, deadline, expire, grade

from ..database import get_db
from ..storage import find
from ..models import Question, TestSession, TestAttempt, PaperEnum
from ..services.progress import build_progress
from .auth import get_current_user

router = APIRouter(tags=["views"])


def figure(q):
    if q.paper.value != "CSAT" or not q.source_urls:
        return None
    number = re.search(r"Q(\d+)$",q.source_urls[0]["title"])
    if not number:
        return None
    n = int(number[1])
    if q.year == 2025:
        n = 31 if 31 <= n <= 35 else 40 if 40 <= n <= 42 else n
    if n in {2024: {6,8,15,16,36}, 2025: {5,12,17,21,31,38,40,49}}.get(q.year,set()):
        return f"/static/figures/{q.year}-{n}.png"

# Set up templates directory
templates_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "templates")
templates = Jinja2Templates(directory=templates_dir)

@router.get("/", response_class=HTMLResponse)
def index(request: Request, db: Session = Depends(get_db)):
    if get_current_user(request, db):
        return RedirectResponse(url="/dashboard", status_code=303)
    return templates.TemplateResponse(request=request, name="index.html")

@router.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse(url="/login")
        
    sessions = find(db, TestSession, user_id=user.id, order="-start_time")
    return templates.TemplateResponse(request=request, name="dashboard.html", context={"sessions": sessions})

@router.get("/progress", response_class=HTMLResponse)
def progress(request: Request, paper: PaperEnum | None = None, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse(url="/login")
    return templates.TemplateResponse(request=request, name="progress.html", context={
        "progress": build_progress(db, user.id, paper),
        "selected_paper": paper.value if paper else "",
    })


@router.get("/test/{session_id}", response_class=HTMLResponse)
def take_test(request: Request, session_id: int, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse(url="/login")

    session = db.get(TestSession, session_id)
    if not session:
        return HTMLResponse("Test session not found", status_code=404)
    if session.user_id != user.id:
        return HTMLResponse("Not allowed to access this test", status_code=403)
        
    expire(db, session)
    if session.end_time:
        return RedirectResponse(f"/review/{session_id}")
    attempts = load_attempts(db, session, True)
    
    # We only want to send the question data, NOT the answers or confidence labels
    questions_data = []
    for att in attempts:
        q = att.question
        # Parse options if stored as string
        options_hi = q.options_hi
        options_en = q.options_en
        if isinstance(options_hi, str):
            import ast
            try:
                options_hi = ast.literal_eval(options_hi)
                options_en = ast.literal_eval(options_en)
            except:
                pass
                
        questions_data.append({
            "figure":figure(q),
            "id": q.id, "selected": att.user_answer,
            "question_hi": q.question_hi,
            "question_en": q.question_en,
            "options_hi": options_hi,
            "options_en": options_en
        })
        
    return templates.TemplateResponse(request=request, name="take_test.html", context={
        "session": session,
        "questions": questions_data,
        "first_paper": combined(session) and not session.second_started_at,
        "section": ("CSAT" if session.second_started_at else "GS1") if combined(session) else session.paper.value,
        "remaining_ms": max(0, int((deadline(session)-datetime.datetime.utcnow()).total_seconds()*1000)),
    })

@router.get("/review/{session_id}", response_class=HTMLResponse)
def review_test(request: Request, session_id: int, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse(url="/login")

    session = db.get(TestSession, session_id)
    if not session:
        return HTMLResponse("Test session not found", status_code=404)
    if session.user_id != user.id:
        return HTMLResponse("Not allowed to access this test", status_code=403)
        
    expire(db, session)
    if not session.end_time:
        return RedirectResponse(f"/test/{session_id}")
    grade(db, session)
    db.commit()
    attempts = load_attempts(db, session)
    
    # We need full data here, including answers and user attempts
    review_data = []
    for att in attempts:
        q = att.question
        options_hi = q.options_hi
        options_en = q.options_en
        if isinstance(options_hi, str):
            import ast
            try:
                options_hi = ast.literal_eval(options_hi)
                options_en = ast.literal_eval(options_en)
            except:
                pass
                
        review_data.append({
            "figure":figure(q),
            "id": q.id,
            "question_hi": q.question_hi,
            "question_en": q.question_en,
            "options_hi": options_hi,
            "options_en": options_en,
            "correct_answer": q.answer if q.verified else None, "paper":q.paper.value, "year":q.year, "topic":q.topic,
            "confidence": q.confidence.value if q.confidence else "unknown",
            "explanation_en": q.explanation_en,
            "explanation_hi": q.explanation_hi,
            "source_urls": q.source_urls or [],
            "user_answer": att.user_answer,
            "is_correct": att.is_correct
        })
        
    return templates.TemplateResponse(request=request, name="review_test.html", context={
        "session": session,
        "review_data": review_data
    })
