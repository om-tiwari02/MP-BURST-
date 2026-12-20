"""Transaction checks in a uniquely named temporary database, never the app database."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import time
import uuid
import os
import re
from dotenv import load_dotenv
from pymongo.errors import PyMongoError
from app.mongo import database, MongoStore, ensure_indexes
from app.models import User, Question, ScheduledTest, PaperEnum
from app.services.scheduler import start_scheduled


def category(exc):
    message = str(exc).lower()
    if 'not authorized' in message or 'not allowed' in message or 'unauthorized' in message:
        return 'database permissions'
    if 'quota' in message or 'limit' in message:
        return 'provider quota or limit'
    if 'auth' in message:
        return 'authentication'
    if 'not supported' in message or 'not permitted' in message:
        return 'provider restriction'
    return type(exc).__name__


def main():
    load_dotenv()
    source = database()
    name = 'mpburst_validation_' + uuid.uuid4().hex[:16]
    target = source.client[name]
    try:
        ensure_indexes(target)
        db = MongoStore(target)
        try:
            user = User(email='check@example.invalid', hashed_password='unused', verified=True, auth_version=0)
            db.add(user)
            questions = [Question(paper=PaperEnum.GS1, verified=True, answer='A') for _ in range(2)]
            db.add_all(questions)
            plan = ScheduledTest(user_id=user.id, paper=PaperEnum.GS1, confirmed=True,
                                 due_at=datetime.utcnow()-timedelta(seconds=5),
                                 question_ids=[q.id for q in questions])
            db.add(plan); db.commit()
        finally:
            db.close()
        def start(_):
            for attempt in range(6):
                store = MongoStore(target)
                try:
                    return start_scheduled(store, user.id, plan.id)
                except PyMongoError as exc:
                    if not exc.has_error_label('TransientTransactionError') or attempt == 5:
                        raise
                    time.sleep(0.1 * (attempt+1))
                finally:
                    store.close()
        with ThreadPoolExecutor(max_workers=4) as executor:
            sessions = list(executor.map(start, range(4)))
        assert len(set(sessions)) == 1
        assert target.test_sessions.count_documents({}) == 1
        assert target.test_attempts.count_documents({}) == 2
        assert target.scheduled_tests.find_one({'_id': plan.id})['session_id'] == sessions[0]
        store = MongoStore(target)
        try:
            store.get(User, user.id).email = 'rollback@example.invalid'
            store.rollback()
            assert target.users.find_one({'_id': user.id})['email'] == 'check@example.invalid'
        finally:
            store.close()
        print('PASS: concurrent scheduled starts create one session; attempts and rollback verified.')
    except Exception as exc:
        print('Validation error category:', category(exc))
        detail = str(getattr(exc, 'details', {}).get('errmsg', type(exc).__name__))
        for key, value in os.environ.items():
            if value and any(word in key for word in ('KEY', 'PASSWORD', 'URI', 'USER')):
                detail = detail.replace(value, '[redacted]')
        print('Provider detail:', re.sub(r'mongodb(?:\+srv)?://\S+', '[redacted]', detail))
        raise
    finally:
        # Only delete the exact random database allocated by this invocation.
        if name.startswith('mpburst_validation_') and name != source.name:
            try:
                source.client.drop_database(name)
                print('Temporary validation database removed.')
            except PyMongoError as exc:
                print('Cleanup error category:', category(exc), 'database:', name)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(f'FAILED: {type(exc).__name__} code={getattr(exc, "code", None)}')
        raise SystemExit(1) from None
