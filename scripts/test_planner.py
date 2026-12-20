import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from collections import Counter
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from app.database import Base, get_db
from app.models import Question, PaperEnum, ScheduledTest, TestSession, TestAttempt, TestSessionType
from app.routers import planner


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.engine=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.db=Session(self.engine)
        self.db.add_all([Question(paper=PaperEnum.GS1, verified=True, answer='A', subject='History',topic='Ancient') for _ in range(60)])
        self.db.commit()
        app=FastAPI();app.include_router(planner.router)
        app.dependency_overrides[get_db]=lambda:self.db
        self.client=TestClient(app)
        self.auth=patch.object(planner,'get_current_user',return_value=SimpleNamespace(id=1))
        self.auth.start()
        self.addCleanup(self.engine.dispose);self.addCleanup(self.db.close)
        self.addCleanup(self.client.close);self.addCleanup(self.auth.stop)
        now=datetime.now(timezone.utc)
        self.payload=dict(first=(now+timedelta(days=1)).isoformat(),exam=(now+timedelta(days=15)).isoformat(),paper='GS1',topics=['Ancient'])

    def test_auto_plan_spreads_available_tests_and_requires_confirmation(self):
        response=self.client.post('/api/planner/preview',json=self.payload)
        self.assertEqual(response.status_code,200,response.text)
        rows=response.json()
        self.assertEqual(len(rows),3)
        self.assertTrue(all(r['count']==20 and not r['confirmed'] for r in rows))
        stored=self.db.query(ScheduledTest).all()
        self.assertEqual(len({q for row in stored for q in row.question_ids}),60)
        self.assertGreater(stored[-1].due_at-stored[0].due_at,timedelta(days=10))
        self.assertEqual(self.client.post(f"/api/planner/{rows[0]['id']}/start").status_code,409)
        self.assertEqual(self.client.post('/api/planner/confirm').status_code,200)

    def test_edit_validation_overlap_and_reconfirmation(self):
        rows=self.client.post('/api/planner/preview',json=self.payload).json()
        self.client.post('/api/planner/confirm')
        endpoint=f"/api/planner/{rows[0]['id']}"
        self.assertEqual(self.client.patch(endpoint,json={'due_at':self.payload['exam']}).status_code,422)
        response=self.client.patch(endpoint,json={'due_at':rows[1]['due_at']})
        self.assertEqual(response.status_code,200)
        self.assertFalse(response.json()['confirmed'])
        self.assertEqual(self.client.post('/api/planner/confirm').status_code,409)
        new=(datetime.now(timezone.utc)+timedelta(days=2)).isoformat()
        self.assertEqual(self.client.patch(endpoint,json={'due_at':new}).status_code,200)
        self.assertEqual(self.client.post('/api/planner/confirm').status_code,200)
        with patch.object(planner,'get_current_user',return_value=SimpleNamespace(id=2)):
            self.assertEqual(self.client.patch(endpoint,json={'due_at':new}).status_code,404)

    def test_page_has_simple_inputs_and_no_first_test_field(self):
        page=self.client.get('/planner')
        self.assertEqual(page.status_code,200)
        self.assertIn('Create my plan',page.text)
        self.assertNotIn('id="first"',page.text)
        self.assertNotIn('id="count"',page.text)
        self.assertIn('topic-list',page.text)
        self.assertIn('id="number-of-tests"',page.text)
        self.assertIn('id="questions-per-test"',page.text)

    def test_equal_counts_divide_pool_without_duplicates(self):
        for number in (1, 5, 10):
            response=self.client.post('/api/planner/preview',json={**self.payload,'number_of_tests':number})
            self.assertEqual(response.status_code,200,response.text)
            self.assertEqual(len(response.json()),number)
            rows=self.db.query(ScheduledTest).order_by(ScheduledTest.due_at).all()
            ids=[qid for row in rows for qid in row.question_ids]
            self.assertEqual(len(ids),number*min(20,60//number))
            self.assertEqual(len(ids),len(set(ids)))
            uses=Counter(ids)
            self.assertLessEqual(max(uses.values())-min(uses.values()),1)
            for row in rows:
                self.assertEqual(len(row.question_ids),min(20,60//number))
                self.assertEqual(len(set(row.question_ids)),min(20,60//number))
                self.assertLessEqual(row.due_at+timedelta(seconds=len(row.question_ids)*72),row.exam_at)
            self.assertEqual(len({row.due_at for row in rows}),number)

    def test_requested_count_can_schedule_multiple_tests_on_same_day(self):
        first=datetime.now(timezone.utc)+timedelta(hours=1)
        response=self.client.post('/api/planner/preview',json={**self.payload,
            'first':first.isoformat(),'exam':(first+timedelta(hours=3)).isoformat(),'number_of_tests':5})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(len(response.json()),5)
        self.assertEqual(self.client.post('/api/planner/confirm').status_code,200)

    def test_impossible_count_rejected_without_replacing_existing_draft(self):
        self.client.post('/api/planner/preview',json={**self.payload,'number_of_tests':5})
        for changes, status in [({'number_of_tests':61},409),({'number_of_tests':0},422),
                                ({'number_of_tests':101},422),({'number_of_tests':2.5},422)]:
            response=self.client.post('/api/planner/preview',json={**self.payload,**changes})
            self.assertEqual(response.status_code,status,response.text)
            self.assertEqual(self.db.query(ScheduledTest).count(),5)
        first=datetime.now(timezone.utc)+timedelta(hours=1)
        response=self.client.post('/api/planner/preview',json={**self.payload,'number_of_tests':5,
            'first':first.isoformat(),'exam':(first+timedelta(minutes=5)).isoformat()})
        self.assertEqual(response.status_code,422)
        self.assertEqual(self.db.query(ScheduledTest).count(),5)

    def test_attempted_and_unused_questions_available_and_confirmation_allowed(self):
        questions=self.db.query(Question).order_by(Question.id).all()
        old=TestSession(user_id=1,session_type=TestSessionType.CUSTOM,paper=PaperEnum.GS1,
                        total_questions=50,end_time=datetime.utcnow())
        self.db.add(old);self.db.flush()
        self.db.add_all([TestAttempt(session_id=old.id,question_id=q.id,user_answer='A') for q in questions[:50]])
        self.db.commit()
        response=self.client.post('/api/planner/preview',json={**self.payload,'number_of_tests':5,'count':60})
        self.assertEqual(response.status_code,200,response.text)
        self.assertTrue(all(r['count']==12 for r in response.json()))
        self.assertEqual({qid for row in self.db.query(ScheduledTest) for qid in row.question_ids},{q.id for q in questions})
        self.assertEqual(self.client.post('/api/planner/confirm').status_code,200)

    def test_reused_questions_start_with_fresh_answers_and_full_duration(self):
        response=self.client.post('/api/planner/preview',json={**self.payload,'number_of_tests':5,'count':30})
        self.assertEqual(response.status_code,200,response.text)
        self.client.post('/api/planner/confirm')
        row=self.db.get(ScheduledTest,response.json()[0]['id'])
        row.due_at=datetime.utcnow()-timedelta(minutes=1)
        self.db.commit()
        started=self.client.post(f'/api/planner/{row.id}/start')
        self.assertEqual(started.status_code,200,started.text)
        session=self.db.get(TestSession,started.json()['session_id'])
        self.assertEqual(session.time_limit_seconds,12*72)
        attempts=self.db.query(TestAttempt).filter_by(session_id=session.id).all()
        self.assertEqual(len(attempts),12)
        self.assertTrue(all(a.user_answer is None for a in attempts))

    def test_remainder_is_not_added_to_one_test(self):
        self.db.query(Question).filter(Question.id>23).delete()
        self.db.commit()
        response=self.client.post('/api/planner/preview',json={**self.payload,'number_of_tests':5,'count':20})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual([r['count'] for r in response.json()],[4]*5)
        self.assertEqual(len({q for row in self.db.query(ScheduledTest) for q in row.question_ids}),20)

    def test_expired_attempts_do_not_block_schedule_and_start_is_idempotent(self):
        old = TestSession(user_id=1, session_type=TestSessionType.CUSTOM, paper=PaperEnum.GS1,
                          start_time=datetime.utcnow()-timedelta(hours=2), time_limit_seconds=72)
        self.db.add(old)
        plan = ScheduledTest(user_id=1, paper=PaperEnum.GS1, question_ids=[1, 2],
                             confirmed=True, due_at=datetime.utcnow()-timedelta(seconds=10))
        self.db.add(plan); self.db.commit()
        endpoint = f'/api/planner/{plan.id}/start'
        first = self.client.post(endpoint)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertIsNotNone(self.db.get(TestSession, old.id).end_time)
        self.assertEqual(self.client.post(endpoint).json(), first.json())
        session = self.db.get(TestSession, first.json()['session_id'])
        self.assertEqual(session.start_time, plan.due_at)
        self.assertEqual(session.time_limit_seconds, 144)

    def test_background_tick_recovers_missed_schedule_without_browser(self):
        from app.services.scheduler import tick
        plan = ScheduledTest(user_id=1, paper=PaperEnum.GS1, question_ids=[1, 2],
                             confirmed=True, due_at=datetime.utcnow()-timedelta(hours=1))
        draft = ScheduledTest(user_id=1, paper=PaperEnum.GS1, question_ids=[3],
                              confirmed=False, due_at=datetime.utcnow()-timedelta(hours=1))
        self.db.add_all([plan, draft]); self.db.commit()
        def connection():
            yield self.db
        with patch('app.services.scheduler.get_db', connection):
            tick()
            tick()
        self.assertIsNone(self.db.get(ScheduledTest, draft.id).session_id)
        self.assertEqual(self.db.query(TestSession).count(), 1)
        session = self.db.get(TestSession, self.db.get(ScheduledTest, plan.id).session_id)
        self.assertEqual(session.start_time, plan.due_at)
        self.assertEqual(session.end_time, plan.due_at+timedelta(seconds=144))
        self.assertEqual(session.score, 0)

    def test_balance_existing_mixed_tests_requires_reconfirmation(self):
        ids=[q.id for q in self.db.query(Question).order_by(Question.id)]
        now=datetime.utcnow()
        for i,batch in enumerate([ids[:3],ids[3:23]]):
            self.db.add(ScheduledTest(user_id=1,paper=PaperEnum.GS1,due_at=now+timedelta(days=i+1),
                                     exam_at=now+timedelta(days=5),question_ids=batch,confirmed=True))
        other=ScheduledTest(user_id=2,paper=PaperEnum.GS1,due_at=now+timedelta(days=1),
                            question_ids=ids[:3],confirmed=True)
        self.db.add(other);self.db.commit()
        response=self.client.post('/api/planner/balance')
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual([r['count'] for r in response.json()],[11,11])
        self.assertTrue(all(not r['confirmed'] for r in response.json()))
        self.assertEqual(len(self.db.get(ScheduledTest,other.id).question_ids),3)
        self.assertEqual(self.client.post('/api/planner/confirm').status_code,200)


if __name__=='__main__':
    unittest.main()
