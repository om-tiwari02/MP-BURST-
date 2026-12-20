from pydantic import BaseModel
from typing import List, Optional
from .models import TestSessionType, PaperEnum

class TestCreate(BaseModel):
    test_type: TestSessionType
    paper: PaperEnum
    year: Optional[int] = None
    subject: Optional[str] = None
    topic: Optional[str] = None
    count: Optional[int] = None
    time_limit_minutes: Optional[int] = None

class AnswerData(BaseModel):
    question_id: int
    answer: str

class TestSubmit(BaseModel):
    answers: List[AnswerData]

class TestResult(BaseModel):
    session_id: int
    score: float
