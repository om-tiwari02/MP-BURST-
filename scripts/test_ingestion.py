import os
import sys

# Add parent directory to path to allow importing app modules
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.models import Question
from app.database import SessionLocal
import scripts.ingest_pdfs as ingest_pdfs

# Mock the LLM structurer to avoid needing an API key for this test
def mock_structure_text(raw_text: str, paper: str):
    return [
        {
            "question_hi": f"Mock Question Hi ({paper})",
            "question_en": f"Mock Question En ({paper})",
            "options_hi": ["A", "B", "C", "D"],
            "options_en": ["A", "B", "C", "D"],
            "subject": "History",
            "topic": "Ancient",
            "estimated_difficulty": "Medium"
        }
    ]

# Override the original function
ingest_pdfs.structure_text_to_questions = mock_structure_text

def test_ingestion():
    # Setup test file
    data_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "pyq_raw")
    pdf_files = [f for f in os.listdir(data_dir) if f.endswith(".pdf")]
    
    if not pdf_files:
        print("No PDF files found to test.")
        return
        
    test_pdf = os.path.join(data_dir, "2020-GS1.pdf")
    
    print(f"Testing ingestion with {test_pdf} (using mocked LLM structurer)")
    
    # Run ingestion on this one file
    ingest_pdfs.process_pdf(test_pdf)
    
    # Verify in database
    db = SessionLocal()
    questions = db.query(Question).all()
    print(f"Found {len(questions)} questions in DB after ingestion.")
    
    # Assert
    assert len(questions) > 0, "No questions were saved to the database!"
    assert questions[0].question_en.startswith("Mock Question En"), "Question text mismatch"
    
    print("Test passed successfully!")
    db.close()

if __name__ == "__main__":
    test_ingestion()
