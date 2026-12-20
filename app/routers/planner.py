from datetime import datetime, timedelta, timezone
import random
from fastapi import APIRouter, Depends, Request, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from ..database import get_db
from ..storage import find, one, eligible, insert_session, delete_scheduled, lock_schedule
from ..models import ScheduledTest, TestSession, TestAttempt, Question, PaperEnum, TestSessionType
from .auth import get_current_user
from .views import templates

router = APIRouter()


def equal_count(available, tests, requested):
    count = min(requested, available // tests)
    if count < 1:
        raise HTTPException(409, f'{available} questions cannot be divided among {tests} tests. Select more topics or fewer tests.')
    return count


def balance_upcoming(db, uid):
    rows = find(db, ScheduledTest, user_id=uid, session_id=None, order="due_at")
    if not rows:
        raise HTTPException(409, 'There are no unstarted tests to balance.')
    groups = {}
    for row in rows:
        groups.setdefault(row.paper, []).append(row)
    pools = {}
    for paper, group in groups.items():
        ids = {qid for row in group for qid in row.question_ids}
        pools[paper] = [q.id for q in eligible(db, paper, ids=ids)]
    count = min(equal_count(len(pools[p]), len(group), max(len(r.question_ids) for r in rows))
                for p, group in groups.items())
    duration = timedelta(seconds=count*72)
    proposed = {row.id: min(row.due_at, row.exam_at-duration) if row.exam_at else row.due_at for row in rows}
    if any(due <= datetime.utcnow() for due in proposed.values()):
        raise HTTPException(409, 'Move overdue tests to future times before balancing.')
    dates = sorted(proposed.values())
    if any(a+duration > b for a,b in zip(dates, dates[1:])):
        raise HTTPException(409, 'Allow more time between tests before balancing the schedule.')
    for paper, group in groups.items():
        random.shuffle(pools[paper])
        for index, row in enumerate(group):
            row.question_ids = pools[paper][index*count:(index+1)*count]
            row.due_at = proposed[row.id]
            row.confirmed = False
    db.commit()
    return rows


@router.post('/api/planner/balance')
def balance(request: Request, db: Session = Depends(get_db)):
    return [serialize(row) for row in balance_upcoming(db, owner(request, db))]

class PlanInput(BaseModel):
    first: datetime
    exam: datetime
    paper: PaperEnum
    subjects: list[str] = Field(default_factory=list, max_length=100)
    topics: list[str] = Field(default_factory=list, max_length=100)
    count: int | None = Field(default=None, ge=1, le=100)
    number_of_tests: int | None = Field(default=None, ge=1, le=100)

def owner(request, db):
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(401, 'Sign in first')
    return user.id

def utc(value):
    if value.tzinfo is None:
        raise HTTPException(422, 'Include your timezone in the selected dates.')
    return value.astimezone(timezone.utc).replace(tzinfo=None)

def serialize(row):
    return dict(id=row.id, due_at=row.due_at.isoformat()+'Z', count=len(row.question_ids),
                exam_at=row.exam_at.isoformat()+'Z' if row.exam_at else None,
                paper=row.paper.value, confirmed=row.confirmed, session_id=row.session_id)

@router.get('/planner')
def page(request: Request, db: Session = Depends(get_db)):
    if not get_current_user(request, db):
        return RedirectResponse('/login')
    return templates.TemplateResponse(request=request, name='planner.html')

@router.get('/api/planner')
def listing(request: Request, db: Session = Depends(get_db)):
    uid = owner(request, db)
    return [serialize(r) for r in find(db, ScheduledTest, user_id=uid, order="due_at")]


@router.get('/api/planner/active')
def active_scheduled(request: Request, db: Session = Depends(get_db)):
    from ..services.exam import deadline
    uid = owner(request, db)
    active = {s.id: s for s in find(db, TestSession, user_id=uid, end_time=None)
              if deadline(s) > datetime.utcnow()}
    for row in find(db, ScheduledTest, user_id=uid, confirmed=True, order="due_at"):
        if row.session_id in active:
            return {'session_id': row.session_id}
    return {'session_id': None}

@router.post('/api/planner/preview')
def preview(config: PlanInput, request: Request, db: Session = Depends(get_db)):
    uid = owner(request, db)
    first, exam = utc(config.first), utc(config.exam)
    if first <= datetime.utcnow() or exam <= first or exam-first > timedelta(days=366):
        raise HTTPException(422, 'Choose a future start and an exam date within the following year.')
    ids = [q.id for q in eligible(db, config.paper, subjects=config.subjects, topics=config.topics)]
    random.shuffle(ids)
    if not ids:
        raise HTTPException(409, 'No answer-ready questions match these topics. Select more topics.')
    number = config.number_of_tests
    count = equal_count(len(ids), number or 1, config.count or 20)
    duration = timedelta(seconds=count*72)
    if number and duration*number > exam-first:
        raise HTTPException(422, f'There is not enough time for {number} tests before the exam. Choose fewer tests or a later exam date.')
    dates = []
    due = first
    while due + timedelta(seconds=count*72) <= exam:
        dates.append(due)
        due += timedelta(days=1)
    if not dates:
        raise HTTPException(422, 'There must be enough time to finish a test before the exam.')
    # Spread the requested tests across the preparation period.
    if number:
        if number <= len(dates):
            dates = [dates[round(i*(len(dates)-1)/max(1, number-1))] for i in range(number)]
        else:
            # Multiple tests per day are supported when the requested count needs them.
            span = exam-first-duration
            dates = [first+span*i/(number-1) for i in range(number)]
    elif config.count is None:
        automatic_number = min(len(dates), len(ids)//count)
        dates = [dates[round(i*(len(dates)-1)/max(1, automatic_number-1))] for i in range(automatic_number)]
    count = equal_count(len(ids), len(dates), count)
    # Any remainder stays in the bank so no test becomes longer than the others.
    batches = [ids[i*count:(i+1)*count] for i in range(len(dates))]
    # Replace only unconfirmed drafts; confirmed schedules remain intact.
    delete_scheduled(db, user_id=uid, confirmed=False)
    rows = [ScheduledTest(user_id=uid, due_at=d, exam_at=exam, paper=config.paper,
                          question_ids=batches[i]) for i,d in enumerate(dates)]
    db.add_all(rows)
    db.commit()
    return [serialize(r) for r in rows]

@router.post('/api/planner/confirm')
def confirm(request: Request, db: Session = Depends(get_db)):
    uid = owner(request, db)
    drafts = find(db, ScheduledTest, user_id=uid, confirmed=False)
    if not drafts or any(r.due_at <= datetime.utcnow() for r in drafts):
        raise HTTPException(409, 'Generate a fresh preview before confirming.')
    upcoming = find(db, ScheduledTest, user_id=uid, session_id=None, order="due_at")
    for previous, following in zip(upcoming, upcoming[1:]):
        if previous.due_at + timedelta(seconds=len(previous.question_ids)*72) > following.due_at:
            raise HTTPException(409, 'Two tests overlap. Adjust their times before confirming.')
    for row in drafts:
        row.confirmed = True
    db.commit()
    return {'confirmed':len(drafts)}

@router.post('/api/planner/{plan_id}/start')
def start(plan_id: int, request: Request, db: Session = Depends(get_db)):
    uid = owner(request, db)
    from ..services.scheduler import start_scheduled
    return {'session_id': start_scheduled(db, uid, plan_id)}


@router.delete('/api/planner/{plan_id}')
def cancel(plan_id: int, request: Request, db: Session = Depends(get_db)):
    uid = owner(request, db)
    delete_scheduled(db, id=plan_id, user_id=uid, session_id=None)
    db.commit()
    return {'cancelled':True}


class ScheduleEdit(BaseModel):
    due_at: datetime


@router.patch('/api/planner/{plan_id}')
def edit(plan_id: int, config: ScheduleEdit, request: Request, db: Session = Depends(get_db)):
    uid = owner(request, db)
    row = one(db, ScheduledTest, id=plan_id, user_id=uid, session_id=None)
    if not row:
        raise HTTPException(404, 'Editable test not found')
    due = utc(config.due_at)
    if due <= datetime.utcnow() or (row.exam_at and due + timedelta(seconds=len(row.question_ids)*72) > row.exam_at):
        raise HTTPException(422, 'Choose a future time that lets the test finish before your real exam.')
    row.due_at = due
    row.confirmed = False
    db.commit()
    return serialize(row)
