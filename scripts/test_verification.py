import os
import sys

# Add parent directory to path to allow importing app modules
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal, engine
from app.models import Question, ConfidenceEnum, Base
import scripts.verify_answers as verify_answers

def mock_verify_answer(question_en, options):
    print("MOCK VERIFY CALLED")
    return "A", "high"

def test_no_reverify():
    # Setup test db
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    
    # Insert a dummy question that is already verified
    q = Question(
        year=2020,
        paper="GS1",
        question_en="Test question?",
        options_en=["A", "B", "C", "D"],
        verified=True,
        answer="B",
        confidence=ConfidenceEnum.HIGH
    )
    db.add(q)
    db.commit()
    
    # Override verify function to track if it's called
    original_verify = verify_answers.verify_question_answer
    called = False
    
    def tracked_verify(*args, **kwargs):
        nonlocal called
        called = True
        return mock_verify_answer(*args, **kwargs)
        
    verify_answers.verify_question_answer = tracked_verify
    
    # Run verification script
    verify_answers.main()
    
    # Assert
    assert not called, "HARD RULE VIOLATED: Verification function was called on an already verified question!"
    print("Test passed: verified=True questions are skipped.")
    
    # Cleanup
    db.delete(q)
    db.commit()
    db.close()
    
    verify_answers.verify_question_answer = original_verify

if __name__ == "__main__":
    test_no_reverify()
