"""Queries shared by the MongoDB app and local SQL development and import tools."""
from sqlalchemy.orm import joinedload
from .models import Question, TestSession, TestAttempt, ScheduledTest
from .mongo import MongoStore


def find(db, model, *, order=None, limit=0, **filters):
    if isinstance(db, MongoStore):
        criteria = {("_id" if key == "id" else key): value for key, value in filters.items()}
        ordering = [(order.lstrip("-"), -1 if order.startswith("-") else 1)] if order else None
        return db.find(model, criteria, ordering, limit)
    query = db.query(model).filter_by(**filters)
    if order:
        column = getattr(model, order.lstrip("-"))
        query = query.order_by(column.desc() if order.startswith("-") else column)
    if limit:
        query = query.limit(limit)
    return query.all()


def one(db, model, **filters):
    return next(iter(find(db, model, limit=1, **filters)), None)


def eligible(db, paper, *, subjects=None, topics=None, year=None, ids=None, exclude=None):
    if isinstance(db, MongoStore):
        criteria = {"paper": paper, "verified": True, "answer": {"$ne": None}}
        if year is not None:
            criteria["year"] = year
        if subjects:
            criteria["subject"] = {"$in": list(subjects)}
        if topics:
            criteria["topic"] = {"$in": list(topics)}
        if ids is not None:
            criteria["_id"] = {"$in": list(ids)}
        if exclude:
            criteria.setdefault("_id", {})["$nin"] = list(exclude)
        # List and generation endpoints need metadata only, never the answer keys.
        projection = {"year": 1, "subject": 1, "topic": 1, "paper": 1}
        return [Question(id=d["_id"], year=d.get("year"), subject=d.get("subject"),
                         topic=d.get("topic"), paper=paper)
                for d in db.db.questions.find(criteria, projection, session=db.tx)]
    query = db.query(Question).filter(Question.paper == paper, Question.verified.is_(True),
                                      Question.answer.isnot(None))
    if year is not None:
        query = query.filter(Question.year == year)
    if subjects:
        query = query.filter(Question.subject.in_(subjects))
    if topics:
        query = query.filter(Question.topic.in_(topics))
    if ids is not None:
        query = query.filter(Question.id.in_(ids))
    if exclude:
        query = query.filter(~Question.id.in_(exclude))
    return query.all()


def used_questions(db, user_id):
    if isinstance(db, MongoStore):
        sessions = [s["_id"] for s in db.db.test_sessions.find({"user_id": user_id}, {"_id": 1}, session=db.tx)]
        return {r["question_id"] for r in db.db.test_attempts.find(
            {"session_id": {"$in": sessions}}, {"question_id": 1}, session=db.tx)}
    return {r[0] for r in db.query(TestAttempt.question_id).join(TestSession).filter(TestSession.user_id == user_id)}


def attempt_rows(db, *, session=None, user_id=None):
    if isinstance(db, MongoStore):
        sessions = [session] if session else db.find(TestSession, {"user_id": user_id, "end_time": {"$ne": None}})
        by_id = {s.id: s for s in sessions}
        rows = db.find(TestAttempt, {"session_id": {"$in": list(by_id)}}, [("_id", 1)])
        questions = {q.id: q for q in db.find(Question, {"_id": {"$in": list({a.question_id for a in rows})}})}
        for row in rows:
            row.session = by_id[row.session_id]
            row.question = questions.get(row.question_id)
        if not session:
            rows.sort(key=lambda r: (r.session.end_time, r.session_id, r.id))
        return rows
    query = db.query(TestAttempt).options(joinedload(TestAttempt.question))
    if session:
        return query.filter_by(session_id=session.id).order_by(TestAttempt.id).all()
    return query.join(TestSession).options(joinedload(TestAttempt.session)).filter(
        TestSession.user_id == user_id, TestSession.end_time.isnot(None)
    ).order_by(TestSession.end_time, TestSession.id, TestAttempt.id).all()


def insert_session(db, session, ids):
    db.add(session)
    if not isinstance(db, MongoStore):
        db.flush()
    db.add_all([TestAttempt(session_id=session.id, question_id=qid) for qid in ids])


def delete_scheduled(db, **filters):
    if isinstance(db, MongoStore):
        if "id" in filters:
            filters["_id"] = filters.pop("id")
        db.db.scheduled_tests.delete_many(filters, session=db.tx)
    else:
        db.query(ScheduledTest).filter_by(**filters).delete()


def lock_schedule(db, uid, plan_id):
    if isinstance(db, MongoStore):
        result = db.db.scheduled_tests.update_one(
            {"_id": plan_id, "user_id": uid}, {"$inc": {"revision": 1}}, session=db.tx)
        return result.matched_count
    return db.query(ScheduledTest).filter_by(id=plan_id, user_id=uid).update({ScheduledTest.id: ScheduledTest.id})
