"""Run with: .venv\\Scripts\\python.exe -m unittest scripts.test_retest"""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.models import Question, TestAttempt, TestSession, TestSessionType, PaperEnum
from app.routers import tests
from app.services.exam import attempts, deadline, finish_section


class RetestTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False},
                                    poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        app = FastAPI()
        app.include_router(tests.router)
        app.dependency_overrides[get_db] = lambda: self.db
        self.client = TestClient(app)
        self.auth = patch.object(tests, 'get_current_user', return_value=SimpleNamespace(id=1))
        self.auth.start()
        self.addCleanup(self.auth.stop)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)
        self.addCleanup(self.client.close)

    def original(self, count=4, mock=False, completed=True, user_id=1):
        session = TestSession(user_id=user_id, session_type=(
            TestSessionType.MOCK if mock else TestSessionType.YEAR), paper=PaperEnum.GS1,
            total_questions=count, time_limit_seconds=count*72,
            time_limit_minutes=(count*72+59)//60, score=3,
            start_time=datetime.utcnow()-timedelta(days=1),
            end_time=datetime.utcnow() if completed else None)
        self.db.add(session)
        self.db.flush()
        for i in range(count):
            q = Question(paper=PaperEnum.CSAT if mock and i >= 100 else PaperEnum.GS1,
                         question_en=f'Question {i}', answer='A', verified=True)
            self.db.add(q)
            self.db.flush()
            self.db.add(TestAttempt(session_id=session.id, question_id=q.id,
                                    user_answer='A', is_correct=True))
        self.db.commit()
        return session

    def start_retest(self, original):
        response = self.client.post(f'/api/tests/{original.id}/retest')
        self.assertEqual(response.status_code, 200, response.text)
        return self.db.get(TestSession, response.json()['session_id'])

    def test_same_questions_fresh_state_and_persistent_shuffled_order(self):
        original = self.original()
        old = [a.question_id for a in attempts(self.db, original)]
        # Exercise the fallback when randomness happens to return the original order.
        with patch.object(tests.random, 'sample', side_effect=lambda ids, n: list(ids)):
            new = self.start_retest(original)
        rows = attempts(self.db, new)
        order = [a.question_id for a in rows]
        self.assertCountEqual(old, order)
        self.assertNotEqual(old, order)
        self.db.expire_all()
        self.assertEqual(order, [a.question_id for a in attempts(self.db, new)])
        self.assertTrue(all(a.user_answer is None and a.is_correct is None for a in rows))
        self.assertEqual(new.score, 0)
        self.assertIsNone(new.end_time)
        self.assertIsNone(new.second_started_at)
        self.assertEqual(new.time_limit_seconds, original.time_limit_seconds)
        self.assertGreater(new.start_time, original.start_time)
        self.assertEqual(original.score, 3)
        self.assertTrue(all(a.user_answer == 'A' for a in attempts(self.db, original)))

    def test_mock_keeps_papers_and_two_hour_section_timers(self):
        original = self.original(200, mock=True)
        new = self.start_retest(original)
        for paper in (PaperEnum.GS1, PaperEnum.CSAT):
            before = [a.question_id for a in attempts(self.db, original) if a.question.paper == paper]
            after = [a.question_id for a in attempts(self.db, new, True)]
            self.assertCountEqual(before, after)
            self.assertNotEqual(before, after)
            self.assertEqual(deadline(new) - (new.second_started_at or new.start_time), timedelta(hours=2))
            finish_section(self.db, new, datetime.utcnow())

    def test_single_question_retest(self):
        original = self.original(1)
        new = self.start_retest(original)
        self.assertEqual(attempts(self.db, new)[0].question_id,
                         attempts(self.db, original)[0].question_id)

    def test_access_and_completion_required(self):
        original = self.original(completed=False)
        self.assertEqual(self.client.post(f'/api/tests/{original.id}/retest').status_code, 409)
        original.user_id = 2
        self.db.commit()
        self.assertEqual(self.client.post(f'/api/tests/{original.id}/retest').status_code, 404)
        self.assertEqual(self.client.post('/api/tests/99999/retest').status_code, 404)
        with patch.object(tests, 'get_current_user', return_value=None):
            self.assertEqual(self.client.post(f'/api/tests/{original.id}/retest').status_code, 401)


if __name__ == '__main__':
    unittest.main()
