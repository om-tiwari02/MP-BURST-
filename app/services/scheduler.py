"""Persistent schedules; the database lock makes repeated starts idempotent."""
import logging
from datetime import datetime
from fastapi import HTTPException
from ..database import get_db
from ..models import ScheduledTest, TestSession, TestSessionType
from ..storage import find, insert_session, lock_schedule
from .exam import expire

logger = logging.getLogger(__name__)


def start_scheduled(db, uid, plan_id):
    if not lock_schedule(db, uid, plan_id):
        db.rollback()
        raise HTTPException(404, "Scheduled test not found")
    row = db.get(ScheduledTest, plan_id)
    if not row.confirmed or row.due_at > datetime.utcnow():
        db.rollback()
        raise HTTPException(409, "This test is not confirmed or is not due yet.")
    if row.session_id:
        db.commit()
        return row.session_id
    active = find(db, TestSession, user_id=uid, end_time=None)
    for session in active:
        expire(db, session, commit=False)
    if any(s.end_time is None for s in active):
        db.commit()  # Persist expiry of older attempts, even if another remains active.
        raise HTTPException(409, "Finish or submit your current test before starting the scheduled test.")
    seconds = len(row.question_ids) * 72
    session = TestSession(user_id=uid, session_type=TestSessionType.CUSTOM,
                          paper=row.paper, total_questions=len(row.question_ids),
                          start_time=row.due_at, time_limit_seconds=seconds,
                          time_limit_minutes=(seconds + 59) // 60)
    insert_session(db, session, row.question_ids)
    row.session_id = session.id
    expire(db, session, commit=False)
    db.commit()
    return session.id


def tick():
    """Recover overdue schedules after restart without resetting their timers."""
    source = get_db()
    db = next(source)
    try:
        plans = [(p.id, p.user_id) for p in find(db, ScheduledTest, confirmed=True,
                                                session_id=None, order="due_at")
                 if p.due_at <= datetime.utcnow()]
        # Release the read snapshot before acquiring each schedule's write lock.
        db.rollback()
        for plan_id, uid in plans:
            try:
                start_scheduled(db, uid, plan_id)
            except HTTPException as exc:
                db.rollback()
                if exc.status_code not in (404, 409):
                    raise
            except Exception as exc:
                db.rollback()
                logger.warning("Schedule %s deferred (%s)", plan_id, type(exc).__name__)
        for session in find(db, TestSession, end_time=None):
            expire(db, session, commit=False)
        db.commit()
    finally:
        source.close()
