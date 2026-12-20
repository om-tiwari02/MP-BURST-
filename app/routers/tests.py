from fastapi import APIRouter, Depends, HTTPException, status, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
import random

from ..database import get_db
from ..storage import find, one, eligible, insert_session, used_questions
from ..models import Question, TestSession, TestAttempt, TestSessionType, PaperEnum, ScheduledTest
from ..schemas import TestCreate, TestSubmit
from .auth import get_current_user
from ..services.exam import attempts as section_attempts, finish_section, deadline, combined
from datetime import datetime

router = APIRouter(prefix="/api/tests", tags=["tests"])


@router.get("/options")
def test_options(request: Request, paper: PaperEnum, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(401, "Sign in first")
    used = used_questions(db, user.id)
    for plan in find(db, ScheduledTest, user_id=user.id, confirmed=True, session_id=None):
        used.update(plan.question_ids)
    rows = eligible(db, paper)
    counts = {}
    for r in rows:
        key = (r.year, r.subject, r.topic)
        item = counts.setdefault(key, dict(year=r.year, subject=r.subject, topic=r.topic, total=0, unused=0))
        item['total'] += 1
        item['unused'] += int(r.id not in used)
    topic_frequency = {}
    topics_by_subject = {}
    for row in rows:
        if row.topic:
            topic_frequency[row.topic] = topic_frequency.get(row.topic, 0) + 1
            if row.subject:
                topics_by_subject.setdefault(row.subject, set()).add(row.topic)
    return {
        "years": sorted({row.year for row in rows if row.year}, reverse=True),
        "subjects": sorted({row.subject for row in rows if row.subject}),
        "topics": sorted({row.topic for row in rows if row.topic}),
        "topics_by_subject": {key: sorted(value) for key, value in topics_by_subject.items()},
        "topic_frequency": topic_frequency,
        "available": len(rows), "counts":list(counts.values()),
    }

@router.post("/generate", response_model=dict)
def generate_test(request: Request, config: TestCreate, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    user_id = user.id
    
    if config.test_type == TestSessionType.YEAR and not config.year:
        raise HTTPException(422, "Choose a year for a year-wise test.")
    if config.test_type == TestSessionType.TOPIC and not config.subject:
        raise HTTPException(422, "Choose a subject for a topic-wise test.")

    if config.count is not None and config.count < 1:
        raise HTTPException(status_code=422, detail="Question count must be at least 1.")

    # A question used in any previous test by this user is not offered again.
    used_ids = used_questions(db, user_id)
    for plan in find(db, ScheduledTest, user_id=user_id, confirmed=True, session_id=None):
        used_ids.update(plan.question_ids)
    if config.test_type == TestSessionType.MOCK:
        papers = {p: eligible(db, p, exclude=used_ids) for p in (PaperEnum.GS1, PaperEnum.CSAT)}
        if any(len(papers[paper]) < 100 for paper in papers):
            raise HTTPException(
                status_code=409,
                detail=("A full MPPSC mock needs 100 unused GS1 and 100 unused CSAT questions. "
                        f"Available now: GS1 {len(papers[PaperEnum.GS1])}/100, "
                        f"CSAT {len(papers[PaperEnum.CSAT])}/100. Ingest the missing papers first."),
            )
        questions = random.sample(papers[PaperEnum.GS1], 100) + random.sample(papers[PaperEnum.CSAT], 100)

        requested_count = 200
    else:
        topic_test = config.test_type == TestSessionType.TOPIC
        questions = eligible(db, config.paper, exclude=used_ids,
            year=config.year if config.test_type == TestSessionType.YEAR else None,
            subjects=[config.subject] if topic_test else None,
            topics=[config.topic] if topic_test and config.topic else None)
        requested_count = config.count or len(questions)
        
    if requested_count < 1:
        raise HTTPException(status_code=404, detail="No unused questions match these filters.")
    if len(questions) < requested_count:
        raise HTTPException(
            status_code=409,
            detail=f"Only {len(questions)} unused matching questions are available; {requested_count} requested. Ingest more papers or choose a smaller count/filter."
        )
        
    # Sample if count is specified
    if config.test_type != TestSessionType.MOCK:
        questions = random.sample(questions, requested_count)

    # MPPSC prelims has two 100-question papers, each allotted 120 minutes.
    time_limit_seconds = len(questions) * 72
    time_limit_minutes = (time_limit_seconds + 59) // 60
        
    # Create test session
    session = TestSession(
        user_id=user_id,
        session_type=config.test_type,
        paper=config.paper,
        total_questions=len(questions),
        time_limit_minutes=time_limit_minutes,
        time_limit_seconds=time_limit_seconds,
    )
    insert_session(db, session, [q.id for q in questions])
    db.commit()
    
    return {
        "session_id": session.id,
        "total_questions": len(questions),
        "time_limit_minutes": time_limit_minutes,
        "time_limit_seconds": time_limit_seconds,
    }

@router.post("/{session_id}/retest", response_model=dict)
def retest(session_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(401, "Not authenticated")
    original = one(db, TestSession, id=session_id, user_id=user.id)
    if not original:
        raise HTTPException(404, "Test session not found")
    if not original.end_time:
        raise HTTPException(409, "Complete this test before starting a retest.")
    rows = section_attempts(db, original)
    if not rows or any(row.question is None for row in rows):
        raise HTTPException(409, "The questions for this test are no longer available.")

    def shuffled(group):
        ids = [row.question_id for row in group]
        result = random.sample(ids, len(ids))
        # Even if the shuffle picks the old order, make multi-question retests differ.
        if len(result) > 1 and result == ids:
            result = result[1:] + result[:1]
        return result

    if combined(original):
        question_ids = shuffled([a for a in rows if a.question.paper == PaperEnum.GS1])
        question_ids += shuffled([a for a in rows if a.question.paper == PaperEnum.CSAT])
    else:
        question_ids = shuffled(rows)
    seconds = original.time_limit_seconds or (
        original.time_limit_minutes * 60 if original.time_limit_minutes else len(rows) * 72
    )
    session = TestSession(
        user_id=user.id, session_type=original.session_type, paper=original.paper,
        total_questions=len(question_ids), time_limit_seconds=seconds,
        time_limit_minutes=(seconds + 59) // 60,
    )
    insert_session(db, session, question_ids)
    db.commit()
    return {"session_id": session.id, "total_questions": session.total_questions,
            "time_limit_seconds": seconds, "time_limit_minutes": session.time_limit_minutes}


@router.post("/{session_id}/submit", response_model=dict)
@router.post("/{session_id}/save", response_model=dict)
def submit_test(
    session_id: int,
    payload: TestSubmit,
    request: Request,
    db: Session = Depends(get_db)
):
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")

    session = db.get(TestSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Test session not found")
    if session.user_id != user.id:
        raise HTTPException(status_code=403, detail="Not allowed to submit this test")
        
    if session.end_time:
        return {"finished": True, "score": session.score, "session_id": session.id}
    now = datetime.utcnow()
    if combined(session):
        current = "CSAT" if session.second_started_at else "GS1"
        if request.query_params.get("section", current) != current:
            return {"finished":False}
    if now < deadline(session):
        rows = {a.question_id:a for a in section_attempts(db, session, True)}
        for item in payload.answers:
            if item.question_id not in rows or item.answer.upper() not in ("A","B","C","D"):
                raise HTTPException(422, "Invalid question or option for this section")
            rows[item.question_id].user_answer = item.answer.upper()
        if request.url.path.endswith("/save"):
            db.commit()
            return {"saved": True}
    finish_section(db, session, now)
    db.commit()
    return {"session_id":session.id, "score": session.score, "finished":bool(session.end_time)}


@router.get("/{session_id}/answer-key")
def download_answer_key(session_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    session = db.get(TestSession, session_id)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    if not session or session.user_id != user.id:
        raise HTTPException(status_code=404, detail="Test session not found")

    if not session.end_time:
        raise HTTPException(409, "Submit the exam first.")
    rows = []
    for attempt in section_attempts(db, session):
        q = attempt.question
        rows.append({
            "year": q.year,
            "paper": q.paper.value,
            "subject": q.subject,
            "topic": q.topic,
            "question_en": q.question_en,
            "user_answer": attempt.user_answer,
            "question_hi": q.question_hi,
            "options_en": q.options_en, "options_hi": q.options_hi,
            "answer": q.answer if q.verified else None,
            "explanation_en": q.explanation_en,
            "explanation_hi": q.explanation_hi,
            "sources": q.source_urls or [],
            "confidence": q.confidence.value if q.confidence else "low",
        })
    return JSONResponse(
        content={"session_id": session_id, "questions": rows},
        headers={"Content-Disposition": f"attachment; filename=mppsc-answer-key-{session_id}.json"},
    )
