"""Offline MongoDB document and request checks. Install mongomock for this suite."""
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import mongomock
from mongomock.collection import BulkOperationBuilder
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.main import app
from app.database import Base, get_db
from app.models import User, Question, PaperEnum
from app.mongo import MongoStore, ensure_indexes
from app.services.auth import get_password_hash
from scripts.migrate_mongo import copy_records, snapshot, verify


class OfflineStore(MongoStore):
    # mongomock has no sessions. Exercise the same queries and writes without transactions.
    def __init__(self, database):
        self.db = database
        self.loaded = {}
        self.session = unittest.mock.Mock(in_transaction=False)

    @property
    def tx(self):
        return None


class MongoTests(unittest.TestCase):
    def setUp(self):
        self.target = mongomock.MongoClient().mpburst
        self.enterContext(patch("app.security.database", return_value=self.target))
        self.enterContext(patch.dict("os.environ", {"SCHEDULER_ENABLED": "0", "APP_ENV": "development"}))
        ensure_indexes(self.target)
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        with Session(engine) as sql:
            sql.add(User(id=7, email="student@example.org", hashed_password=get_password_hash("example"), verified=True))
            sql.add_all([Question(id=i, year=2024, paper=PaperEnum.GS1, subject="History",
                                  topic="Ancient", question_en="Example", question_hi="Example",
                                  options_en=list("ABCD"), options_hi=list("ABCD"),
                                  answer="A", verified=True) for i in range(1, 31)])
            sql.commit()
            self.data = snapshot(sql)
        copy_records(self.target, self.data, None)
        original = BulkOperationBuilder.add_update
        def update(builder, *args, **kwargs):
            kwargs.pop("sort", None)  # mongomock 4.3 does not support PyMongo's optional sort.
            return original(builder, *args, **kwargs)
        self.enterContext(patch.object(BulkOperationBuilder, "add_update", update))
        app.dependency_overrides[get_db] = lambda: OfflineStore(self.target)
        self.addCleanup(app.dependency_overrides.pop, get_db)
        self.client = self.enterContext(TestClient(app))

    def login(self):
        r = self.client.post("/login", data={"email": "student@example.org", "password": "example"})
        self.assertEqual(r.url.path, "/dashboard")

    def test_new_account_and_migration_conflict(self):
        with patch("app.services.otp.send_code") as mail:
            response = self.client.post("/register", data={"email": "next@example.org", "password": "newpw"})
            self.assertEqual(response.url.path, "/login/verify")
            token = self.client.cookies["login_challenge"]
            code = mail.call_args.args[1]
            response = self.client.post("/login/verify", data={"challenge": token, "code": code})
            self.assertEqual(response.url.path, "/dashboard")
        user = self.target.users.find_one({"email": "next@example.org"})
        self.assertTrue(user["verified"])
        self.assertNotEqual(user["hashed_password"], "newpw")
        with self.assertRaises(RuntimeError):
            verify(self.target, self.data)

    def test_saved_answers_progress_retest_and_access(self):
        self.login()
        result = self.client.post("/api/tests/generate", json={"paper": "GS1", "test_type": "YEAR",
                                   "year": 2024, "count": 3})
        sid = result.json()["session_id"]
        question = self.target.test_attempts.find_one({"session_id": sid})["question_id"]
        self.assertEqual(self.client.get(f"/test/{sid}").status_code, 200)
        answer = {"answers": [{"question_id": question, "answer": "A"}]}
        self.assertTrue(self.client.post(f"/api/tests/{sid}/save", json=answer).json()["saved"])
        self.assertEqual(self.client.post(f"/api/tests/{sid}/submit", json={"answers": []}).json()["score"], 3)
        self.assertEqual(self.client.get(f"/review/{sid}").status_code, 200)
        self.assertIn("Score over time", self.client.get("/progress").text)
        self.assertEqual(self.client.post(f"/api/tests/{sid}/retest").json()["total_questions"], 3)
        self.client.cookies.clear()
        self.assertEqual(self.client.get(f"/api/tests/{sid}/answer-key").status_code, 401)

    def test_plan_confirm_and_start(self):
        self.login()
        now = datetime.now(timezone.utc)
        request = {"first": (now + timedelta(hours=1)).isoformat(), "exam": (now + timedelta(days=5)).isoformat(),
                   "paper": "GS1", "topics": ["Ancient"], "count": 6, "number_of_tests": 3}
        plan = self.client.post("/api/planner/preview", json=request).json()
        self.assertEqual(len(plan), 3)
        self.assertEqual(self.client.post("/api/planner/confirm").json()["confirmed"], 3)
        pid = plan[0]["id"]
        self.target.scheduled_tests.update_one({"_id": pid}, {"$set": {"due_at": now-timedelta(minutes=1)}})
        first = self.client.post(f"/api/planner/{pid}/start").json()
        self.assertIn("session_id", first)
        self.assertEqual(first, self.client.post(f"/api/planner/{pid}/start").json())
        self.assertEqual(self.target.test_attempts.count_documents({}), 6)
