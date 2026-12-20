from datetime import datetime, timedelta
from ..models import TestAttempt, TestSessionType, PaperEnum
from ..storage import attempt_rows


def combined(session):
    return session.session_type == TestSessionType.MOCK and session.total_questions == 200


def deadline(session):
    if combined(session):
        return (session.second_started_at or session.start_time) + timedelta(hours=2)
    return session.start_time + timedelta(seconds=session.time_limit_seconds or (session.time_limit_minutes or 120)*60)


def attempts(db, session, current=False):
    rows = attempt_rows(db, session=session)
    if current and combined(session):
        paper = PaperEnum.CSAT if session.second_started_at else PaperEnum.GS1
        return [a for a in rows if a.question.paper == paper]
    return rows


def grade(db, session):
    score = 0
    for a in attempts(db, session):
        key = a.question.answer if a.question.verified else None
        a.is_correct = a.user_answer in key if key and a.user_answer else None
        if a.is_correct is not None:
            score += 3 if a.is_correct else -1
    session.score = score


def finish_section(db, session, now):
    if combined(session) and not session.second_started_at:
        session.second_started_at = min(now, deadline(session))
    else:
        session.end_time = min(now, deadline(session))
        grade(db, session)


def expire(db, session, *, commit=True):
    now = datetime.utcnow()
    if session.end_time or now < deadline(session):
        return
    while not session.end_time and now >= deadline(session):
        finish_section(db, session, now)
    if commit:
        db.commit()
