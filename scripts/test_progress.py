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
from app.routers import views
from app.services.progress import build_progress


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', connect_args={'check_same_thread': False},
                                    poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db = Session(self.engine)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)
        self.q = self.question('Rivers', 'Geography')
        self.skip = self.question('Climate', 'Geography')
        self.csat = self.question('Logic', 'Reasoning', paper=PaperEnum.CSAT)
        self.excluded = self.question('Excluded', 'Other', verified=False)
        self.sessions = []
        self.session([(self.q, 'B'), (self.skip, None), (self.excluded, 'B')])
        self.session([(self.q, 'B'), (self.csat, 'B')])
        self.session([(self.q, 'A')])
        self.session([(self.q, 'B')], user=2)
        self.session([(self.q, 'B')], completed=False)

    def question(self, topic, subject, paper=PaperEnum.GS1, verified=True):
        q = Question(question_en=f'{topic} question', topic=topic, subject=subject,
                     paper=paper, answer='A', verified=verified)
        self.db.add(q)
        self.db.flush()
        return q

    def session(self, answers, user=1, completed=True):
        session = TestSession(user_id=user, session_type=TestSessionType.CUSTOM,
                              paper=PaperEnum.GS1, total_questions=len(answers),
                              end_time=datetime(2026, 1, 1)+timedelta(days=len(self.sessions)) if completed else None)
        self.db.add(session)
        self.db.flush()
        for q, answer in answers:
            # Deliberately stale flags: analytics must use the accepted key like review.
            self.db.add(TestAttempt(session_id=session.id, question_id=q.id,
                                    user_answer=answer, is_correct=True))
        self.db.commit()
        self.sessions.append(session)

    def test_score_percentages_and_scope(self):
        data = build_progress(self.db, 1)
        self.assertEqual(data['completed'], 3)
        self.assertEqual([p['score'] for p in data['points']], [-1, -2, 3])
        self.assertEqual([p['maximum'] for p in data['points']], [6, 6, 3])
        self.assertEqual([p['percent'] for p in data['points']], [-16.7, -33.3, 100])
        self.assertEqual(data['accuracy'], 25)
        self.assertEqual(data['skipped'], 1)
        self.assertEqual(data['change'], 133.3)

    def test_weak_topics_and_repeated_mistakes(self):
        data = build_progress(self.db, 1)
        self.assertEqual(data['weak_count'], 1)
        weak = data['topics'][0]
        self.assertEqual(weak['topic'], 'Rivers')
        self.assertEqual(weak['accuracy'], 33.3)
        self.assertEqual(len(data['repeated']), 1)
        question = data['repeated'][0]
        self.assertEqual(question['incorrect'], 2)
        self.assertEqual(question['latest'], 'correct')
        self.assertEqual(question['session_id'], self.sessions[2].id)
        self.assertEqual(next(t for t in data['topics'] if t['topic']=='Climate')['accuracy'], None)

    def test_paper_filter_and_empty_account(self):
        data = build_progress(self.db, 1, PaperEnum.CSAT)
        self.assertEqual(data['completed'], 1)
        self.assertEqual(data['points'][0]['percent'], -33.3)
        self.assertEqual(data['weak_count'], 0)
        self.assertEqual(data['topics'][0]['status'], 'Limited data')
        self.assertEqual(data['repeated'], [])
        self.assertEqual(build_progress(self.db, 999)['completed'], 0)

    def test_page_auth_render_filter_and_empty_state(self):
        app = FastAPI()
        app.include_router(views.router)
        app.dependency_overrides[get_db] = lambda: self.db
        with TestClient(app) as client:
            with patch.object(views, 'get_current_user', return_value=None):
                response = client.get('/progress', follow_redirects=False)
                self.assertEqual(response.status_code, 307)
                self.assertEqual(response.headers['location'], '/login')
            with patch.object(views, 'get_current_user', return_value=SimpleNamespace(id=1)):
                response = client.get('/progress')
                self.assertEqual(response.status_code, 200)
                self.assertIn('score-chart', response.text)
                self.assertIn('2 incorrect attempts', response.text)
                self.assertIn(f'#question-{self.q.id}', response.text)
                self.assertIn('Needs practice', response.text)
                self.assertEqual(client.get('/progress?paper=CSAT').status_code, 200)
                self.assertEqual(client.get('/progress?paper=invalid').status_code, 422)
            with patch.object(views, 'get_current_user', return_value=SimpleNamespace(id=999)):
                response = client.get('/progress')
                self.assertIn('No results yet', response.text)
                self.assertNotIn('score-chart', response.text)


if __name__ == '__main__':
    unittest.main()
