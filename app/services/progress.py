from collections import defaultdict

from ..storage import attempt_rows



def build_progress(db, user_id, paper=None):
    """Read completed attempts only; use the same accepted-key scoring as review."""
    rows = attempt_rows(db, user_id=user_id)
    sessions, topics, questions = {}, {}, {}
    totals = defaultdict(int)
    for row in rows:
        q, session = row.question, row.session
        if not q or (paper and q.paper != paper):
            continue
        key = q.answer if q.verified else None
        if not key:
            continue
        outcome = 'skipped' if not row.user_answer else 'correct' if row.user_answer in key else 'incorrect'
        totals[outcome] += 1
        result = sessions.setdefault(session.id, dict(
            id=session.id, date=session.end_time.strftime('%d %b %Y %H:%M'),
            kind=session.session_type.value, correct=0, incorrect=0, skipped=0,
        ))
        result[outcome] += 1
        topic_key = (q.paper.value, q.subject or 'Unclassified', q.topic or 'Unclassified')
        topic = topics.setdefault(topic_key, dict(
            paper=topic_key[0], subject=topic_key[1], topic=topic_key[2],
            correct=0, incorrect=0, skipped=0,
        ))
        topic[outcome] += 1
        question = questions.setdefault(q.id, dict(
            id=q.id, text=q.question_en or q.question_hi, paper=q.paper.value,
            subject=topic_key[1], topic=topic_key[2], incorrect=0, correct=0, skipped=0,
        ))
        question[outcome] += 1
        question.update(latest=outcome, session_id=session.id)

    points = list(sessions.values())
    for index, result in enumerate(points):
        result['total'] = result['correct'] + result['incorrect'] + result['skipped']
        result['score'] = result['correct'] * 3 - result['incorrect']
        result['maximum'] = result['total'] * 3
        result['percent'] = round(100 * result['score'] / result['maximum'], 1)
        # Shared fixed scale: -40% to 100%, including negative marking.
        result['x'] = round(65 + index * 790 / max(1, len(points) - 1), 2)
        result['y'] = round(30 + (100 - result['percent']) * 2, 2)

    topic_list = list(topics.values())
    for topic in topic_list:
        topic['attempted'] = topic['correct'] + topic['incorrect']
        topic['accuracy'] = round(100 * topic['correct'] / topic['attempted'], 1) if topic['attempted'] else None
        topic['weak'] = topic['attempted'] >= 3 and topic['accuracy'] < 60
        topic['status'] = 'Needs practice' if topic['weak'] else 'Limited data' if topic['attempted'] < 3 else 'On track'
    topic_list.sort(key=lambda t: (not t['weak'], t['accuracy'] if t['accuracy'] is not None else 101, -t['incorrect']))
    repeated = sorted((q for q in questions.values() if q['incorrect'] >= 2),
                      key=lambda q: (-q['incorrect'], q['id']))
    attempted = totals['correct'] + totals['incorrect']
    return dict(
        points=points, topics=topic_list, repeated=repeated,
        completed=len(points), attempted=attempted, skipped=totals['skipped'],
        accuracy=round(totals['correct'] * 100 / attempted, 1) if attempted else None,
        weak_count=sum(t['weak'] for t in topic_list),
        change=round(points[-1]['percent'] - points[-2]['percent'], 1) if len(points) > 1 else None,
    )
