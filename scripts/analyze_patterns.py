import os
import sys
import json
from sqlalchemy import func
from dotenv import load_dotenv

load_dotenv()

# Add parent directory to path to allow importing app modules
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.database import SessionLocal
from app.models import Question, PaperEnum

def analyze_paper(paper: PaperEnum):
    db = SessionLocal()
    
    total_questions = db.query(Question).filter(Question.paper == paper).count()
    if total_questions == 0:
        print(f"No questions found for {paper.value}")
        db.close()
        return
        
    print(f"Analyzing {total_questions} questions for {paper.value}...")
    
    # Subject breakdown
    subject_counts = db.query(Question.subject, func.count(Question.id))\
        .filter(Question.paper == paper)\
        .group_by(Question.subject).all()
        
    subjects = {}
    for subj, count in subject_counts:
        subjects[subj] = {
            "count": count,
            "ratio": count / total_questions
        }
        
    # Difficulty breakdown
    difficulty_counts = db.query(Question.estimated_difficulty, func.count(Question.id))\
        .filter(Question.paper == paper)\
        .group_by(Question.estimated_difficulty).all()
        
    difficulty = {}
    for diff, count in difficulty_counts:
        diff_label = diff if diff else "Unknown"
        difficulty[diff_label] = {
            "count": count,
            "ratio": count / total_questions
        }
        
    # Questions per year to get the standard exam size
    # Typically 100 for MPPSC
    year_counts = db.query(Question.year, func.count(Question.id))\
        .filter(Question.paper == paper)\
        .group_by(Question.year).all()
        
    avg_questions_per_exam = sum([c for y, c in year_counts]) / len(year_counts) if year_counts else 0
    
    exam_pattern = {
        "paper": paper.value,
        "total_historical_questions": total_questions,
        "years_available": len(year_counts),
        "target_exam_size": round(avg_questions_per_exam),
        "subjects": subjects,
        "difficulty": difficulty
    }
    
    # Save to config file
    config_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app", "config")
    os.makedirs(config_dir, exist_ok=True)
    
    output_path = os.path.join(config_dir, f"exam_pattern_{paper.value}.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(exam_pattern, f, indent=4)
        
    print(f"Saved pattern to {output_path}")
    db.close()

def main():
    analyze_paper(PaperEnum.GS1)
    analyze_paper(PaperEnum.CSAT)

if __name__ == "__main__":
    main()
